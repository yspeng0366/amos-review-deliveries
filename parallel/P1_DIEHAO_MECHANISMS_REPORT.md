# P1 叠号机制选择性吸收交付报告（上下文指纹去重 + 额度感知选号 Mock）

- 任务书：`REVIEWS/DIEHAO_AMOS_NEXT_TASKBOOK_20261211.md` 第 2、3 节（P1-A / P1-B）
- 基线：交付仓 master `be00c09`（零费用 E2E final5 committed 后）
- P1-A 实现 commit：`39f0e91b30fb13fd4bf4d67aa87414ff5f757414`（本地合并 `9c58c57fa3854bb200a482574e75666cb77cfdce`）
- 状态：**Mock/离线交付，非生产**。不接真实账号、不抓额度、不改生产、不注入密钥、零新增费用。两模块均为新增独立组件，未接入 channel/watcher 正式路径，调用方显式 opt-in。

## P1-A 上下文指纹去重（orchestration/context_fingerprint.py，483 行）

盘点先行：仓内无共享上下文拼装（仅 watcher pointer 文本拼接），故新增独立模块，不重写现有路径。详见 `orchestration/README.md`。

- Bundle 五段（shared_context/role/skills/task_summary/version 含 context_revision），缺段/多段拒绝；规范化 NFC、CRLF→LF、去尾空白，skills 集合化去重排序。
- Fingerprint = sha256 域分隔 + 规范化 JSON（sort_keys、紧凑分隔符）；任一段变化（含 task/context revision）即新指纹。
- SQLite 账本按 (task_id, agent_id, context_revision) 只存 fingerprint+分段 hash+校验和，不存内容，不跨 task/agent 复用。
- 决策：reference（未变只引用不重发）/ incremental（只发变化段）/ full（无历史、账本损坏、hash 不匹配、畸形记录 → 安全全量，绝不猜测已同步）。
- deliver() plan→send→落账在 flock 独占锁内串行，send 成功后才落账，失败不落账可重试；并发同 task/agent 未变上下文只发送一次。
- 凭据形状字段名/值在 fingerprint/payload/prompt/日志/账本之前整体拒绝，只报字段路径不报值；日志只含 task/agent/action/reason/指纹前缀。

任务书 5 项必测全覆盖：同输入同指纹；role/skills/context/task revision 变化改指纹；相同上下文重试不重复注入；历史丢失安全全量；并发同 task/agent 不冲突。另加增量 payload、跨 task/agent 不复用、账本损坏/hash 不匹配/畸形全量、send 失败不落账、凭据拒绝不入 prompt/日志/账本。**24 passed**。

## P1-B 额度/冷却感知选号 Mock（orchestration/quota_selector.py，790 行）

纯内存策略层，不接真实账号、不抓额度、无凭据字段。详见 `orchestration/quota_README.md`。

- 数据模型 AccountQuota：provider/account_id（非凭据标签，凭据形状拒绝）/kind(primary|disposable|worker)/remaining/quota_unit/reset_at/cooldown_until/last_success_at/last_error_class/observed_at/source/confidence/eliminated。
- known/unknown/stale 三态：缺失 = unknown ≠ unlimited，默认剔除；过期/reset 后旧观测/未来观测 = stale，默认剔除，reset 后须新观测才 known。边界语义明确（cooldown 到期点、stale 年龄、reset 点）。
- 主号固定：primary 永不进自动轮换；pinned 只选该号、不合格不 fallback。
- 并发：同账号串行互斥、跨账号 max_parallel 上限、已开始任务不迁移；peek 只解释不占位。
- 失败分类驱动冷却/剔除：rate_limited 冷却可换号；quota_exhausted 冷却至 reset；auth_failed/forbidden 剔除至人工 reinstate；transient 类短冷却；invalid_request 不冷却不换号；**submission_unknown/unknown_error fail-closed 不换号不重发**，须人工确认未提交才解锁。
- 排序确定性：known → reset 最早（先烧到期额度）→ remaining 最多 → confidence → 身份字典序。每次选择返回全部候选评估 + reason_chain，审计记录 JSON 可序列化、只含身份标签。

任务书 7 项必测全覆盖：quota 过期/unknown/zero/reset 边界；cooldown 生效/到期；provider 错误分类；主号固定不轮换；同账号并发互斥；submission_unknown 不换号重发；选择可解释可审计。**34 tests passed**。

## 合并复跑取证（2026-12-11 本轮收尾实测）

- `pytest orchestration/ -v`：**58 passed**（24+34），EXIT=0。原始输出 `evidence/p1_diehao_mechanisms_orchestration_tests.txt`。
- `pytest channel/ watcher/ orchestration/ -q`：**339 passed, 1 skipped, 131 subtests passed**，EXIT=0。原始输出 `evidence/p1_diehao_mechanisms_full_tests.txt`。
- 环境：Python 3.12.3，pytest 9.2.0。

## 边界与未做

- Mock/离线：未接真实账号、未抓真实额度、未接 channel/watcher 正式路径、未改生产、未注入密钥、零费用。
- P2（有界编排/adapter 契约）未在本轮范围，等复审 verdict 与任务书排期。
- Cue 注入与生产接线仍等用户授权，不变。

## 证据清单

- `evidence/p1_diehao_mechanisms_orchestration_tests.txt`
- `evidence/p1_diehao_mechanisms_full_tests.txt`
- `evidence/MANIFEST_P1_DIEHAO_MECHANISMS.sha256`

## Revision 2（2026-12-11，关闭复审 REVISE ff034bb）

双车道并行（worktree 隔离）：车道A `agent/p1-rev2-a` c4144f1、车道B `agent/p1-rev2-b` 3a997b2，合并入 master。

### P1-B P0 同 task_id 可审计重选
- rate-limit/quota-exhausted/auth/forbidden/transient 家族失败后任务进 `failed_retryable`，同 task_id 再次 select 创建下一 attempt 换号；`AttemptRecord`+`task_attempt_history()` 全程审计（账号/错误/起止时间/选择与结果原因，JSON 可序列化）。
- 此前失败账号对该任务永久剔除（previous_attempt_excluded，冷却过期/retry_after=0 也不选回）；completed、submission_unknown（含 unknown_error）、invalid_request（failed_terminal）绝不重选重发；pinned 无 fallback，peek 不建 attempt。

### P1-A P0 send/落账重复注入窗口
- intent 先行：send 前持久化 attempt/intent（synchronous=FULL）+稳定 idempotency key（链式派生，同逻辑投递重试同 key）；intent 写失败绝不调用 send_fn；delivered 与 attempt 状态同事务落账。
- send 泛型异常/落账失败→持久化 `delivery_unknown` 阻断自动重发（残留 intent 同等阻断，覆盖崩溃窗口）；只有 reconcile(key,"not_sent") 解锁或 reconcile(key,"delivered") 补账；SendNotDeliveredError 为唯一确定未发送信号；idempotent_receiver=True 才允许同 key 自动重试。
- 账本损坏区分确定无历史（full/no_history）与历史不可判定（HistoryIndeterminateError fail-closed，不自动 full resend）；mark_delivered 与 deliver/reconcile 共用线程锁+flock，契约写入 docstring。行为变更：plan() 在 pending unknown/不可判定历史时抛错。

### P1-B P1 quota_unit 可比性 + 次要加固
- 缺省 quota_unit 时数值池跨多已知单位拒绝选择（mixed_quota_units，须显式拆分）；未知单位不与已知比较；仅未知单位 ranking 不用 remaining 数值。
- cooldown/retry_after finite 非负校验（拒 NaN/Inf/负/bool）；AccountQuota kind/source/last_error_class 与 record_outcome.error_class Enum 类型校验。

### Rev2 实测
- 新测试旧代码红：车道A 15 failed/21 passed；车道B 55 tests FAILED（failures=27, errors=15）。
- 合并后 orchestration **92 passed, 29 subtests**；channel+watcher+orchestration **374 passed, 160 subtests，EXIT=0**。原始输出 `evidence/p1_diehao_rev2_orchestration_tests.txt`、`evidence/p1_diehao_rev2_full_tests.txt`，清单 `evidence/MANIFEST_P1_DIEHAO_REV2.sha256`。
- 边界不变：Mock/离线，未接真实账号、未改生产、未注入密钥、零费用；P2 不在本轮。

## Revision 3（2026-12-11，关闭复审 REVISE 0daffdf / P1-A-R2-1）

### 已有空 SQLite 文件误判确定无历史 → fail-closed
- `ContextDeduper._read_state()` 严格区分「ledger 路径不存在（确定新账本，full/no_history）」与「路径已存在但无应用 schema」：后者一律抛 `HistoryIndeterminateError(reason="ledger_schema_missing")`，`plan()`/`deliver()`/`mark_delivered()` 均不规划 full、不调用 send_fn。覆盖零字节/截断文件、空 SQLite 数据库、foreign schema、初始化中断（仅 attempts 表、无 deliveries 表）。
- 部分 schema 一并 fail-closed：deliveries 缺必填列、attempts 缺必填列（此前 attempts 畸形走 ledger_unreadable，现统一 ledger_schema_missing）。
- 合法已初始化空账本的判定改为「应用 schema 存在且无行」；pre-Rev2 legacy deliveries-only 账本（含行）迁移行为保留不变。
- 解锁路径不变：operator 确认外部可安全全量重发后 `discard_untrusted_history(operator_confirmed=True)`，随后 full 投递。

### Rev3 实测
- 新增 7 项回归测试（零字节、空 SQLite、3 类部分初始化参数化、路径不存在仍首次 full、operator discard 解锁）：旧代码 **5 failed, 2 passed**（红），修复后 **7 passed**；每类均断言 plan/deliver/mark_delivered fail-closed 且 send_fn 调用次数为 0。
- orchestration **99 passed, 29 subtests**；channel+watcher+orchestration **380 passed, 1 skipped, 160 subtests，EXIT=0**。原始输出 `evidence/p1_diehao_rev3_orchestration_tests.txt`、`evidence/p1_diehao_rev3_full_tests.txt`，清单 `evidence/MANIFEST_P1_DIEHAO_REV3.sha256`。
- 边界不变：Mock/离线，未接真实账号、未改生产、未注入密钥、零费用；P2 不在本轮。

## Revision 4（2026-12-11，关闭复审 REVISE 6e5bd80 / P1-A schema 正向识别）

### ledger schema allowlist 正向判定
- `_read_state()` 不再做列子集检查：已存在账本必须被正向识别为受支持版本之一才允许 plan/send——legacy（7 列 deliveries、无 attempts）或 current（8 列 deliveries + 14 列 attempts）；签名含列名、列序、类型、NOT NULL、主键位置，任一偏差（含缺 `delivered_at`、多未知列、错主键、必填列可空、current 无 attempts、legacy 带 attempts、valid schema 旁有 foreign 表）一律 `HistoryIndeterminateError(reason="ledger_schema_missing")`，在任何 send_fn 调用之前 fail-closed，不靠自动补建 schema 后继续发送。
- 保留行为：路径不存在首次 full、合法已初始化空账本（current/legacy 空表）首次 full、legacy migration、operator-confirmed discard 解锁空文件。

### Rev4 实测
- 新增 9 项回归（8 类不支持 schema 形态参数化 + 受支持 schema 仍接受）：旧代码 **8 failed, 1 passed**（红），修复后全过；每类断言 plan/deliver/mark_delivered fail-closed 且 send_fn 调用次数为 0。
- orchestration **108 passed, 29 subtests**；channel+watcher+orchestration **389 passed, 1 skipped, 160 subtests，EXIT=0**。原始输出 `evidence/p1_diehao_rev4_orchestration_tests.txt`、`evidence/p1_diehao_rev4_full_tests.txt`，清单 `evidence/MANIFEST_P1_DIEHAO_REV4.sha256`。
- 边界不变：Mock/离线，未接真实账号、未改生产、未注入密钥、零费用；P2 不在本轮。

## Revision 5（2026-12-11，关闭复审 REVISE f3f9998 / generated column 与 schema 对象）

### table_xinfo + schema 对象 allowlist
- 列签名改用 `PRAGMA table_xinfo` 并把 hidden 标志纳入签名（普通列须为 0）：stored/virtual generated column 不再能绕过 allowlist 在 send 后才让位置 INSERT 失败。
- schema 对象正向检查：只允许两张应用表、PK autoindex 与两个已知 attempts 索引（名/表/列/非 unique 精确核对）；trigger、view、额外/unique index 一律 send 前 `ledger_schema_missing` fail-closed。表 DDL 含 CHECK/DEFAULT/COLLATE/REFERENCES/GENERATED/STRICT/WITHOUT ROWID、或存在 foreign key，同样拒绝——均不在受支持 schema 内。
- 旧 intent 故障注入测试随之更新：trigger 本身即不支持对象，存在期间 pending_delivery 亦 fail-closed，删除后恢复正常投递。

### Rev5 实测
- 新增 7 项回归（stored/virtual generated、trigger、extra UNIQUE index、CHECK、DEFAULT、view）：旧代码 **7 failed**（红），修复后全过；每类断言 plan/deliver/mark_delivered fail-closed 且 send_fn 调用次数为 0。
- orchestration **115 passed, 29 subtests**；channel+watcher+orchestration **396 passed, 1 skipped, 160 subtests，EXIT=0**。原始输出 `evidence/p1_diehao_rev5_orchestration_tests.txt`、`evidence/p1_diehao_rev5_full_tests.txt`，清单 `evidence/MANIFEST_P1_DIEHAO_REV5.sha256`。
- 边界不变：Mock/离线，未接真实账号、未改生产、未注入密钥、零费用；P2 不在本轮。

## Revision 6（2026-12-11，关闭复审 REVISE 3b1e69b / autoindex 精确索引集）

### 每表索引集精确枚举（含 sqlite_autoindex_*）
- 不再靠过滤 `sqlite_%` 的对象扫描判断索引完整性：每张受支持表用 `PRAGMA index_list` 枚举全部索引（含 PK/UNIQUE 约束产生的 `sqlite_autoindex_*`），用 `index_xinfo` 核对 key 列/排序/校对，并核对 name/unique/origin/partial，须与期望集合精确相等——deliveries 仅 PK autoindex；attempts 为 PK autoindex + 两个已知非唯一索引（必需集合，缺失即部分初始化拒绝）。表级/列级 UNIQUE、同名 partial/DESC 索引、缺失必需索引一律 send 前 fail-closed；DDL 关键字扫描同步加入 UNIQUE。

### Rev6 实测
- 新增 5 项回归（表级 UNIQUE、列级 UNIQUE、缺必需索引、同名 partial、同名 DESC）：旧代码 **5 failed**（红），修复后全过；每类断言 plan/deliver/mark_delivered fail-closed 且 send_fn 调用次数为 0。受支持 current 空账本测试补齐两个必需索引后仍首次 full。
- orchestration **120 passed, 29 subtests**；channel+watcher+orchestration **401 passed, 1 skipped, 160 subtests，EXIT=0**。原始输出 `evidence/p1_diehao_rev6_orchestration_tests.txt`、`evidence/p1_diehao_rev6_full_tests.txt`，清单 `evidence/MANIFEST_P1_DIEHAO_REV6.sha256`。
- 边界不变：Mock/离线，未接真实账号、未改生产、未注入密钥、零费用；P2 不在本轮。
