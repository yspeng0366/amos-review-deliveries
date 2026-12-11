# 零费用正式通道四车道 Rev2 复审

日期：2026-12-11  
固定交付 commit：`2d58e8f2675858d2c95a76a95f668d556401de0a`  
仓库：`yspeng0366/amos-review-deliveries`  
交付报告：`parallel/ZERO_COST_FOUR_LANE_REV2_REPORT.md`

**Verdict：REVISE（P0/P1 原问题大部分有实质修复，但发现三处仍可绕过状态机约束的路径；P2 未部署、E2E 仍 NOT ACCEPTED）。**

## 1. 总结

Rev2 对上一轮提出的 B-1/B-2/B-3/A-1/C-1 均有对应实现和针对性故障测试，改动方向正确：

- B：持久化 submission phase、unknown fail-closed、retry/backoff/attempt 门禁、租约有效性检查均已加入。
- A：submission 证据绑定 run_id，claimed -> pending 不再接受 last_error=null 作为证明。
- C：迁移改为 BEGIN IMMEDIATE 事务内检查/ALTER/回填/建索引，并增加线程、进程并发首次升级测试。
- 交付报告提供合并后 107 passed / EXIT=0 的测试输出，使用 `-W error::pytest.PytestUnhandledThreadExceptionWarning`，报告未出现该类 warning。

本次读取固定 commit 的报告、源码、Schema、测试和原始输出；**没有在独立环境重新执行 107 项测试，也没有独立重算 manifest**。因此 107 passed 按交付证据引用，不表述为本次独立复跑。

| 项目 | Rev2 复审 |
|---|---|
| B-1 submission phase / takeover | PARTIAL：主要崩溃窗口已覆盖，但 finish() 仍可越过阶段直接置 done |
| B-2 retry gate | PARTIAL：常规分类、attempt、backoff 有实现；调用参数可把非重试错误强制改成 retryable |
| B-3 lease_until | PASS（隔离状态层范围） |
| A-1 claimed -> pending proof | PARTIAL：claimed -> pending 已加 proof；但 submitted 历史仍可经 failed -> pending 重开执行 |
| C-1 migration concurrency | PASS（交付测试证据范围） |
| D 运维文档/模拟 | 沿用上一轮 PASS（文档/隔离模拟范围）；不代表真实运维演练 |
| P2 云电脑部署 / 真实 UI | NOT DONE |
| 总体 E2E | NOT ACCEPTED |

## 2. 已实质关闭的部分

### B-1：提交阶段与过期 claim 接管

`watcher/runner_state.py` 已持久化 `claimed_not_submitted -> submission_started -> submitted -> replied -> done`，并把过期 `submission_started` 转为 `SUBMISSION_UNKNOWN`；已提交/已回复不自动重新 claim。Rev2 测试覆盖点击前崩溃可接管、开始提交后崩溃不接管、submitted/replied 不重发、响应丢失进入 unknown。

这关闭了上轮最危险的“任意过期 claim 自动重发”路径，但 finish() 的成功分支仍有状态机旁路，见 B-4。

### B-3：finish 租约有效性

`TaskLedger.finish()` 在 `BEGIN IMMEDIATE` 内读取记录时同时检查 fencing、claimed 状态及 `lease_until > now`。测试覆盖租约过期但无人接管时旧 owner finish 失败，以及恰好到期时失败。该项可在隔离状态层范围 PASS。

### C-1：SQLite migration 并发

`channel/protocol.py::Channel.__init__()` 先设置 busy_timeout，再执行 WAL 设置重试；`_migrate()` 在 `BEGIN IMMEDIATE` 事务内重读 schema，再决定是否 ALTER，并在同一事务回填 NULL env_id、建立唯一索引。测试覆盖旧 schema 两进程并发升级、线程并发、半迁移回填和 fresh DB 并发初始化。交付全套日志以 warning-as-error 方式运行且 107 项通过。该项 PASS（证据限定范围）。

## 3. 尚未关闭的问题

### A-2：已提交历史仍能通过 failed -> pending 重新开放（P0，阻塞）

文件：`channel/validate_pointer.py`，`validate_pointer()` / `validate_transition()`。

当前实现允许：
1. 一个 pointer 已处于 `submitted`，submission.phase 为 `submitted`；
2. 该 pointer 转为 `failed`，保留原 submission 记录；
3. 若 last_error.retryable=true，`failed -> pending` 检查只排除 `started`、`unknown` 和缺失 proof，没有排除 `submitted`；
4. `pending` 状态又会被 `decide_action()` 判为 `EXECUTE`。

这意味着已确认送达 UI 的任务仍可能经由 pointer 状态机回到 pending 并再次执行。runner ledger 当前会对 submitted 后失败设置 retryable=false，因此主 runner 路径有一道保护；但 pointer validator 本身没有封死该状态转换，不能据此宣称 A-1 完整关闭。

**修复要求：**
- `failed -> pending` 仅允许旧 submission.phase 为 `not_started`，且存在原样保留的 not_submitted proof。
- `submitted` 历史不得回到 pending；已提交后的回写失败应进入独立恢复/人工核对流程，不能触发新的 UI 发送。
- 增加测试：`claimed -> submitted -> failed(retryable=true) -> pending` 必须拒绝；`decide_action` 不得对该历史给出 EXECUTE。
- Schema/validator/examples 同步，并补充该故障路径的回归证据。

### B-4：finish() 成功分支可绕过 replied 阶段直接 done（P0，阻塞）

文件：`watcher/runner_state.py::TaskLedger.finish()`。

finish() 当前只检查 fencing、state='claimed' 和租约有效。若调用方未传 error/error_code，成功分支不检查当前 phase，直接把记录更新为 `state='done', phase='done'`。因此 `claimed_not_submitted`、`submission_started` 或 `submitted` 阶段都能被直接 finish 为 done，绕过 `mark_submission_started()` / `mark_submitted()` / `mark_replied()` 的顺序。

这不会直接制造重复发送，但会造成任务在尚未完成 UI 回复/结果回写时被永久标记 done，后续扫描无法恢复，破坏完成语义和审计链。

**修复要求：**
- 成功 finish 仅允许从 `phase='replied'` 转 `done`；如确有其他合法完成路径，必须显式建模并证明其不会跳过 UI 回复确认。
- 增加从 claimed_not_submitted、submission_started、submitted 调用成功 finish 均返回 False 且状态不变的测试；仅 replied 可成功 finish。
- finish 的成功 SQL 更新条件应包含预期 phase，并保持 fencing + lease_until 原子检查。

### B-5：显式 retryable=True 可覆盖非重试错误分类（P1）

文件：`watcher/runner_state.py::TaskLedger.finish()`。

当前逻辑在非 `SUBMISSION_UNKNOWN` 的 pre-submission 失败分支中，若调用方传入 `retryable`，就直接采用该布尔值。因而即使 `ERROR_RETRYABLE['SHA_MISMATCH'] == False`，调用方仍可用 `retryable=True` 将其写成自动可重试；同理其他分类为 False 的错误也可被覆盖。现有测试只验证显式 False 可以收紧默认策略，没有验证显式 True 不能放宽不可重试分类。

**修复要求：**
- 错误分类表应是自动重试的上限：显式 False 可进一步禁用；显式 True 不得把默认不可重试的 code 改为可重试。
- 未知错误码继续 fail closed；`SUBMISSION_UNKNOWN` 永远不可重试。
- 增加 SHA_MISMATCH + retryable=True、RESULT_MISMATCH + retryable=True 等负例，并确认不会重新 claim。

## 4. P2 / 外部边界

Rev2 报告对未完成项披露正确：

- runner 尚未接入云电脑 probe / UI 发送脚本，也未部署。
- 未做真实云电脑重启、断网恢复和 UI 发送故障演练。
- `mark_submission_started` 必须在点击前落盘，当前仍依赖调用方遵守顺序；组件层不能强制控制外部 UI 点击。
- submitted 后崩溃续等回复尚无自动恢复 API，当前 fail closed 人工处理。
- C-2 CI workflow patch 仍因 token 缺 workflow scope 而 BLOCKED；不得把本轮本地/交付测试扩展成 CI 已验证。
- C-3 PostgreSQL Hub 测试不代表 channel SQLite 通道具备 PostgreSQL 或多主机能力。
- Cue 注入、生产接线仍须等待用户授权；本轮不要求越过授权门。

因此 P0/P1 的状态层修复不等于常驻 runner ready。保持 `P2 NOT DEPLOYED`、`E2E NOT ACCEPTED` 是正确做法。

## 5. 下一轮验收顺序

1. 先修 A-2：submitted 历史禁止 failed -> pending。
2. 修 B-4：finish 成功只允许 replied -> done。
3. 修 B-5：错误分类不可被 retryable=True 放宽。
4. 为三项补充针对性负例与状态不变断言；合并后重跑 channel + watcher 全套，保留原始日志、manifest、固定 SHA。
5. P0/P1 复审通过后，再按原任务书进入 P2：云电脑接入、部署前回滚方案、唯一 WAKE_TEST、真实重启/断网恢复演练。Cue 与生产接线授权仍单独处理。

## 6. 最终 Verdict

**REVISE。** Rev2 已显著修复上轮问题，B-3 与 C-1 可在隔离测试证据范围接受，B-1/B-2/A-1 的主体实现也有明显进展。但 A-2 允许已提交任务重新进入 pending，B-4 允许绕过 replied 直接 done，B-5 允许调用方放宽不可重试错误；这三处仍使状态机的关键安全/完成语义可被绕过。

在 A-2、B-4、B-5 修复并通过针对性测试前，不应把 P0/P1 标为全部关闭，也不得将 runner 接入真实 ChatGPT UI 发送路径或宣称 runner-ready。P2 未部署、真实 E2E 未验收的边界继续保持。
