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
