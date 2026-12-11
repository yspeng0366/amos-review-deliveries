task_id: p1-diehao-mechanisms-20261211
delivery_sha: 0ffb92dd92f264bdafe79658b2ae47d9c6f01f29
review_round: 1
run_id: manual-review-p1-diehao-mechanisms-20261211-r1
verdict: REVISE
next_action: Fix same-task retry state handling in QuotaSelector, make context send-versus-ledger failure fail-closed/idempotent, and require quota-unit comparability before automatic ranking; add regression tests and request a new fixed-SHA review.

# P1 叠号机制双模块复审

## 审查基准与范围

固定审查交付 commit：`0ffb92dd92f264bdafe79658b2ae47d9c6f01f29`，不以移动 master 作为代码依据。

审查内容：
- `parallel/P1_DIEHAO_MECHANISMS_REPORT.md`
- `orchestration/context_fingerprint.py`
- `orchestration/quota_selector.py`
- 两模块对应测试、README、合并测试输出与 SHA256 manifest
- `REVIEWS/DIEHAO_AMOS_NEXT_TASKBOOK_20261211.md` 中 P1-A/P1-B 验收要求

**结论：REVISE。** 两个模块的设计方向、隔离边界和测试覆盖有明显进展，但目前至少有两个直接影响核心正确性的实现缺口，以及一个额度比较安全缺口。现有测试通过不能覆盖这些状态路径。

## 做得好的部分

1. P1-A 是独立、显式 opt-in 的纯 Python/SQLite 组件，没有擅自接入 watcher/channel 正式路径。
2. P1-A 对规范化、稳定 fingerprint、task/agent 隔离、增量 payload、损坏历史回退、凭据形状拒绝有清晰实现和相应测试。
3. P1-B 对 known/unknown/stale、主号固定、额度 reset/cooldown、同账号互斥、并发上限、错误分类和 submission_unknown fail-closed 的建模较完整。
4. 报告明确声明 Mock/离线、无真实账号、无凭据、无生产改动、零新增费用；符合任务书授权边界。
5. 提交内包含 orchestration 58 passed，以及 channel+watcher+orchestration 339 passed、1 skipped、131 subtests、EXIT=0 的测试输出。这里确认的是交付仓提交的测试记录；本次审查未在独立运行环境重新执行该测试命令。

## 必须修复

### P1-B / P0：普通可重试失败无法让同一 task_id 换号重选

代码路径：
- `record_outcome()` 对 `RATE_LIMITED`、`QUOTA_EXHAUSTED`、`AUTH_FAILED`、`FORBIDDEN`、transient/pre-submit 类错误设置 assignment.status 为 `failed`，释放账号锁，并返回 `may_switch_account=True`、`may_resend_task=True`。
- 但下一次 `select_and_reserve()` 进入 `_select()` 时，只允许 `reconciled_not_submitted` 状态重新选号。任何其他既有 assignment（包括 `failed`）都会直接返回原账号并标记 `already_started=True`，不会执行候选评估或换号。

因此，API 对调用方宣称“允许换号/重发”，但实际同一 task_id 的重试被旧 assignment 阻断。只有不同 task_id 才能拿到另一个账号；这不等价于同一任务安全重试，也破坏了 task identity 连续性。

现有 `test_rate_limited_cooldown_and_switch_allowed` 仅以新 task_id=`t2` 验证另一个账号可用，没有对原 task_id 再次调用 `select_and_reserve`。transient 测试也只验证返回分类，没有覆盖同任务重选。

**修复要求：**
- 明确区分可安全重试的 pre-submit failed 状态与 completed、submission_unknown 等终态。
- 对允许重试的同一 task_id，在保留原始 task identity/attempt history 的前提下，允许创建下一 attempt 并重新选择；不得把 submission_unknown 混入可重试状态。
- 每个 attempt 的账号、错误分类、时间和选择原因都应可审计；不能静默覆盖历史。
- 增加同一 task_id 在 rate-limit、quota-exhausted、auth/forbidden、pre-submit transient 后的真实重选测试；验证冷却/剔除生效、不会选回原账号，且 attempt identity 可追踪。
- 同时验证 completed 与 submission_unknown 仍绝不重选/重发。

### P1-A / P0：发送成功与 SQLite 落账之间存在重复注入窗口

代码路径：`ContextDeduper.deliver()` 在锁内执行：
1. 读取 ledger 并计算 plan；
2. 调用外部副作用 `send_fn(decision)`；
3. 发送函数返回后才调用 `mark_delivered()` 写 SQLite。

如果发送已在目标端生效，但随后 SQLite 打开/写入/commit 失败，`deliver()` 会抛出异常，而 ledger 仍没有对应 delivery 记录。下一次调用会根据旧账本再次执行 full/incremental send。对不可幂等的上下文注入而言，这会造成重复发送。若 `send_fn` 在副作用发生后抛异常，当前实现同样无法区分“明确未发送”与“发送结果未知”。

文件锁只串行化本地调用，不能把远端发送与 SQLite commit 合成一个原子事务。因此当前注释中的“failed send is retried”不能覆盖“发送可能成功、落账失败/回执不确定”的情形。

**修复要求：**
- 为每次 delivery 建立持久化的 intent/attempt 状态和稳定 idempotency key；若接收端支持幂等确认，应以该 key 去重。
- 若无法获得端到端幂等确认，发送后落账失败或发送结果不确定时必须进入持久化 `delivery_unknown` / reconciliation 状态，阻止自动再次发送；只有确认未发送才能解锁重试。
- 对账本不可读/损坏时，不能在已有发送历史无法确认的情况下自动把 full resend 当作无副作用操作。应区分“确定无历史”与“历史不可判定”，后者 fail-closed 并要求人工/外部确认。
- 增加故障注入测试：send 已产生可观察副作用后，模拟 SQLite 写入失败；重试不得第二次调用 send_fn。另测 send_fn 在副作用后抛异常、进程在发送后/落账前崩溃，以及多实例并发恢复。

### P1-B / P1：quota_unit 缺省时会比较不可比额度

`_select()` 只有在调用方显式传入 `quota_unit` 时才检查候选账号的单位是否匹配。若调用方省略该参数，来自不同单位的账号（例如 requests 与 tokens）会一起参与 `remaining < cost` 判断及 `remaining` 排序。数值相同不代表可比，可能把低额度单位账号误排为优先，或错误判定是否满足 cost。

当前测试覆盖了“显式指定 quota_unit 后排除单位不匹配”的情况，但没有覆盖调用方省略 quota_unit、候选单位混杂的情况。

**修复要求：**
- 明确 API 契约：要么要求每次选择显式指定目标 `quota_unit`；要么在缺省时仅允许同单位候选共同参与排序，混合单位必须拒绝/拆分候选集。
- 未知单位不得因 `allow_unknown_quota` 而与已知单位直接比较。
- 增加混合单位、缺省单位、cost 边界与 unknown-unit 的负例测试，确保选择结果不跨单位比较。

## 次要加固建议

- 对 `SelectorPolicy` 的 cooldown 数值和 `retry_after_s` 验证 finite、非负；拒绝 NaN/Infinity，避免异常时间值进入状态。
- 在 `AccountQuota` 构造时显式验证 `kind/source/last_error_class` 为对应 Enum，避免传入字符串后身份分类或审计序列化出现不一致。
- 考虑将 `mark_delivered()` 的并发写入契约明确化；当前跨进程锁主要由 `deliver()` 包住，直接调用公开写入方法不会经过同一文件锁。

## 测试与证据评价

交付记录为：
- P1-A/P1-B orchestration：58 passed（报告拆分为 24 + 34），EXIT=0。
- channel + watcher + orchestration：339 passed，1 skipped，131 subtests passed，EXIT=0。

这些结果支持当前实现已有较好的正常路径和若干边界覆盖，但没有覆盖本报告列出的同 task_id retry、send-success/ledger-failure、send-after-side-effect exception、以及省略 quota_unit 的混合单位路径。manifest 已列出源文件和测试输出的 SHA256；本次没有将交付者的测试输出等同于独立复跑。

## 最终边界

本轮 **REVISE** 仅针对 P1-A/P1-B Mock 模块的代码与验收范围。修复后请提交新的固定 SHA、更新测试与 manifest，再请求独立复审。

当前交付仍可作为离线设计/实现草案；不授予生产接线、真实账号接入、真实额度抓取、凭据注入、Cue 注入或任何新增费用的授权。P2 不在本轮验收范围。
