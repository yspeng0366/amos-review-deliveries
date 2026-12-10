# AMOS P0-C 方案 Revision 2（仅设计，待复审授权后实施）

- 日期：2026-12-11
- 授权与审查依据：`REVIEWS/P0B_REVISION6_REVIEW_20261211.md`（交付 `4abde778e49aef360150b096fd97471312aa8445`，P0-B PASS、P0-C 仅授权方案）；`P0C_SCHEME.md`（交付 `181bd715bb062737737b02b571a529b8d56df99a`）；`REVIEWS/P0C_SCHEME_REVIEW_20261211.md`（交付 `07167c540f1b5ecd2fd7d5ab808c22e99fd2d044`，Verdict **NEEDS REVISION**，D1–D5 已裁定，另有阻断修正 A–G）。
- 本文件逐项落实 D1–D5 与 A–G。**本文件不含实现代码；P0-C1/P0-C2 实施、迁移 007、任何数据库升级、部署与生产动作均未授权**，须本 Revision 2 复审通过并另行明确批准后才可开工。
- 合同依据：V3.1 冻结合同（`AMOS_CHATGPT_MUSE_INTEGRATION_TECHNICAL_PLAN_V3.md` §5.6–§5.15、§6、§7、§8.1、§8.3、§9；`P0_AUTHORIZATION_DESIGN.md` §3、§4、§6、§7、§8；`P0_IMPLEMENTATION_PLAN.md` P0-C 行）。除 §5 明示的执行元组校验方式外，不修改冻结 wire contract；如复审认为该方式仍属合同修订，停工按合同修订流程单独送审，不自行变更。
- 实现基线：私有实现仓 `yspeng0366/amos-hub-impl` HEAD `b73d2997406c5113bcfa55f97aa7a4378a702e03`；P0-B 已验收（交付 `d69bb5198644ff8e5c538de06c87f163a78db6c5`）。PostgreSQL 覆盖仍 **PARTIAL**、CI 仍 **BLOCKED**，本方案不改变这两项标注。
- 边界确认：生产 VPS/DB/Redis/容器/Caddy/防火墙/DNS/凭据与生产数据、`source_snapshot/`、原始证据全部不动；不启 R11/M2-1B/P0-D/E/F、不接 Cue/豆包/Today/Hark Provider、不新增付费 API/套餐、不提交秘密。

## 1. 目标与范围切分（D1）

在 P0-B 身份/owner/对象级授权之上，补齐 Muse 执行端外部协议与租约机制，使「ChatGPT 创建 → Muse 领取执行 → 回传结果」在非生产环境可闭环。按 D1 裁定拆为两个子批次，**两者都独立固定 SHA 复审通过，P0-C 才算完成**；拆分仅为交付体积与可审查性，不把 Artifact 上传移出冻结 P0-C 端点范围：

- **P0-C1（核心协议）**：claim、ack、renew、progress、result、release、cancel-ack（§4，D4 新增）、租约回收/fencing、claim 幂等、取消 202/确认联动、deadline/租约裁定扫描器（D3）。
- **P0-C2（Artifact 上传）**：Muse Artifact 上传端点及其七元组授权、内容校验（multipart/魔数/大小）、存储与元数据一致性、上传幂等。P0-B 既有 ChatGPT Artifact 只读/下载路径不变；不做 MinIO 后端重设计。

P0-C2 细节（端点矩阵、校验规则、一致性与幂等设计、测试矩阵）在 P0-C1 获批实施前另行以方案补充件送审，或随 P0-C1 交付报告一并提交复审裁定；本 Revision 2 的其余章节以 P0-C1 为主，§2 文件表标注 C2 文件归属。

### 1.1 P0-C1 功能要点

1. **claim**：`POST /muse/v1/tasks/claim`（scope `tasks:claim`），请求 `supported_task_types`*（1–32 项）、`claim_request_id`*（客户端 UUID）、`capabilities`、`max_tasks`（1–10，缺省 1）、`wait_seconds`（0–25 长轮询，缺省 0，D5）；空领取返回 `200 {tasks:[]}` 非错误；审计 `task.claim`（含空领取 `outcome=empty`）。
2. **租约建立**：claim 即转 `claimed` 并写租约：`lease_owner=principal_id`、新 `lease_id`、新 `execution_id`、`fencing_token` 严格递增、`lease_expires_at=now+120s`（且不超过 `deadline_at`）、`claim_count+1`。响应含 `task_id/objective/payload/required_agents/deadline_at/lease_id/fencing_token/lease_expires_at/execution_id`。
3. **ack / renew / release**：`ack`（`tasks:claim`，`claimed→running`，同 lease 重复 ack 幂等 200，凭据见 §8）；`renew`（`tasks:execute`，到期 = now+120s 只延不缩、不超 `deadline_at`、取消后规则见 §9；执行端建议 40s 周期续租）；`release`（`tasks:execute`，回 `queued`、清租约字段、fencing 基数不回退；语义保持冻结 §5.12，**不兼作取消**，D4；重放凭据见 §8；第五次领取 release 的终局见 §7）。
4. **回收与上限**：租约过期回收、deadline 裁定与扫描器见 §6（D3）；`max_claims=5` 边界见 §7（修正 D）。
5. **执行元组校验**：见 §5（修正 C）。写入类操作以带条件 UPDATE 落地（`WHERE id AND lease_owner AND lease_id AND fencing_token AND status NOT IN 终态`），影响行数 0 即拒绝，防过期执行者覆盖新租约。
6. **错误语义**：非 lease_owner / 不存在统一 `404`（不可见，不泄露存在性）；租约过期且未被接管 `410 lease_expired`；fencing 已被新租约取代 `409 stale_fencing_token`；终态写入/终态 release/终态 renew `409 state_conflict`；`claimed` 未 ack 时 progress `409`；参数越界（类型为空/超 32、`max_tasks`/`wait_seconds` 越界）`422`；领取过频 `429`（claim 60 req/min/principal，跨进程强制见 §10，带 `Retry-After`）。
7. **幂等**：claim 幂等含并发竞态路径见 §11（修正 B）；ack/release/cancel-ack 重放凭据见 §8（修正 F）。
8. **取消 202 联动**：见 §4 与 §9（D4、修正 G）。

## 2. 文件范围（实施时，全部在私有实现仓）

| 文件 | 批次 | 变更 |
|---|---|---|
| `app/p0c_api.py`（新增） | C1（C2 上传路由同文件或 `app/p0c_artifacts.py`，C2 送审时定） | `/muse/v1/tasks/claim|{id}/ack|renew|progress|result|release|cancel-ack` 路由与请求/响应 Schema；取消 202 联动改 `app/p0b_api.py` 既有 cancel 路由 |
| `app/lease.py`（新增） | C1 | 租约服务：claim 事务（候选扫描见 §3、幂等见 §11）、惰性回收与统一裁定函数（§6）、执行元组校验（§5）、条件 UPDATE 写入守卫、重放凭据读写（§8） |
| `app/scanner.py`（新增） | C1 | 周期扫描器：以 ≤30s 间隔调用 §6 统一裁定函数；可独立进程运行（非生产部署形态在实施交付中说明），含单次扫描函数供测试直接调用 |
| `app/models.py` | C1 | 新增 `ClaimRequest`、`LeaseReceipt`、`RateLimitBucket`、`PollSession` 模型（§12）；Task 新增 `task_type`（可空，D2）、`cancel_requested_at`；既有租约字段 P0-B 已建，原则上不改 |
| `migrations/versions/007_p0c_claim.py`（新增） | C1 | §12 全部表/列/索引；可逆 down；仅非生产库，实施获批后执行 |
| `app/principal_auth.py` | C1 | 复用 P0-B principal/scope 解析；claim 限流与长轮询并发计数走 §10 的 PG 机制，不改既有语义 |
| `app/audit_outbox.py` | C1 | 复用既有 outbox；新增审计动作 `task.claim/ack/renew/release/cancel_ack/reclaimed/timed_out/max_claims_exceeded`（renew 可采样、失败必记） |
| `tests/test_p0c_claim.py`（新增） | C1 | SQLite 层 API 矩阵 |
| `tests/test_p0c_pg.py` + `tests/pg_scenarios.py` 扩展 | C1 | PG 并发领取/回收/fencing/幂等竞态/限流/扫描器场景（复用 `tests/pg_guard.py` 临时库隔离） |
| 交付仓 | C1/C2 各自 | 交付报告 + 脱敏源码快照 + evidence（沿 P0-B 固定 SHA 模式） |

不触碰：生产任何文件、`source_snapshot/`、既有迁移 001–006、CI workflow（仍 BLOCKED，不以本地结果冒充）。

## 3. 候选选择与 capability 过滤（修正 A）

原方案「先按类型锁行 LIMIT max_tasks、再应用层过滤 capabilities」会让队首不兼容任务饿死后续兼容任务，废弃。Revision 2 算法（单 claim 事务内完成，PG）：

1. 事务前段先做 §6 惰性回收/裁定。
2. 候选扫描分批进行：每批 `SELECT ... WHERE status='queued' AND task_type = ANY(:types) AND task_type IS NOT NULL AND claim_count < 5 AND (deadline_at IS NULL OR deadline_at > now()) AND id NOT IN (:seen_ids) ORDER BY created_at, id FOR UPDATE SKIP LOCKED LIMIT 100`。
3. 对每批在应用层做 capability 匹配：任务 `required_agents` 须为 claim `capabilities` 的子集（`required_agents` 为空视为无要求、恒匹配）；兼容任务按序收集至 `max_tasks` 即停；不兼容任务仅在本事务内被行锁、状态不变、仍为 `queued`，不被领取、不被改序，事务提交后立即可被其他 claim 扫描（其他并发 claim 以 `SKIP LOCKED` 跳过被锁行，不阻塞）。
4. 若一批未凑满且批大小 = 100（可能还有更多候选），把本批 id 加入 `seen_ids` 继续下一批；批大小 < 100 或无行返回即队列扫尽，返回已收集结果（可为空，`200 {tasks:[]}`）。
5. 安全上限：单 claim 事务最多扫描 1000 个候选（10 批）；达上限仍未凑满时返回已收集的兼容任务（可为部分/空），并在审计中记 `scan_capped=true` 与扫描计数，不无限持锁。正常队列深度下不应触顶；触顶是可观测信号而非静默丢弃——未扫到的兼容任务在下一次 claim 仍可被领。
6. 选中任务在同一事务内 UPDATE 建租约（fencing+1 等，§1.1.2），写 claim 幂等记录、事件与 outbox 后 commit；任一步失败全回滚，审计失败按 P0-B 语义 503 且操作不执行。

SQLite 降级：无 `SKIP LOCKED`，以 `BEGIN IMMEDIATE` 写锁 + 条件 UPDATE（`WHERE status='queued'`，影响行数校验）保证单领取；分批扫描逻辑相同。SQLite 层只验语义正确性，并发强度结论以 PG 为准，不以 SQLite 代替 PG 验收。

必测（PG）：队首多条不兼容、其后有兼容任务时，claim 领到兼容任务且不兼容任务保持 `queued` 可被另一 principal 随后领走（§13.9）。

## 4. 取消确认端点 cancel-ack（D4）

新增显式取消确认操作，不复用 release、不借道 result：

- **端点**：`POST /muse/v1/tasks/{id}/cancel-ack`，scope `tasks:execute`，仅 Muse principal。
- **请求**：`lease_id`*、`fencing_token`*；`execution_id` 可选（若带须与当前租约绑定值一致，§5）。无其他业务字段。
- **前置条件**：任务 `status='running'`（或 `claimed`，见下）且 `cancel_requested=true`，且请求元组与当前租约一致、租约未过期。
- **成功**：单事务内转 `cancelled`、作废租约（清 `lease_owner/lease_id/execution_id/lease_expires_at`）、`fencing_token+1`、写任务事件 + 审计 outbox（`task.cancel_ack`），返回 `200 {task_id, status:"cancelled"}`。此后旧执行者一切写入 409。
- **claimed 情形**：`claimed` 任务被 ChatGPT 取消时按冻结 §5.13 立即作废租约+fencing 递增→`cancelled` 返回 200（Hub 侧完成，不等执行者）；此后 cancel-ack 到达时任务已终态，按下条冲突处理。cancel-ack 的正常路径只服务于 `running`+202 情形。
- **重放**：同 principal、同 `lease_id`+`fencing_token` 的重复 cancel-ack，凭 §8 重放凭据返回同一 `200` 结果，不重复转状态、不重复递增 fencing。
- **错误**：非 lease_owner / 不存在 `404`；租约已被新租约取代（fencing 不符）`409 stale_fencing_token`；任务已终态且无匹配重放凭据 `409 state_conflict`；`cancel_requested=false` 时调用 `409 state_conflict`（无待确认取消）；租约过期未接管 `410 lease_expired`（此时由 §6 裁定路径强制 `cancelled`，见 §9）；scope 不足 `403`。
- **与 result 的关系**：Result Envelope `status` 仍仅 `succeeded/partial/failed`（合同 §6）；禁止以 `failed/error.code=cancelled` 冒充取消确认，服务端对该组合返回 `422` 并记安全审计（除非冻结合同正式修订）。
- **API 矩阵**：cancel-ack 加入 §13.14 的 §5.15 逐行对账（方法/路径/身份/scope/成功码/幂等键），偏差逐条列明。

## 5. 执行元组校验与冻结 Schema 对齐（修正 C）

`P0_AUTHORIZATION_DESIGN.md` §3 要求校验七元组（含 `execution_id`），但 V3.1 请求示例中 ack/renew/progress/release 只带 `lease_id`+`fencing_token`，并非全部客户端携带 `execution_id`。Revision 2 明示校验方式，不谎称七元组全部由客户端提供：

| 元组项 | 来源 | 校验方式 |
|---|---|---|
| `principal_id == lease_owner` | 认证上下文 | 服务端比对；不符统一 404 |
| `lease_id` | 客户端请求* | 与任务当前 `lease_id` 比对 |
| `fencing_token` | 客户端请求* | 与任务当前 `fencing_token` 比对；旧值 409 `stale_fencing_token` |
| `execution_id` | **服务端绑定** | claim 时生成并与 `lease_id` 一一绑定存于任务行；每次写入服务端校验当前行 `execution_id` 与该 `lease_id` 的绑定未变（租约被回收/接管时两者同时更换，旧 `lease_id` 必然不符）。客户端**可选**携带 `execution_id`（claim 响应已下发）：携带时必须与绑定值一致，不一致 `409 stale_fencing_token`；不携带不视为缺项。此为对冻结 wire 的兼容扩展（新增可选字段），不删除/改名任何冻结字段 |
| `lease_expires_at` 未过期 | 服务端时钟 | 过期未接管 410；已被接管则 lease/fencing 不符 409 |
| 任务状态合法 | 服务端 | 非法状态 409 `state_conflict`（含终态写入） |
| scope 匹配 | 认证上下文 | 不足 403 |

适用操作：ack/renew/progress/result/release/cancel-ack 及 P0-C2 Artifact 上传/下载。写入守卫以条件 UPDATE 原子落地：`WHERE id AND lease_owner=:principal AND lease_id=:lease AND fencing_token=:fencing AND status NOT IN 终态`，影响行数 0 即按上表分类拒绝；`execution_id` 绑定校验在同一事务行锁内完成，不做无锁先查后写。

## 6. Deadline / 租约裁定：惰性 + 扫描器（D3）

裁定为两者并用，共享同一事务性、幂等裁定函数 `adjudicate(now)`（`app/lease.py`），扫描器与惰性路径不各写一套逻辑：

- **触发点**：(a) claim 事务前段惰性回收；(b) 任务读取路径——读到已过期任务时先调用/反映同一裁定，不把逾期任务继续呈现为可执行；(c) 周期扫描器 `app/scanner.py`，间隔 **≤30 秒**（缺省 10 秒，可配置但上限钳制 30 秒），满足冻结 §8.3 deadline 合同。
- **裁定规则**（行锁 + 条件 UPDATE，事件与审计 outbox 同事务原子写，作废租约并递增 fencing 使迟到写入被拒）：
  - `deadline_at` 已到且非终态 → `timed_out`（含 queued/claimed/running；running 且 `cancel_requested=true` 时优先 `cancelled`，见 §9）。
  - 租约过期且 `cancel_requested=true` → `cancelled`（§9 宽限终点）。
  - 租约过期、未取消、`claim_count >= 5` → `failed/max_claims_exceeded`（§7）。
  - 租约过期、未取消、`claim_count < 5` → 回 `queued`、清租约字段、`claim_count` 不清零、fencing 基数不回退，写 `task.reclaimed` 事件+审计。
- **幂等与并发**：裁定函数对同一任务重复/并发调用只生效一次（状态条件 UPDATE 影响行数判定）；扫描器多实例并行安全（行锁/`SKIP LOCKED` 分批圈定到期行，批大小有界）。
- **运行形态**：扫描器为独立进程入口（`python -m app.scanner`），非生产环境随 API 一同拉起；实施交付须含扫描器执行证据（真实进程以 ≤30s 间隔裁定一条到期任务的原始输出），列入 P0-C1 验收（§14）。不实施/不运行扫描器即不声称符合 §8.3——本方案选择实施，不提合同变更。
- 时钟以服务端 `now()` 为准；测试用可注入时钟或直接改 `lease_expires_at/deadline_at` 构造到期，不 sleep 等真实时长（扫描器间隔测试以注入的短间隔验证调度逻辑，生产配置钳制 ≤30s 单独断言）。

## 7. max_claims 边界（修正 D）

`max_claims=5` 的确切语义：任务一生最多被领取 5 次；第五次领取若未达终态，任务直接转 `failed`，**不存在第六次领取**。事务点定义：

- **显式 release**：release 事务内先校验元组；若当前 `claim_count >= 5`，不回 `queued`，同事务转 `failed`（`error.code=max_claims_exceeded`）、作废租约、fencing+1、写事件+审计，release 仍返回 200（响应含 `status:"failed"` 供执行端知悉）；`claim_count < 5` 才回 `queued`。
- **租约过期**：§6 裁定在回收点判定 `claim_count >= 5` → `failed/max_claims_exceeded`，不回 `queued`。
- **claim 侧双保险**：候选查询恒带 `claim_count < 5`（§3）；即便存在历史脏数据（`queued` 且 `claim_count >= 5`），也永不被领，并由扫描器裁定为 `failed/max_claims_exceeded`。
- **result 终态优先**：第五次领取正常提交 result（succeeded/partial/failed）按 result 终态落库，不被 max_claims 覆盖；cancel-ack 确认取消同理转 `cancelled`。
- 必测：第五次 claim 后 release → `failed` 且后续 claim 领不到；第五次 claim 后租约过期经裁定 → `failed`；前四次 release/过期正常回 `queued` 且 `claim_count` 累计不清零（§13.5）。

## 8. ack / release / cancel-ack 重放凭据（修正 F）

租约字段清除后，服务端须能证明重放请求对应此前那次操作，且无关/过期调用者拿不到假 200。机制：持久化重放凭据表 `lease_receipts`（§12），键 `(task_id, lease_id, action)`，记录 `principal_id`、`fencing_token`、`outcome_status`、`response_json`、`created_at`；ack/release/cancel-ack 成功时在同一事务内写凭据。

- **重放命中**：请求元组与凭据完全一致（同 principal、同 `lease_id`、同 `fencing_token`、同 action）→ 返回凭据中同一响应（200），不重复执行状态转换、不重复递增 fencing、不重复写事件（审计记 `replay=true`）。
- **不命中**：凭据不存在或任一项不符 → 按当前任务状态正常判定：非 owner/不存在 404、已被新租约取代 409 `stale_fencing_token`、终态 409 `state_conflict`。跨 lease（旧 lease 的 release 打到新租约上）、跨 principal 重放均不得 200。
- **ack 特例**：ack 后租约仍在（`running`），重复 ack 先走当前元组校验幂等 200；凭据作为任务已终态后迟到 ack 重放的判定依据（命中凭据返回原 200，否则 409）。
- **保留期**：凭据至少保留 24 小时（索引 `created_at` 供清理；清理任务不在本期，仅留索引与保留期声明）；保留期外重放按不命中处理。
- 必测：release 后同元组重放 200 且任务不被二次影响；release 后任务被他人重领，旧元组再 release 得 409 且新租约不受影响；跨 principal 伪造重放 404（§13.3）。

## 9. 取消与 renew 交互、宽限时钟（修正 G）

- ChatGPT 取消 `running` 任务：写 `cancel_requested=true`、`cancel_requested_at=now`、事件+审计，返回 202，状态保持 `running`、租约保留供 cancel-ack 确认（§4）。
- **宽限终点** = 取消时刻的 `lease_expires_at`（即宽限时长 = 租约剩余时长，天然 ≤120s，有界）。宽限内执行端应停止并 cancel-ack；宽限到期仍未确认，§6 裁定（扫描器 ≤30s 内或下一次惰性触发）强制转 `cancelled`、作废租约、fencing+1。
- **renew 在 `cancel_requested=true` 后一律拒绝**：返回 `409 cancel_requested`，租约到期不变——执行端不能靠续租无限拖延取消。progress 在宽限内允许（上报停止进度），result 在宽限内若先于 cancel-ack 提交且元组有效，按竞态规则先提交者胜（下条）；宽限到期后一切旧元组写入 409。
- **取消与 result 竞态**：cancel（202 标记或 claimed 立即取消）、cancel-ack、result 均以行锁+状态条件提交，先提交事务胜、后到 409；终态唯一。`running` 已 202 后 result 先提交成功则任务以 result 终态落库，`cancel_requested` 标记保留在记录中供审计，不再转 `cancelled`。
- 必测：cancel_requested 后 renew 409 且到期不变；宽限到期扫描器强制 `cancelled` 且旧写入全拒；cancel-ack 与 result 并发恰一成功（§13.6、§13.12）。

## 10. 跨进程限流与长轮询并发（修正 E、D5）

进程内内存计数器在多 worker 下无效，废弃。全部走 PostgreSQL 原子机制（Redis 不作权威、不参与正确性）：

- **claim 限流 60/min/principal**：表 `rate_limit_buckets(principal_id, bucket_start, count)`，主键 `(principal_id, bucket_start)`，`bucket_start` 为分钟对齐的服务端时间。每次 claim 以单条原子 upsert 递增并返回新计数：`INSERT ... ON CONFLICT (principal_id, bucket_start) DO UPDATE SET count = count + 1 RETURNING count`；计数 >60 返回 `429` 带 `Retry-After`（至下一分钟桶的秒数），且本次 claim 不执行领取。限流判定在领取事务之前、独立短事务完成，避免长事务持锁。旧桶行以 `bucket_start` 索引供清理（清理任务不在本期）。
- **长轮询并发 ≤4/principal**：表 `poll_sessions(id, principal_id, expires_at)`；进入长轮询前在短事务内锁 principal 行（或以 advisory lock 以 principal 为键）统计未过期会话，≥4 返回 `429`；否则插入会话行（`expires_at = now + wait_seconds + 5s` 兜底），轮询结束删除该行，进程崩溃残留行靠过期自动失效。progress 同任务 ≥5s 间隔以任务行 `last_progress_at` 条件 UPDATE 判定（跨进程天然一致），过频 429 带 `Retry-After`。
- **长轮询实现（D5）**：DB 轮询 500ms 间隔，不要求 LISTEN/NOTIFY 或 Redis 通知；每轮独立短事务/session 尝试领取，睡眠期间不持行锁/不开事务；客户端断开即停；`wait_seconds` 上限 25，超时返回 `200 {tasks:[]}`；有界轮询不忙等，连接池占用以并发上限钳制。
- 必测：两个独立进程对同一 principal 并发 claim，总量超 60/min 时超额得 429 且无超发领取；长轮询并发超 4 得 429（§13.13）。

## 11. Claim 幂等与并发重复请求（修正 B）

唯一约束 `(principal_id, claim_request_id)` 只是兜底，竞态路径明示如下：

1. claim 事务内先查幂等记录：命中且 `request_digest` 一致 → 直接返回存量 `response_json`（同一批结果、lease/fencing 不变、`claim_count` 不增）；命中但 digest 不一致 → `409`。
2. 未命中则正常执行领取，并在同一事务内插入幂等记录（digest + 完整响应）后 commit。
3. **并发同 ID**：两事务同时未命中并各自尝试领取+插入时，唯一约束使一方插入失败；失败方**整事务回滚**（其尝试领取的租约随回滚撤销，无任务被双领、无第二租约产生），随后以新短事务重读胜方记录：digest 一致返回胜方存量响应（与胜方逐字一致），不一致 `409`。实现以捕获唯一约束冲突（PG `23505`）后重读为准，不用无约束「先查后插」冒充幂等。
4. 不同 principal 同 `claim_request_id` 互不干扰（约束含 principal）。
5. `request_digest` 为规范化请求参数（supported_task_types 排序后、capabilities、max_tasks、wait_seconds 是否入 digest 在实施报告中明示并保持一致）的哈希；`wait_seconds` 建议不入 digest（仅影响等待不影响结果集语义），此点请复审确认或纠正。
6. 必测（PG 独立连接/进程）：同 ID 同参数并发两请求恰一建租约、另一返回同一响应；同 ID 不同参数并发一成一 409；顺序重放同上（§13.2、§13.13）。

## 12. 迁移 007 与数据模型（D2）

仅非生产库，实施获批后执行；实施前以 `\d tasks` 实测核对 006 基线字段与类型，差异写入交付报告。

- **`tasks.task_type`**（D2）：新增**可空**列；确定性回填：仅当 `payload["task_type"]` 为合法非空字符串时回填该值；缺失/畸形/歧义历史值留 **NULL**，不编造类型、NULL 行不可领取（§3 候选查询排除）；**不加空字符串等 blanket default、不强制 NOT NULL**（待数据审计证明全行可满足后另议）；加索引 `(status, task_type, created_at)` 支撑 claim 查询。JSON payload 仍为原始任务输入，`task_type` 列为索引化调度判别列；任务创建路径同步双写该列（`app/p0b_api.py` 创建时由同一入参写入列与 payload）。JSON 提取不作生产 claim 选择器。
- **`tasks.cancel_requested_at`**：可空时间戳，取消 202 时写入（§9 宽限审计）；索引 `(status, lease_expires_at)` 支撑回收/扫描；索引 `(status, deadline_at)` 支撑 deadline 裁定。
- **`claim_requests`**：`id`、`principal_id`（FK principals）、`claim_request_id`、`request_digest`、`response_json`、`created_at`；唯一约束 `(principal_id, claim_request_id)`；索引 `created_at`（保留期建议 24h，清理任务不在本期）。
- **`lease_receipts`**：`id`、`task_id`（FK tasks）、`lease_id`、`action`（ack/release/cancel_ack）、`principal_id`、`fencing_token`、`outcome_status`、`response_json`、`created_at`；唯一约束 `(task_id, lease_id, action)`；索引 `created_at`。
- **`rate_limit_buckets`**：`principal_id`、`bucket_start`、`count`；主键 `(principal_id, bucket_start)`。
- **`poll_sessions`**：`id`、`principal_id`、`expires_at`；索引 `(principal_id, expires_at)`。
- Task 租约字段已存在于 006（`lease_owner/lease_expires_at/fencing_token` 既有，006 加 `execution_id/lease_id/claim_count/deadline_at/cancel_requested`），不重复加列。
- 前向：`alembic upgrade head` 于一次性非生产 PostgreSQL 16 库；回滚：`alembic downgrade -1` 删除新表/新列/新索引（数据仅测试数据，无生产回滚议题）；验收含 up→down→up 三段实测，含回填正确性断言（合法值回填、畸形值 NULL、NULL 不可领）。
- 已知遗留：全链 sqlite migration 在既有 005 失败（非 006/007 引入，P0-B 已记录）；007 的 sqlite 可逆性以「006 基线库」为起点验证并如实标注，不掩盖 005 问题。

## 13. 测试计划

SQLite 层（`pytest -q`，新增 `tests/test_p0c_claim.py`）：

1. claim 基本流：类型匹配/不匹配、`task_type` NULL 不可领、空领取 200 `[]`、`max_tasks` 上限与越界 422、`supported_task_types` 空/超 32 项 422、缺 `claim_request_id` 422、scope 不足 403、ChatGPT/ADMIN 身份 claim 403。
2. 幂等顺序路径：同 `claim_request_id` 同参数重放返回同一批（lease_id/fencing 不变、`claim_count` 不增）；同 ID 不同参数 409；不同 principal 同 ID 互不干扰。
3. ack/renew/release/cancel-ack 与重放：正常转换、重复 ack/release/cancel-ack 凭据重放 200、跨 lease/跨 principal 重放不得 200（409/404）、renew 只延不缩且不超 deadline、终态 renew/release 409、未 ack progress 409、`cancel_requested=false` 时 cancel-ack 409、`failed/error.code=cancelled` 被 422 拒绝。
4. 执行元组矩阵：逐项破坏（错 owner→404、错 lease_id、错 execution_id（携带时）、旧 fencing→409、过期未接管→410、非法状态→409、错 scope→403）× ack/renew/progress/result/release/cancel-ack；不带 `execution_id` 的冻结形态请求正常通过（§5）。
5. 回收与上限：构造过期租约后 claim 触发回收再领取（fencing 递增、claim_count 累计）；第五次 release→`failed/max_claims_exceeded` 且不可再领；第五次过期裁定→`failed`；前四次正常回 queued；deadline 到达转 `timed_out`（惰性与扫描函数两路）。
6. 取消联动：queued 取消 200、claimed 取消作废租约 200 且旧写入 409、running 取消 202 状态不变+`cancel_requested`、cancel-ack 确认转 `cancelled`、cancel_requested 后 renew 409 且到期不变、宽限到期裁定强制 `cancelled`、终态重复取消 409、非 owner 404。
7. 长轮询：`wait_seconds=0` 立即返回；等待期间新任务入队被领到；超时返回空；等待不阻塞其他 claim；并发超 4 得 429。
8. 审计：claim（含空领取）/ack/release/cancel_ack/reclaim/timed_out/max_claims_exceeded 事件与 outbox 落盘；审计写失败 503 且租约不建立（复用 PG-17 手法，SQLite 层以故障注入模拟）。

PostgreSQL 层（真实 PG16 临时库，`pg_guard.py` 隔离，新增场景编号续 PG-19 起）：

9. 并发领取与 capability 防饿死：N 个进程/连接并发 claim 同一批 queued 任务，断言无双领、`SKIP LOCKED` 不阻塞、每任务 fencing 恰递增一次；队首不兼容、队后兼容时领到兼容任务且不兼容任务保持 queued 可被随后领走（修正 A）。
10. 并发回收+领取竞态：过期租约回收与新 claim 并发，断言单租约不变量。
11. 过期执行者防覆盖：A 领取→过期→B 重领→A 迟到 result/renew/progress/cancel-ack 全 409 且 B 结果不受影响。
12. 取消竞态：cancel-ack 与 result 并发提交，断言恰一成功、另一 409、终态唯一；扫描器强制取消与迟到 cancel-ack 竞态同断言。
13. 幂等与限流并发：同 `claim_request_id` 独立进程并发恰一建租约、另一返回同一响应；同 ID 不同参数并发一成一 409（修正 B）；两进程并发 claim 超 60/min 超额 429 无超发（修正 E）；长轮询并发上限跨进程生效。
14. 迁移 007 up→down→up 实测（含 `task_type` 回填/NULL 断言）；扫描器真实进程以 ≤30s 间隔裁定到期任务（deadline→`timed_out`、取消宽限→`cancelled`）的原始输出证据（D3）。

CI：仍 BLOCKED（token 无 workflow scope）；本期不新增 workflow、不以本地通过冒充 CI；解锁路径不变，解锁后补真实 run 证据。PG 覆盖在 P0-C 验收后仍如实标注范围（新增场景通过 ≠ 全覆盖 PASS）。

## 14. 安全、授权影响与验收标准

安全与授权：

- 新增攻击面为 Muse 身份端点（含 cancel-ack）：全部经 P0-B principal 认证（无效/撤销 401、过期 410 `credential_expired`、scope 不足 403）；ADMIN 经 Gateway 403 规则不变，ADMIN 不可 claim。
- 越权统一 404：非 lease_owner 与任务不存在同响应，防存在性探测；claim 响应只含被领任务字段，不泄露 owner principal_id 等合同外字段；ChatGPT 侧视图仍不含 lease_id/fencing/execution_id。
- 限流跨进程强制（§10）；长轮询连接数按 principal 限并发 ≤4。
- progress/result 内容沿合同脱敏与凭据正则拒绝（422+安全审计、不落原文）；result `output` ≤256KB、summary ≤1000。
- 审计：成功与拒绝均审计（拒绝含匿名指纹，沿 P0-B）；claim 空领取也审计防探测不可见；重放审计记 `replay=true`。
- at-least-once 明示：租约过期重领意味着任务可能执行两次；Hub 只保证记录不重复，不撤销外部副作用（合同 §8.2），交付报告原样声明。
- 无新秘密、无新付费 API、无生产凭据变更；测试用独立测试凭据。

排除项：P0-C 实施本身（本 Revision 2 复审批准前不编码/不迁移/不部署）；MCP Gateway（P0-E）、非生产 E2E 十步（P0-F）、安全/Redis 中断专项（P0-D；本期仅含 §13 所列并发与竞态）；Artifact 字节存储/MinIO 选型变更（上传端点归 P0-C2，下载侧 P0-B 已有只读路径不动）；Provider/Agent 接入（Cue/豆包/Today/Hark）、R11、M2-1B、生产部署与生产迁移、CI workflow 新增、付费 API/套餐升级；claim_requests/lease_receipts/rate_limit_buckets 过期清理定时任务（仅留索引与保留期声明）。

验收标准（实施获批后，C1/C2 各自固定 SHA 交付）：

1. §13 全部用例通过并附原始输出证据（SQLite 全套 + PG 新增场景 + 扫描器进程证据），失败/未跑如实标 BLOCKED/PARTIAL，不以总 PASS 掩盖。
2. API 矩阵与合同 §5.15 逐行对账（方法/路径/身份/scope/成功码/幂等键，含 cancel-ack），偏差逐条列明。
3. 执行元组矩阵（§13.4）全格有断言；410/409/404 语义各有正反例；§5 的 `execution_id` 服务端绑定方式在交付报告中原样声明。
4. 并发不变量（单租约、fencing 单调、终态唯一、幂等恰一、限流不超发、capability 不饿死）在 PG 真实并发下断言通过。
5. 迁移 007 up→down→up 实测记录（含回填断言）；生产未触碰声明与基线 SHA 对照。
6. 交付仓固定 SHA + 脱敏快照 + manifest，暂停等独立复审；CI 仍 BLOCKED、PG 覆盖范围如实标注。
7. D1–D5 裁定与 A–G 修正逐项对照表随交付报告提交；实施不偏离裁定，偏离须停工回报。P0-C 完成以 C1、C2 两者独立复审 PASS 为准。

## 15. 对照表：审查裁定落实位置

| 项 | 裁定 | 本 Revision 2 落实 |
|---|---|---|
| D1 | 拆 P0-C1/C2，两者皆过才算 P0-C 完成 | §1、§2、§14.7 |
| D2 | `task_type` 可空列+确定性回填+索引，畸形留 NULL 不可领，无 blanket default/NOT NULL | §3、§12、§13.1/13.14 |
| D3 | 惰性+≤30s 扫描器，共享幂等裁定函数，扫描器证据入验收 | §6、§13.5/13.14、§14.1 |
| D4 | 新增 cancel-ack 端点，release 保冻结语义，result 不借道取消 | §4、§1.1.3、§13.3/13.6 |
| D5 | DB 轮询 500ms，短事务、断开即停、并发上限 | §10、§13.7 |
| A | capability 过滤防饿死：有界有序候选窗扫描 | §3、§13.9 |
| B | claim 幂等并发败方回滚重读胜方响应 | §11、§13.13 |
| C | execution_id 校验方式与冻结 Schema 对齐明示 | §5、§13.4 |
| D | max_claims 第五次 release/过期终局精确定义 | §7、§13.5 |
| E | 限流跨进程原子强制 | §10、§13.13 |
| F | release 等重放凭据持久化，跨 lease/principal 不得假 200 | §8、§13.3 |
| G | cancel_requested 后 renew 拒绝、宽限时钟有界 | §9、§13.6 |

待复审确认的唯一新细节：§11.5 `wait_seconds` 不入 `request_digest`（建议项，如复审要求入 digest 按裁定改）。其余无新增决策点；本 Revision 2 通过后请明确批准 P0-C1 实施范围（或指出仍须修订项），P0-C2 细节按 §1 约定另行送审。
