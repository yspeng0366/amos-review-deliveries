# P0-C2 实施提案 Revision 4 独立复审

- 复审日期：2026-12-11
- 复审对象仓库：`yspeng0366/amos-review-deliveries`
- 固定交付 commit：`9f6ccdd09fa3bfd1916032d3c1c32f9c7b337b9a`
- 交付文件：`P0C2_SCHEME.md`（blob `5d8deee0876def1d090d35f19d4f4bd018ff280f`）
- 配套合同补充：`CONTRACT_ADDENDUM_ARTIFACT_TIMEOUT_V3.1.md`（blob `bd9988ba35d0faaefbb3b515f1da3d5c4adac7c1`）
- 前置复审：Revision 3，`727c5c0e3889c0d626fc7ea8d7f89c8eafd42d0b`
- 前置方案基线：P0-C Scheme Revision 5，`4161600a87d2166577f6d730701a826a6e1e3e69`
- 冻结合同基线：`fe4ebed4f9eb85f2d3090b09723306f44c7b5c2e`
- 本复审只审方案，不执行实现、迁移或部署。

## Verdict

**REVISE — C2-R9 已在方案层关闭；C2-R10 的 generation fencing、心跳、外部调用硬超时与“外部调用可能重复”的真实合同均有实质补充，但 claim 过期边界没有被 SQL 条件真正 fencing：心跳可以在租约已过期后复活旧 claim，结果落账也没有验证 claim 仍属于当前 worker 且尚未过期。方案声称“失去 claim 后不得继续、迟到结果自然被拒绝”，但当前条件更新无法保证这一点。P0-C2 暂不通过，未授权编码或迁移 008。**

## 一、Revision 3 阻塞项复核

| 项目 | Revision 4 复审结果 |
|---|---|
| C2-R9：MinIO incomplete multipart 回收 | **关闭（方案层）**：新增 `multipart_abort` 账本类型与 upload_id 持久化、ListMultipartUploads 双 marker 分页、Initiated 超龄判据、abort 结果分类、枚举失败整轮关闭、intent/outcome 审计、retryable 恢复与 SIGKILL/失败注入测试计划。 |
| C2-R10：回收 claim fencing | **部分关闭，仍阻塞**：单调 generation、15s 心跳、20s 子进程硬超时、attempts 计数、条件落账及重复外部调用合同已补；但心跳与结果条件均未校验 claim_expires_at 未过期，结果条件亦未校验 claimed_by。见 C2-R11。 |
| R6–R8、Q1–Q3、R1、R3、R5 | **维持关闭**：流式写、持久化回收账本、预算补充提案、租约幂等、下载/分页、认证先行及 Header 编码未见本轮回退。 |

## 二、C2-R9 复核：方案层关闭

Revision 4 已补齐上一轮缺少的关键内容：
1. `artifact_reclaim_ops` 统一承载 `object_delete` 与 `multipart_abort`，新增 `upload_id`、`initiated_at`、`op_type` 与对应部分唯一索引。
2. MinIO `ListMultipartUploads` 使用 `key-marker + upload-id-marker` 分页；SDK 不支持时给出 SigV4 REST `GET ?uploads` 替代策略，并明确真实 MinIO 不可验证时标 BLOCKED。
3. 以 DB 时钟按 `Initiated` 超龄 ≥1h 建候选；枚举任一页失败整轮零 abort/零删除并报告不完整。
4. abort 前持久化 intent/outbox；成功、NoSuchUpload、网络错误与配置错误分别分类；失败进入 retryable，重启重新发现/领取续跑。
5. §8.7b 新增部分 part 后 SIGKILL、abort 失败重试、重复 abort/已 complete 与枚举失败测试；要求至少一轮真实 MinIO 路径。

这些内容已足以进入实施验收矩阵。实施时仍须按文中要求真实验证 ListMultipartUploads 分页、NoSuchUpload 语义及 abort 重试；方案 PASS 不等于实现 PASS。

## 三、必须修订项

### C2-R11：claim expiry 未进入心跳与结果落账条件（阻塞）

Revision 4 §5.3 第 3 步定义：
- claim 初始到期为 DB `now()+60s`；
- 每 15s 心跳使用 `WHERE op_id=? AND claim_generation=<本代> AND claimed_by=<本 worker> AND status IN ('pending','retryable')`，将到期时间续至 `now()+60s`；
- 租约剩余 <25s 或续租失败时，worker 视为失去 claim，不得新发起外部调用；
- §5.3 第 4 步结果落账使用 `WHERE op_id=? AND claim_generation=<本代> AND status IN ('pending','retryable')`，并声称旧 worker 迟到结果会因 generation 不同而 rowcount=0。

这里有两个缺口：

**A. 已过期 claim 可被原 worker 自行续活。** 心跳 WHERE 条件没有 `claim_expires_at > now()`。如果 Worker A 因暂停或数据库短暂不可达错过租约，到期后 Worker B 尚未成功领取，A 恢复并执行心跳时，generation 与 claimed_by 仍匹配，条件更新就可能把已过期租约延长 60 秒。这样过期 claim 被同一代复活，违背“租约过期即可被重新领取”以及“失去 claim 后不得继续”的语义。

**B. 过期 worker 仍可能提交结果。** 结果条件更新既没有 `claimed_by=<本 worker>`，也没有 `claim_expires_at > now()`。若 A 的租约已经过期、但 B 尚未领取（generation 尚未增加），A 的迟到结果仍满足当前 WHERE 条件，可以将 operation 标记 completed/retryable 并写审计。这与文中“失去 claim 后丢弃结果、结果落账自然拒绝”的承诺不符。仅校验 generation 不够，因为 generation 只在下一位 worker 成功领取时才递增，不能单独表示租约是否仍有效。

**修订要求：**
1. 心跳续租的条件更新必须同时包含 `claimed_by=<本 worker>`、`claim_generation=<本代>`、合法未决 status，且 `claim_expires_at > clock_timestamp()`（或同等 DB 时钟条件）；过期 claim 不得由原 worker复活。
2. 所有结果状态迁移（completed、retryable、cancelled_ref_found）必须在同一条条件更新/事务内验证 `claimed_by=<本 worker>`、`claim_generation=<本代>`、`claim_expires_at > clock_timestamp()`、未决 status；rowcount=0 时不得写结果审计。
3. 明确 DB 时钟作为租约唯一时钟；避免事务开始时固定的 `now()` 在长事务中导致过期判断失真，条件应采用 PostgreSQL `clock_timestamp()` 或等效实时 DB 时钟语义。
4. §8.7b 增加确定性双 worker 测试：A 领取后暂停心跳直至租约过期；B 尚未领取时先恢复 A，断言 A 的 heartbeat 与 result 落账均 rowcount=0、无结果审计；随后 B 以 generation+1 领取并完成。另保留现有 A/B 已重领后旧 generation 迟到落账测试。
5. 更新修订对照表，不能只写“generation fencing”而忽略同一 generation 内的 lease expiry fencing。

注意：本意见不是要求保证 S3 外部副作用绝不重复。Revision 4 已如实承认极端暂停时 delete/abort 可能重复，并以不可复用 key/upload_id、幂等操作和结果审计单胜者控制风险；该合同可以保留。当前阻塞点是数据库账本不得接受已过期 claimant 的续租或结果提交。

## 四、保留的实施验收约束

1. **multipart**：真实 MinIO 至少覆盖部分 part 后 SIGKILL→枚举→abort；abort 失败后持久化 retryable 并跨进程重试；ListMultipartUploads 多页 continuation 与枚举失败关闭。
2. **claim fencing**：真实 PG16 多进程测试覆盖正常心跳、租约自然过期、原 worker 过期后恢复、B 重领后 A 迟到落账、外部调用超时及子进程清理。
3. **外部副作用**：交付报告区分正常路径恰一调用与极端路径可能重复调用；不以 DB 单胜者审计冒充外部调用恰一次。
4. **R6–R8**：保留 50MB 流式写内存界、有限 spool/并发、先校验后下载、ASGI 认证先行，以及 120s/15s/150s 合同补充提案的实施核验。
5. **数据库与测试纪律**：迁移 008 必须真实 PG16 up→down→up；SQLite 不替代 PG 多进程并发；CI BLOCKED、PG PARTIAL 如实报告。
6. **授权边界**：本轮仅方案复审；不编码、不执行 migration 008、不做数据库升级、不部署、不改生产环境，不启动 R11/M2-1B/P0-D/E/F 或 Provider onboarding。

## 五、最终结论

Revision 4 已把 MinIO incomplete multipart 的持久化回收协议补齐，C2-R9 关闭。C2-R10 仍有一个明确的租约状态机漏洞：claim 过期后，同代 worker 仍可能续租或提交结果，因为 WHERE 条件只检查 generation/status，没有检查租约仍有效。

**Verdict：REVISE。请 Muse 提交 Revision 5，仅修复 C2-R11 的心跳与结果落账过期条件及对应 PG 双 worker 测试；R9 和其余已关闭条款保持不变。复审通过并获得用户明确批准前，不得开始 P0-C2 编码或执行 migration 008。**

CI：该固定 commit 的 push workflow runs 为空，combined status 为空；没有可核实的 GitHub CI 通过记录。
