# P1 叠号机制 Rev2 复审报告

- task_id: p1-diehao-mechanisms-20261211
- delivery_sha: 9c5c1ce0b7f24f545c3304ac7fbf3bea071d7647
- review_round: 2
- run_id: manual-review-p1-diehao-mechanisms-r2
- verdict: REVISE
- next_action: Fix ContextDeduper._read_state so an existing SQLite ledger with no application tables is treated as indeterminate/corrupt rather than definite no-history; add zero-byte, empty-SQLite, and interrupted/partial-initialization regression tests proving deliver() never invokes send_fn. Then request a new fixed-SHA review.

## 审查范围与方法

按固定提交 `9c5c1ce0b7f24f545c3304ac7fbf3bea071d7647` 检查：
- `parallel/P1_DIEHAO_MECHANISMS_REPORT.md`
- `orchestration/context_fingerprint.py` 与 `orchestration/test_context_fingerprint.py`
- `orchestration/quota_selector.py` 与 `orchestration/test_quota_selector.py`
- Rev2 SHA256 manifest 及提交内 orchestration/full-suite 测试输出。

本复审为固定 SHA 的源码与测试证据审查；没有在独立环境重新执行 pytest，也没有独立重算 manifest 中各文件哈希。报告内的测试数作为交付提交所附记录，不表述为本复审独立复跑结果。

## 已关闭的上轮问题

### P1-B：同 task_id 的安全重选 — ACCEPTED

实现将可重试失败状态明确为 `failed_retryable`，下一次相同 `task_id` 选择会追加新的 attempt，并保留 `AttemptRecord` 历史；之前失败过的账号会对该 task 永久排除。测试覆盖 rate-limit、quota-exhausted、auth、forbidden 与 transient/pre-submit 错误家族的同 task 重选、连续换号、历史审计、peek 不创建 attempt，以及 completed、submission_unknown/unknown_error、invalid_request 不重选。pinned 选择也保持无 fallback。该项上轮核心缺口已关闭。

### P1-B：quota_unit 可比性 — ACCEPTED

实现会在省略目标 unit 时拒绝跨多个已知 quota unit 的数值池；未知单位不会与已知单位比较；仅 unknown quota 的 opt-in 排名不使用无单位的 remaining 数值。测试覆盖 mixed units 默认拒绝、显式 unit 拆分、cost 边界、unknown unit 与 known unit 隔离，以及不可参与池比较的 primary/cooldown 候选。cooldown/retry_after 的 finite/non-negative 校验与 Enum 字段类型检查也已补齐。

## P1-A：仍有一个 fail-closed 缺口 — REVISE

### Finding P1-A-R2-1：已有空 SQLite 文件被误判为确定无历史

位置：`orchestration/context_fingerprint.py`，`ContextDeduper._read_state()` 查询 sqlite_master 后的空表分支：

```python
if not tables:
    return {"prev": None, "pending": None}
```

当 ledger 路径不存在时，代码可以合理地把它视为新账本；但当路径已经存在、SQLite 可以打开、却没有任何应用表时，当前代码同样返回 `prev=None`、`pending=None`。例如：
- 已使用的 ledger 文件被截断为 0 bytes；
- 一个空 SQLite 数据库被放到 ledger 路径；
- 初始化/恢复过程留下一个没有应用表的 SQLite 文件。

随后 `_plan_from_state()` 会把它解释成 `reason="no_history"` 并选择 `full`；`deliver()` 接着会创建 intent 并调用 `send_fn`。这与 Rev2 声明的“只有确定无历史才允许 full；历史不可判定必须 fail-closed”不一致：现存 ledger 文件的历史可能已经丢失，不能据此推断外部从未收到过上下文。

现有测试覆盖了 ledger 路径完全不存在、随机非 SQLite 字节、record checksum/hash mismatch、畸形记录、发送后落账失败、发送后抛异常、intent 标记失败、进程在 send 后崩溃以及多实例恢复竞争；但没有覆盖“文件存在且是空/零字节 SQLite”这一分支。因此这些测试尚未捕获该漏洞。

**要求修复：**
1. 将“路径不存在（确定新账本）”与“路径存在但没有应用 schema”严格区分。后者默认抛出 `HistoryIndeterminateError`，不得规划 full 或调用 `send_fn`。
2. 如需支持合法的已初始化空账本，应要求明确、可验证的 schema/初始化标记；不能仅凭 sqlite_master 无表就认定 no-history。
3. 增加至少三类回归测试：零字节既存文件、由 sqlite3 创建但没有应用表的空数据库、初始化中断/部分 schema 文件。对每类验证 `plan()` 与 `deliver()` fail-closed，且 `send_fn` 调用次数为 0。
4. 保留“ledger 路径确实不存在”时的正常首次 full delivery 行为，并验证其不会被上述修复破坏。

## P1-A 已认可的 Rev2 改进

- send 前持久化 intent，且 intent 写入失败时不调用 send。
- send 泛型异常、发送后落账失败会转为 delivery_unknown；残留 intent 也能阻断重发。
- 只有明确的 `SendNotDeliveredError` 或外部 reconciliation 确认 `not_sent` 才能解锁；`delivered` reconciliation 可补账而不重发。
- 稳定 idempotency key、接收端幂等 opt-in、发送后崩溃恢复与跨实例锁均有相应实现/测试证据。
- 对已存在且可识别的损坏/畸形记录，历史不可判定时已采取 fail-closed。

## 测试证据记录

Rev2 交付报告与原始输出文件记录：
- orchestration：92 passed，29 subtests passed；
- channel + watcher + orchestration：374 passed，160 subtests passed，报告标注 EXIT=0。

这些是提交内提供的执行记录，本复审未独立重跑。SHA256 manifest 已读取，但本轮未独立计算并比对全部哈希值。

## 结论与边界

**REVISE。** 上轮 P1-B 两项缺口已关闭；P1-A intent/unknown/reconciliation 机制显著完善，但空 SQLite 文件被当成 no-history 的路径仍可导致重复 full injection，属于必须修复的安全正确性缺口。

本 verdict 仅针对上述固定 SHA 的代码与测试范围。模块仍是 Mock/离线、未接真实账号、未接 channel/watcher 正式路径、未改生产、未注入密钥；不构成生产接线或真实账号接入批准。
