task_id: p1-diehao-mechanisms-20261211
delivery_sha: baf6f7af6b60f76d53eeda57c28a99e2c6fc346d
review_round: 3
run_id: manual-review-p1-diehao-mechanisms-20261211-r3
verdict: REVISE
next_action: Complete ContextDeduper ledger schema validation so every supported legacy/current schema is positively identified; reject partially initialized deliveries tables before send_fn, and add a regression proving no send occurs when a non-validated required column (for example delivered_at) is missing.

# P1 叠号机制 Rev3 固定 SHA 复审

## 审查基准与范围

固定交付 commit：`baf6f7af6b60f76d53eeda57c28a99e2c6fc346d`。本审查只针对该 SHA，不以移动的 `master` 作为代码依据。

审查文件：
- `parallel/P1_DIEHAO_MECHANISMS_REPORT.md` Revision 3
- `orchestration/context_fingerprint.py`
- `orchestration/test_context_fingerprint.py`
- `orchestration/quota_selector.py`
- `orchestration/test_quota_selector.py`
- Rev3 SHA256 manifest 与两份测试输出
- `REVIEWS/DIEHAO_AMOS_NEXT_TASKBOOK_20261211.md` P1-A/P1-B 验收边界

**结论：REVISE。** Rev3 针对零字节、空 SQLite 和若干部分初始化形态增加了 fail-closed 行为；但 `context_deliveries` schema 的正向识别仍然过宽，仍存在“账本部分初始化却被当成无历史，随后先执行外部 send”的路径。该缺口直接落在本轮要关闭的 P1-A-R2-1 范围内，因此不能判定关闭。

## 已确认的修复与进展

1. **P1-B 同 task 重选：代码与测试覆盖了关键状态路径。** `failed_retryable` / `reconciled_not_submitted` 可为同一 task_id 创建下一 attempt；旧 attempt 的账号、错误分类、时间和选择原因保留。测试覆盖 rate-limit、quota-exhausted、auth/forbidden、pre-submit transient 家族、零冷却仍排除旧账号、多次失败保留历史，以及 completed 不重选。submission_unknown 的原 assignment 保持锁定，只有确认 not-submitted 才解锁。
2. **P1-B quota_unit：** 缺省时多个可比较数值单位混合会拒绝选号；显式单位只比较同单位候选；未知单位不会与已知单位比较；cost 判断和 remaining 排序限制在同一单位池内。现有测试覆盖混合单位、unknown unit、显式单位、边界 cost 和不可用候选不污染池。
3. **P1-A send/ledger 窗口：** Rev2 的 intent-before-send、稳定 idempotency key、unknown/pending 阻断、reconcile 和同事务落账机制仍在。Rev3 没有破坏这些路径。
4. **本轮新增空账本保护：** 路径不存在仍可作为确定无历史首次 full；路径已存在但无应用表、只有 attempts 表、或已识别表缺少被检查的关键列时，`_read_state()` 会抛 `HistoryIndeterminateError`。零字节、空 SQLite、三类部分初始化参数化测试均断言 `plan()` / `deliver()` / `mark_delivered()` fail-closed 且 `send_fn` 调用数为零。
5. manifest 与交付 commit 同批包含源码、测试、报告和原始测试输出；提交记录的 orchestration 99 passed、全套 380 passed / 1 skipped、160 subtests、EXIT=0 与报告一致。本次没有在独立运行环境重新执行测试；上述计数视为提交内测试证据，不表述为独立复跑。

## 必须修复

### P1-A / P0：deliveries 表仅做列子集检查，未识别完整受支持 schema

`ContextDeduper._read_state()` 当前对 `context_deliveries` 只要求以下列存在：

- `task_id`
- `agent_id`
- `context_revision`
- `fingerprint`
- `section_hashes_json`
- `record_checksum`

但没有要求 `delivered_at` 存在，也没有将当前 schema 与明确支持的 pre-Rev2 legacy schema / Rev2+ schema 做完整区分。只要一个已存在的 SQLite 文件恰好有上述六列、但缺少 `delivered_at`，且表中没有行，`_read_state()` 就会通过检查并返回 `prev=None`，把部分初始化账本当作确定无历史。

随后 `deliver()` 会据此规划 full；`_begin_attempt()` 可创建/补充 attempts schema 并持久化 intent，继而调用 `send_fn`。直到发送之后，`_commit_delivered()` 对该不完整表执行八列 INSERT 才会失败，最终只能进入 `delivery_unknown`。这虽阻止后续自动重发，却没有满足本轮要求的“发现已有部分初始化账本时，在任何外部发送之前 fail-closed”。

当前参数化部分 schema 测试仅覆盖：
- deliveries 表只有 task_id/agent_id；
- attempts 表单独存在；
- deliveries 表完整列 + 畸形 attempts 表。

它没有覆盖“deliveries 表包含当前检查的全部必需列，但缺少未纳入检查的 `delivered_at`”这一可通过当前校验的部分初始化状态。报告所称部分 schema 全部 fail-closed 因而尚未由实现或测试证明。

**修复要求：**
- 对已存在账本采用明确的 schema allowlist / versioned schema 判定：完整识别受支持的 legacy deliveries-only schema 与当前 schema；不能仅凭必需列的子集就认定账本有效。
- 至少验证每个受支持版本的完整列集合及关键约束；不符合任一受支持版本的表结构一律 `HistoryIndeterminateError(reason="ledger_schema_missing")`，不得通过自动 schema 补建后继续发送。
- 新增故障回归：创建一个已有 SQLite 文件，其 `context_deliveries` 包含当前六个必需列但缺少 `delivered_at`（另覆盖必要时的错误主键/约束形态）；断言 `plan()`、`deliver()`、`mark_delivered()` fail-closed，且 `send_fn` 调用次数为零。
- 保留路径不存在的首次 full、合法已初始化空账本、受支持 legacy migration 和 operator-confirmed discard 的既有行为。

## 测试证据评价

交付提交内记录：
- Rev3 新增 7 项回归：旧代码 5 failed / 2 passed；修复后 7 passed。
- orchestration：99 passed、29 subtests。
- channel + watcher + orchestration：380 passed、1 skipped、160 subtests，EXIT=0。

这些记录支持已覆盖场景的修复有效，但不能覆盖上述未纳入 schema 检查的列缺失路径。本次未独立复跑，不把交付者输出等同于独立测试结果。

## 边界与授权

本 verdict 仅针对 P1-A/P1-B Mock/离线模块。**不批准生产接线、真实账号接入、真实额度抓取、凭据注入、Cue 注入或新增费用。** P2 不在本轮范围。修复后请提交新的固定 SHA、更新 manifest/测试输出，再请求复审。
