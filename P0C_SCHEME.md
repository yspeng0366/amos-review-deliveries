# AMOS P0-C 方案 Revision 5（仅设计，待复审授权后实施）

- 日期：2026-12-11
- 修订依据：`REVIEWS/P0C_SCHEME_REVISION4_REVIEW_20261211.md`（审查对象 Revision 4 `fc0d978`）——Verdict NEEDS REVISION，R3-1 已关闭，仅新增阻塞 R4-1：可配置全局上限 G 在多实例滚动升级/配置变更期间无一致性约束，混合 G 可突破当前生效硬上限。本版只修 R4-1（§4 迁移表、§5.8、§6 测试、§11 对照），其余 Revision 4 内容不变。
- 授权依据：`REVIEWS/P0B_REVISION6_REVIEW_20261211.md`（`4abde77`）§5——P0-C 仅授权方案设计。本版仍不含实现代码；P0-C1/C2 实施、迁移 007、任何非生产库升级均须本版复审通过后另行明确批准。
- 合同依据：V3.1 冻结合同（`AMOS_CHATGPT_MUSE_INTEGRATION_TECHNICAL_PLAN_V3.md` §5.6–§5.15、§6、§7、§8；`P0_AUTHORIZATION_DESIGN.md` §3 七元组；`P0_IMPLEMENTATION_PLAN.md` P0-C 行）。
- 实现基线：私有实现仓 `yspeng0366/amos-hub-impl` HEAD `b73d299`；P0-B 已验收（交付 `d69bb51`）。PostgreSQL 覆盖仍 PARTIAL、CI 仍 BLOCKED，本方案不改变这两项标注。
- 边界确认：生产 VPS/DB/Redis/容器/凭据、原始证据、`source_snapshot/` 全部不动；不启 R11/M2-1B/P0-D/E/F、不接 Cue/豆包/Today/Hark Provider、不新增付费 API、不改 MinIO 后端选型。

## 1. 目标与范围切分（D1 裁定）

在 P0-B 身份/owner/对象级授权之上补齐 Muse 执行端协议与租约机制，分两批交付、各自固定 SHA 独立复审，**两批都通过才算 P0-C 完成**：

- **P0-C1（核心协议）**：claim、ack、renew、progress、result、release、cancel-ack（D4 新增）、租约回收/fencing、claim 幂等、取消 202 联动、惰性裁定+周期扫描器（D3）、跨进程限流（E）。
- **P0-C2（Artifact 上传）**：`POST /muse/v1/tasks/{id}/artifacts` 七元组授权、内容校验（50MB/零字节 422/魔数 415）、字节与元数据一致性、上传幂等（`task_id+idempotency_key`）。P0-B 已有 ChatGPT Artifact 只读/下载路径不变。

C1 端点与语义：

1. **claim**：`POST /muse/v1/tasks/claim`（scope `tasks:claim`），请求 `supported_task_types`*（1–32 项）、`claim_request_id`*（客户端 UUID）、`capabilities`、`max_tasks`（1–10，缺省 1）、`wait_seconds`（0–25，缺省 0）；空领取 `200 {tasks:[]}`；审计 `task.claim`（含空领取 `outcome=empty`）。
2. **租约建立**：claim 即转 `claimed`：`lease_owner=principal_id`、新 `lease_id`、新 `execution_id`（同事务原子生成）、`fencing_token` 严格递增、`lease_expires_at=min(now+120s, deadline_at)`、`claim_count+1`。响应含 `task_id/objective/payload/required_agents/deadline_at/lease_id/fencing_token/lease_expires_at/execution_id`。
3. **ack / renew / release**：`ack`（`tasks:claim`，`claimed→running`，同 lease 重复 ack 幂等 200）；`renew`（`tasks:execute`，到期 = `min(now+120s, deadline_at)` 只延不缩，执行端建议 40s 周期；`cancel_requested` 后规则见 §5.4）；`release`（`tasks:execute`，回 `queued`、清租约、fencing 基数不回退；第五次 release 的终局见 §5.3；重放凭据见 §5.5）。**release 保持冻结 §5.12 语义，绝不兼作取消确认（D4）。**
4. **cancel-ack**（D4 新增）：`POST /muse/v1/tasks/{id}/cancel-ack`，Muse 确认已停止，Hub 同事务转 `cancelled`（细节 §5.4）。Result Envelope `status` 仍仅 `succeeded/partial/failed`，不以 `failed/error.code=cancelled` 冒充取消。
5. **回收与裁定**：惰性裁定（claim 前段、任务读取路径）与周期扫描器（间隔 ≤30s）共用同一事务性幂等裁定函数（D3，§5.2）；`deadline_at` 到达 → `timed_out`；租约过期 → 回 `queued` 或达上限转 `failed`（§5.3）。
6. **七元组校验**：见 §5.6 逐端点绑定表（C 修正：明确哪些由客户端回传、哪些由服务端以当前行绑定，不虚称全为客户端提供）。
7. **错误语义**：非 lease_owner / 不存在统一 `404`；租约过期未接管 `410 lease_expired`；fencing 已被取代 `409 stale_fencing_token`；`execution_id` 不符 `409 execution_mismatch`（仅 result）；终态写入/renew/release `409 state_conflict`；`claimed` 未 ack 时 progress `409`；参数越界 `422`；过频 `429` 带 `Retry-After`。
8. **幂等**：claim 幂等含并发败者路径（B 修正，§5.7）；release/cancel-ack 重放凭持久化凭据（F 修正，§5.5）。

### API 矩阵（C1 新增行以 ★ 标示，其余沿冻结 §5.15）

| 方法路径 | 身份 | Scope | 成功 | 幂等键 |
|---|---|---|---|---|
| POST `/muse/v1/tasks/claim` | Muse | tasks:claim | 200 | claim_request_id |
| POST `/muse/v1/tasks/{id}/ack` | Muse | tasks:claim | 200 | lease 幂等 |
| POST `/muse/v1/tasks/{id}/renew` | Muse | tasks:execute | 200 | 只延不缩 |
| POST `/muse/v1/tasks/{id}/progress` | Muse | tasks:execute | 202 | 事件追加（限流） |
| POST `/muse/v1/tasks/{id}/result` | Muse | tasks:execute | 200 | execution_id |
| POST `/muse/v1/tasks/{id}/release` | Muse | tasks:execute | 200 | lease 凭据重放（§5.5） |
| ★ POST `/muse/v1/tasks/{id}/cancel-ack` | Muse | tasks:execute | 200 | lease 凭据重放（§5.5） |
| POST `/chatgpt/v1/tasks/{id}/cancel` | ChatGPT | tasks:cancel-own | 200/202 | 状态幂等 |
| POST `/muse/v1/tasks/{id}/artifacts`（C2） | Muse | artifacts:write | 201/200 重放 | task+idempotency_key |

cancel-ack 为 D4 裁定新增的合同增补端点（冻结 §5.15 无此行），本版将其请求元组/scope/响应/重放/错误/审计完整定义于 §5.4，请复审确认其作为合同增补成立；其余端点不偏离冻结线格式。

## 2. 文件范围（实施时，全部在私有实现仓；C1/C2 分批）

| 文件 | 变更 | 批次 |
|---|---|---|
| `app/p0c_api.py`（新增） | claim/ack/renew/progress/result/release/cancel-ack 路由与 Schema；取消 202 联动改 `app/p0b_api.py` 既有 cancel 路由；任务创建同事务写 `tasks.task_type` 列（D2） | C1 |
| `app/lease.py`（新增） | claim 事务（候选窗扫描 §5.1、幂等 §5.7）、统一裁定函数 `adjudicate()`（§5.2）、七元组校验（§5.6）、条件 UPDATE 写入守卫、release/cancel-ack 凭据读写（§5.5） | C1 |
| `app/scanner.py`（新增） | 周期扫描器入口：间隔配置（默认 15s，上限钳制 30s）、单例 advisory lock、分批调用 `adjudicate()`、过期限流桶清理；仅非生产运行证据，生产常驻部署不在本期授权内 | C1 |
| `app/rate_limit.py`（新增） | 跨进程限流（PG/SQLite 共用表原子计数，§5.8）；长轮询并发槽（槽位表双层唯一键，无 advisory lock/无 hash，§5.8） | C1 |
| `app/models.py` | 新增 `ClaimRequest`、`LeaseReceipt`、`RateLimitBucket`、`LongPollSlot`；Task 加 `task_type`、`cancel_requested_at`（迁移 007） | C1 |
| `migrations/versions/007_p0c_claim.py`（新增） | 见 §4；可逆 down | C1 |
| `app/audit_outbox.py` | 复用既有 outbox；新增审计动作 `task.claim/ack/renew/release/cancel_ack/reclaimed/timed_out`（renew 可采样、失败必记） | C1 |
| `app/p0c_artifacts.py`（新增） | Artifact 上传端点与校验/幂等 | C2 |
| `tests/test_p0c_claim.py`、`tests/test_p0c_pg.py` + `tests/pg_scenarios.py` 扩展 | SQLite 矩阵 + PG 并发场景（`tests/pg_guard.py` 临时库隔离） | C1（C2 另加上传测试） |
| 交付仓 | 交付报告 + 脱敏源码快照 + evidence（沿 P0-B 固定 SHA 模式），C1/C2 各一份 | C1/C2 |

不触碰：生产任何文件、`source_snapshot/`、既有迁移 001–006、CI workflow（仍 BLOCKED，不以本地结果冒充）。

## 3. 依赖与兼容假设

- P0-B 已验收能力：三 principal、scope 体系（`tasks:claim` 含 ack、`tasks:execute`、`artifacts:write`）、owner 绑定、拒绝审计、audit_outbox 事务性持久化、PG 测试库隔离。006 已建 `lease_owner/lease_expires_at/fencing_token/execution_id/lease_id/claim_count/deadline_at/cancel_requested`。
- `task_type` 按 D2 落独立列（§4），不用 JSON 提取作生产 claim 选择器；`payload["task_type"]` 保留为原始输入。
- `capabilities` 与 `required_agents` 匹配语义沿 Rev1：`required_agents` 为空/null 或与 `capabilities` 交集非空即兼容；候选选择算法见 §5.1（A 修正）。
- 长轮询按 D5：DB 轮询 500ms，不要求 LISTEN/NOTIFY/Redis（§5.8）。
- 时钟：租约/宽限/deadline 一律以服务端 `now()` 为准；测试用可注入时钟或直接改时间列构造过期，不 sleep 等真实 120s（扫描器间隔测试除外，用配置注入短间隔）。
- Redis 非权威：P0-C 正确性不依赖 Redis；限流与并发槽均以 PostgreSQL 为准（E 修正）。

## 4. 迁移 007 与回滚（仅非生产库，实施获批后执行）

实施前先以实测核对 006 基线 schema（`\d tasks` 等），差异写入交付报告。迁移内容：

1. **`tasks.task_type`**（D2）：加可空列 → 确定性回填：`payload["task_type"]` 为非空字符串（strip 后非空）者原样写入；缺失/非字符串/空/歧义历史值留 NULL，不臆造类型、NULL 行不可领取 → 建索引 `(status, task_type, created_at)`。不设空串等一刀切默认值；数据审计证明全行可满足前不加 NOT NULL。C1 起任务创建路径同事务写该列（与 payload 一致）。
2. **`tasks.cancel_requested_at timestamptz NULL`**：取消宽限时钟起点（§5.4）；`cancel_requested` 标志沿用 006 列。**`tasks.last_progress_at timestamptz NULL`**：progress 跨进程限流判定列（§5.8）。
3. **索引** `(status, lease_expires_at)`、`(status, deadline_at)` 支撑裁定扫描。
4. **`claim_requests`**：`id`、`principal_id`（FK principals）、`claim_request_id`、`request_digest`、`response_json`（可空，胜者事务内回填后才提交，见 §5.7）、`created_at`；唯一约束 `(principal_id, claim_request_id)`；`created_at` 索引（保留期建议 24h，清理不在本期）。
5. **`lease_receipts`**（F 修正）：`task_id`、`lease_id`、`principal_id`、`action`（`release`/`cancel_ack`）、`fencing_token`、`execution_id`、`result_status`、`response_json`、`created_at`；唯一约束 `(task_id, lease_id, action)`。保留期与任务同寿命，本期不清理。
6. **`rate_limit_buckets`**（E 修正）：`principal_id`、`bucket_start`（分钟窗起点）、`count`；主键 `(principal_id, bucket_start)`；扫描器清理过期桶。
7. **`long_poll_slots`**（Revision 4 R3-1 + Revision 5 R4-1）：`scope`（`global`/`principal`）、`principal_id`（FK principals，global 行为 NULL）、`slot`（int）、`holder_id`（uuid，每请求唯一）、`config_epoch`（bigint，取槽时生效的配置纪元，见下条）、`acquired_at`、`expires_at`；部分唯一索引 `(slot) WHERE scope='global'` 与 `(principal_id, slot) WHERE scope='principal'`，CHECK 约束保证 global 行 principal_id 为 NULL、principal 行非 NULL 且 slot 范围合法（global 0..63、principal 0..3）；`expires_at` 索引支撑过期清理。长轮询槽位不使用 advisory lock、无 principal hash（§5.8）。
   - **`long_poll_config`**（Revision 5 R4-1，集群级 G 权威源）：单行表，`id`（int，PK，CHECK `id=1`）、`active_g`（int，CHECK 1..64）、`config_epoch`（bigint，单调递增）、`state`（`active`/`draining`）、`pending_g`（int NULL，排空目标 G）、`updated_at`、`updated_by`（操作者标识）。迁移 007 建表但不预置行：首个实例启动时以其配置 G 原子初始化（`INSERT ... ON CONFLICT (id) DO NOTHING` 后回读比对，见 §5.8）；此后 `active_g` 是全集群唯一生效 G，进程本地 `LONG_POLL_GLOBAL_MAX` 仅为期望值声明，不一致即拒绝启动。
8. 前向 `alembic upgrade head` 于一次性非生产 PG16 库；回滚 `alembic downgrade -1` 删新表（含 `long_poll_config`）/新列/新索引（仅测试数据）；验收含 **up→down→up** 三段实测证据。已知遗留：全链 sqlite migration 在既有 005 失败（非 006/007 引入）；007 的 sqlite 可逆性以 006 基线库为起点验证并如实标注。

## 5. 并发与一致性设计

### 5.1 claim 候选选择——能力过滤不饥饿（A 修正）

单事务内：先 `adjudicate()` 前段（§5.2）→ 候选窗扫描 → 建租约 → 写幂等记录/事件/outbox → commit；任一步失败全回滚，审计失败 503 且操作不执行。

候选窗算法（同一事务、同一行锁语义）：

- 按 `(created_at, id)` 升序分批取候选：`SELECT ... WHERE status='queued' AND task_type = ANY(:types) AND task_type IS NOT NULL AND claim_count < 5 AND (deadline_at IS NULL OR deadline_at > now()) ORDER BY created_at, id FOR UPDATE SKIP LOCKED LIMIT :batch`，`batch = min(200, max(50, max_tasks*10))`。
- 应用层按 capabilities 过滤本批；兼容者收集至 `max_tasks` 即停；不足且本批取满时，排除已扫描 id 后取下一批，**累计扫描上限 1000 行**（或 20 批，先到者）。
- 不兼容行状态不改动、事务提交即释放其行锁，不被丢弃、不阻塞后续 claim（其他 claim 以 SKIP LOCKED 跳过本事务锁定的行，可能先领到更靠后的兼容任务——这是可接受的并发交错，不变量是单领取而非全局 FIFO）。
- 扫描上限耗尽仍不足：返回已收集者（可为空）并审计 `outcome=candidate_window_exhausted`（含扫描行数），不领取不兼容任务、不无限扫描。
- SQLite 降级：`BEGIN IMMEDIATE` 写锁 + 条件 UPDATE（`WHERE status='queued'` 影响行数校验）；候选窗算法相同。SQLite 只验语义，并发结论以 PG 为准。

### 5.2 统一裁定：惰性 + 扫描器（D3 裁定）

单一函数 `adjudicate(session, now, batch_limit)`，惰性路径与扫描器共用，保证同一不变量只有一份实现：

- 触发点：claim 事务前段；任务读取路径（ChatGPT detail/result/events 读取前，若目标任务疑似逾期则先裁定再呈现，绝不把逾期任务呈现为可执行）；扫描器每 ≤30s 一轮（默认 15s）。
- 圈定：行锁分批（`FOR UPDATE SKIP LOCKED`，批上限 200）取 `status IN ('queued','claimed','running') AND (deadline_at <= now OR lease_expires_at <= now)` 中需裁定者，逐行按 §5.3 优先级转换；状态变更+事件+audit outbox 同事务，作废租约并 `fencing_token+1`（回 queued 的回收除外：fencing 基数保留、下次 claim 递增；转终态者递增以拒迟到写入）。
- 幂等：条件 UPDATE（状态+时间条件）影响行数为准，多触发点并发裁定同一行恰一成功、其余跳过；重复调用无副作用。
- 扫描器进程：`app/scanner.py` 独立入口，PG advisory lock 保证单例（多实例启动时其余待命/退出并记日志），每轮短事务、批间让出；崩溃重启后靠同一裁定函数续跑，无内存状态。**C1 验收含扫描器真实进程运行证据**（非生产 PG：启动→逾期任务在 ≤30s 内转 `timed_out`→杀进程重启→不重复裁定）。生产常驻部署不在本期授权内；若未来不部署扫描器，须正式提出合同变更，不得宣称符合 ≤30s deadline 行为。

### 5.3 max_claims 边界与裁定优先级（D 修正）

`claim_count` 在 claim 建租约时 +1，上限 `max_claims=5`。裁定/释放时按以下优先级（先到先判，单事务内定版）：

1. `deadline_at <= now`（非终态）→ `timed_out`；
2. `cancel_requested=true` 且租约已到期（宽限届满，§5.4）→ `cancelled`；
3. 租约到期且 `claim_count >= 5` → `failed`（`error.code=max_claims_exceeded`）；
4. 租约到期且 `claim_count < 5` → 回 `queued`（清租约，`claim_count` 不清零）。

第五次领取的终局（无第六次）：

- **显式 release**：release 事务内若 `claim_count >= 5`，不回 `queued`，直接转 `failed/max_claims_exceeded`（清租约、fencing+1、事件+审计）；release 响应 `200` 且 `status:"failed"` 明示，不伪装 queued。
- **租约过期**：裁定按优先级 3 转 `failed`，不回 `queued`。
- **防御**：claim 候选查询恒带 `claim_count < 5`；若发现 `queued AND claim_count>=5` 的历史/异常行，claim 前段裁定将其转 `failed` 后再选候选。第六次 claim 在查询层即不可能。
- 第四次 release/过期正常回 `queued`，第五次仍可领取（边界正例）。

### 5.4 取消 202、cancel-ack 与 renew 交互（D4 + G 修正）

- `queued` 取消 → `cancelled` 200；`claimed` 取消 → 作废租约、fencing+1、`cancelled` 200；`running` 取消 → 写 `cancel_requested=true`、`cancel_requested_at=now`、事件+审计，返回 202，状态保持 `running`。
- **宽限时钟**：取消请求时冻结租约到期：`lease_expires_at = min(原 lease_expires_at, cancel_requested_at + 120s)`，即宽限上限为一个租约时长、且不延长原租约。**`cancel_requested=true` 后 renew 一律 `409 cancel_requested`**（不许以续租无限拖延取消）；progress、release 同样 `409 cancel_requested`（应停止工作并 cancel-ack；release 不得把已请求取消的任务送回 `queued` 复活，亦不兼作取消确认）。result 保留竞态通道：cancel-ack/强制取消提交前 result 先提交者胜（转其终态），后到 cancel-ack 得 409（见下）。
- **cancel-ack**：`POST /muse/v1/tasks/{id}/cancel-ack`，scope `tasks:execute`，请求 `{lease_id, fencing_token}`（线格式与 ack/renew/release 一致；`execution_id` 服务端绑定见 §5.6）。前置：任务 `running`、`cancel_requested=true`、当前 lease_owner=请求者、lease 未过期、fencing 匹配。单事务：转 `cancelled`、清租约、fencing+1、写 `cancelled` 事件+audit（`task.cancel_ack`）+ lease_receipt（§5.5）。响应 `200 {task_id, status:"cancelled", idempotent_replay:false}`。
- **cancel-ack 错误/重放**：同 lease 重放（凭据命中）→ `200` 任务现状 + `idempotent_replay:true` + receipt 标识（§5.5，与 release 同语义）；任务已终态（result 先胜/已被强制取消且非本 lease 凭据）或租约已被取代 → `409 state_conflict`/`stale_fencing_token`，不覆盖终态；未请求取消（`cancel_requested=false`）→ `409 cancel_not_requested`；非 lease_owner/不存在 → `404`；租约过期未裁定 → `410 lease_expired`（随后裁定按 §5.3 优先级 2 强制 `cancelled`）。
- **强制取消**：宽限届满（租约到期）后裁定（惰性或扫描器）按同一状态转换函数转 `cancelled`；其后旧执行者一切写入 409。取消完成路径有界：`cancel_requested_at + ≤120s + 扫描间隔 ≤30s`。
- 取消与 result 竞态以先提交事务为准、后到 409；终态重复取消 409；非 owner 404。

### 5.5 release / cancel-ack 重放凭据（F 修正）

租约字段清空后靠持久化凭据证明重放，而非靠现状猜测：

- release/cancel-ack 成功事务内、清租约前，写 `lease_receipts` 一行（task_id、lease_id、principal_id、action、fencing_token、execution_id、result_status、response_json），与状态变更+事件+审计同事务提交。
- 重放判定顺序：认证+scope → 按 `(task_id, lease_id, action)` 查凭据：命中且 `principal_id` = 请求者且 `fencing_token` 与凭据一致 → 凭据仅验证重放身份；响应按冻结合同 §5.12/§8.1「返回现状」：同事务只读当前任务行，返回 `200 {task_id, status:<当前状态>, idempotent_replay:true, lease_receipt_id:<凭据标识>, original_result_status:<凭据 result_status>}`，**不改动任务现状、不影响现行 lease**（任务已被重领则 status 为现行 claimed/running、已终态则为终态，调用方以 status 判现状、以 original_result_status 知原操作结果）；任务行已删除/对请求者不可见（receipt 存在但任务行缺失属数据完整性异常）→ `404` 并写安全审计，不返回历史状态冒充现状；凭据存在但 principal 不符 → `404`（不可见）；fencing 不符 → `409 stale_fencing_token`。
- 无凭据时按现行租约校验：当前 lease_owner 且 lease/fencing 匹配 → 执行首次 release/cancel-ack；当前 owner 但 lease/fencing 不符 → `409`；非当前 owner（包括曾持有但租约过期被回收、无凭据的旧执行者）→ `404`，不得凭旧 lease_id 换得假 200。
- 跨 lease 隔离：A 的 lease 凭据不能重放 B 的 release；同一 lease 的 release 凭据不能冒充 cancel-ack（action 入唯一键）。

### 5.6 execution_id 绑定与七元组（C 修正）

冻结线格式中 ack/renew/progress/release 请求为 `{lease_id, fencing_token}`（§5.7–§5.9、§5.12），Artifact 上传为 multipart `lease_id+fencing_token`（§5.10），均不带 `execution_id`；仅 result Envelope 带 `execution_id+lease_id+fencing_token`（§6）。本方案不改线格式、不另提 Schema 修订，按下表校验，并明确区分来源：

| 元组项 | ack/renew/progress/release/cancel-ack | result | Artifact 上传（C2） |
|---|---|---|---|
| principal_id == lease_owner | 客户端凭据认证 + 服务端比对行 | 同左 | 同左 |
| lease_id | 客户端回传，比对行 | Envelope 回传，比对行 | 表单回传，比对行 |
| execution_id | **服务端绑定**：行锁内以当前行 `execution_id` 为准，写入事件/审计 | 客户端回传，比对行，不符 `409 execution_mismatch` | **服务端绑定**（同左） |
| fencing_token | 客户端回传，比对行 | 同左 | 同左 |
| lease_expires_at 未过期 | 服务端时钟比对行 | 同左 | 同左 |
| 任务状态合法 | 服务端比对行 | 同左 | 同左 |
| scope | 认证层 | 认证层 | 认证层 |

服务端绑定的等价性依据：`lease_id` 与 `execution_id` 在 claim 事务内原子同生、全局唯一，`lease_id+fencing_token+lease_owner` 全对即唯一确定当前 execution，不存在「lease 对而 execution 错」的行状态；故七元组在服务端完整校验，但**不声称 execution_id 由客户端提供**。ack/renew/progress/release/cancel-ack 请求体出现合同外字段（含自拟 `execution_id`）按 Schema `extra=forbid` 返回 `422`，不静默忽略。写入类操作以带条件 UPDATE 落地（`WHERE id AND lease_owner AND lease_id AND fencing_token AND status NOT IN 终态`），影响行数 0 即拒绝；过期执行者迟到写入 `409`，结果不落库（仅审计摘要）。

### 5.7 claim 幂等并发败者路径（B 修正）

唯一约束 `(principal_id, claim_request_id)` + 插入优先协议（单事务）：

1. 事务开始先 `INSERT INTO claim_requests(principal_id, claim_request_id, request_digest, response_json) VALUES (..., NULL) ON CONFLICT (principal_id, claim_request_id) DO NOTHING RETURNING id`。
2. **胜者**（插入成功）：同事务完成裁定前段、候选选择、建租约、事件/outbox，并 `UPDATE claim_requests SET response_json=<完整响应>` 后 commit——响应与租约原子可见，不存在「有记录无响应」的已提交中间态。
3. **败者**（冲突无返回行）：PG 唯一索引使并发未提交插入的冲突判定等待胜者 commit/rollback；胜者 rollback 时败者插入转为成功、成为新胜者继续执行；胜者 commit 后败者回读已提交记录：`request_digest` 相同 → 返回存储的完整响应（同一批 lease_id/fencing/execution_id，`claim_count` 不再增）；不同 → `409`。败者事务在此之前未做任何领取动作，无双领、无第二租约。
4. `request_digest` 为规范化参数摘要：`supported_task_types`/`capabilities` 排序去重后与 `max_tasks` 一并摘要；`wait_seconds` 为传输轮询参数、不入摘要（同 ID 以不同等待时长重试仍重放同一结果），此点明示于交付报告。
5. 长轮询期间的探测轮次只做只读可用性检查、不写幂等记录；真正领取（或等待超时返回空）在单个最终事务内走上述协议。等待中途的重复请求与胜者并发时按败者路径等待并重放；等待上限以 `lock_timeout=5s` 钳制，超时返回 `503` 可重试，不无限阻塞连接。
6. SQLite：`BEGIN IMMEDIATE` 串行化同协议；并发强度结论以 PG 双进程测试为准（§6）。

### 5.8 限流与长轮询（E 修正 + D5 裁定）

- **claim 限流跨进程**：60 req/min/principal，PostgreSQL 表原子计数（Redis 不作权威）：独立短事务 `INSERT INTO rate_limit_buckets(principal_id, bucket_start, count) VALUES (:p, date_trunc('minute', now()), 1) ON CONFLICT (principal_id, bucket_start) DO UPDATE SET count = rate_limit_buckets.count + 1 RETURNING count`；`count > 60` → `429` + `Retry-After`（至下一分钟窗秒数），计数照常落盘（洪泛尝试亦计数），且不进入领取事务。限流事务与领取事务分离，领取回滚不抹除计数。SQLite 同表 + `BEGIN IMMEDIATE`。阈值可配置注入以便测试以小阈值验证跨进程。
- **progress 限流**：同任务 ≥5s 间隔，以 `tasks.last_progress_at`（007 增加）条件 UPDATE（`WHERE last_progress_at IS NULL OR last_progress_at <= now()-5s`，影响行数定版）跨进程判定，超频 `429`。
- **长轮询**（D5）：500ms DB 轮询，每轮独立短事务/会话，睡眠期间不持行锁、不持打开事务；客户端断开即停；`wait_seconds` 上限 25s，超时空结果 `200 {tasks:[]}`。
- **并发长轮询双层上限（Revision 3 §3.1 + Revision 4 R3-1 + Revision 5 R4-1）**：每 principal ≤4 **且**跨 principal 全局硬上限 G。**G 是集群级一致配置，不是进程本地配置**：生效值以数据库 `long_poll_config.active_g`（§4.7）为唯一权威源；进程环境变量 `LONG_POLL_GLOBAL_MAX`（有限默认值 **16**，校验正整数且 ≤64）仅声明本实例期望 G。启动门禁：回读/原子初始化 `long_poll_config` 单行后，本地 G ≠ `active_g` 或 `state='draining'` → **拒绝启动**（fail-fast 报配置不一致，不降级、不以本地 G 取槽）；同 G 滚动升级不受影响。由此任一时刻全集群只存在一个生效 G，混合 G 实例在启动层即被拒绝，不可能对同一槽位表按不同 G 取槽。双层均以槽位表 `long_poll_slots`（迁移 007 §4.7）唯一键实现，**长轮询不使用 advisory lock、不对 principal_id 做任何哈希**——命名空间别名与 hash 碰撞在结构上不可能（scanner 单例 advisory lock 与长轮询无共享 key space）：
  - **获取（单短事务原子双占）**：生成每请求唯一 `holder_id`；事务内先 `SELECT active_g, config_epoch, state FROM long_poll_config WHERE id=1 FOR SHARE`（与配置变更的 `FOR UPDATE` 互斥，变更事务提交前获取事务阻塞于此短临界区，不持槽等待），断言 `state='active'` 且 `active_g` 等于本地 G（运行期被改配置的实例在此被拒，返回 `429` 并触发健康检查失败告警，不按旧 G 继续取槽），再删已过期行，逐 slot 试插 global 行（`scope='global', principal_id=NULL, slot 0..active_g-1, config_epoch=<当前纪元>`，部分唯一索引 `(slot) WHERE scope='global'`）与 principal 行（`scope='principal', principal_id=<真实ID>, slot 0..3, config_epoch=<当前纪元>`，部分唯一索引 `(principal_id, slot) WHERE scope='principal'`），`ON CONFLICT DO NOTHING` 首个成功定版，`expires_at = now() + wait_seconds + 10s`（≤35s）；任一层无槽→**整事务回滚**（无半占残留）并快速返回 `429` + `Retry-After: 1`，不排队、不等待、不重试占连接。不同 principal 以真实 ID 行集隔离，互不消耗槽位。槽位行 `config_epoch` 与当前纪元不一致者视为上一纪元残留（正常协议下排空后应为零），获取时一并清理并审计告警。
  - **G 变更/滚动升级协议（R4-1，排空后切换，禁止热切）**：改 G（调大调小同规）只能经运维操作（管理 CLI/受控脚本，非业务 API）按序执行，任一步失败停在可恢复状态、不产生混合容量：① 变更事务 `SELECT ... FOR UPDATE` 锁配置行，置 `state='draining', pending_g=<新G>` 提交——此后新获取一律 `429`（存量长轮询继续至自然结束，≤35s 过期界），旧 G 实例的普通 API 不受影响；② 等待 `long_poll_slots` 行数归零（轮询计数，超时上限 60s；超时未归零则中止变更、恢复 `state='active', pending_g=NULL` 并告警，不强杀存量）；③ 归零后单事务置 `active_g=pending_g, pending_g=NULL, state='active', config_epoch=config_epoch+1` 提交；④ 以新 G 启动/滚动重启全部实例（启动门禁保证旧 G 实例无法再加入）。顺序约束的验证方式：步骤①③的配置行锁与获取事务 `FOR SHARE` 互斥保证切换瞬间无在途取槽；步骤②归零断言保证新纪元首个槽位分配前旧纪元槽位为零，故任一时刻活跃长轮询 ≤ 当时唯一生效 G。变更中途崩溃：`state='draining'` 持久化，重启实例启动门禁拒绝、新获取持续 429，运维重跑同一变更操作幂等续排空/切换或中止恢复，不自动放行。仅写「运维保持一致」不作为保证，上述门禁+锁+归零断言为保证本体。
  - **释放/回收**：结束/断开/超时同事务删双行（`WHERE holder_id=:h`，防误删他人行）；进程崩溃未释放行靠 `expires_at` 过期回收（获取时删过期行+扫描器顺带清理），最迟 35s 自愈；等待期间若续期（`UPDATE ... SET expires_at=... WHERE holder_id=:h`）影响行数为 0（已被回收），立即停止等待返回 429，不无槽继续占连接。
- **连接占用与预算公式**：每个长轮询等待期间**恰占 1 条**池连接——槽位获取/续期/释放短事务与每轮 poll 短事务共用同一 session/连接（poll 事务在该连接上 BEGIN/COMMIT，睡眠期无打开事务），不另借连接。最坏并发连接预算：`长轮询 ≤ G`（默认 16）+ 预留 `R = 普通API 4 + scanner 1 + audit/outbox 投递 1 + 管理/健康检查 1 = 7`，配置断言（启动 fail-fast）`pool_size + max_overflow >= G + R` 且 `pool_size >= R`（预留部分不依赖 overflow）；不满足拒绝启动并报配置错误，不降级运行。由此活跃 principal 再多，长轮询连接占用恒 ≤G，普通 API/scanner/审计始终保有 R 条。SQLite 使用同一 `long_poll_slots` 表与部分唯一索引语义验证（标注仅语义验证，并发结论以 PG 为准）。

### 5.9 其他不变量

- fencing 防覆盖、at-least-once 明示（租约过期重领可能执行两次，Hub 只保证记录不重复，合同 §8.2），交付报告原样声明。
- 取消/result 竞态、回收/领取竞态均以行锁+状态条件单事务定版。

## 6. 测试计划

SQLite 层（`pytest -q`，新增 `tests/test_p0c_claim.py`）：

1. claim 基本流：类型匹配/不匹配、NULL task_type 不可领、空领取 200 `[]`、`max_tasks` 上限与越界 422、`supported_task_types` 空/超 32 项 422、缺 `claim_request_id` 422、scope 不足 403、ChatGPT/ADMIN claim 403。
2. 能力饥饿（A）：队首 ≥`max_tasks` 个不兼容任务、其后有兼容任务 → 兼容者被领、不兼容者仍 `queued` 且随后可被有能力者领取；扫描上限耗尽返回已收集+审计标记。
3. 幂等顺序重放：同 ID 同参数返回同一批（lease/fencing 不变、claim_count 不增）；同 ID 不同参数 409；不同 principal 同 ID 互不干扰；不同 `wait_seconds` 同 ID 重放成功。
4. ack/renew/release：正常转换、重复 ack 幂等、renew 只延不缩且不超 deadline、终态 renew/release 409、未 ack progress 409、合同外字段（含自拟 execution_id）422。
5. 七元组矩阵：逐项破坏（错 owner→404、错 lease_id、旧 fencing→409、过期未接管→410、非法状态→409、错 scope→403）× ack/renew/progress/result/release/cancel-ack；result 错 execution_id→409 `execution_mismatch`。
6. 回收与上限（D）：过期回收再领取（fencing 递增、claim_count 累计）；第四次 release 回 queued 且第五次可领；**第五次 release → `failed/max_claims_exceeded`**；**第五次过期 → 裁定 `failed`**；queued 异常行 `claim_count>=5` 被裁定 failed、无第六次领取；deadline 到达 → `timed_out`（惰性与扫描两路径）。
7. 取消联动（D4/G）：queued/claimed 取消 200、running 取消 202+`cancel_requested_at` 落盘、cancel-ack 转 cancelled 且旧写入全 409、cancel-ack 重放 200 replay、result 先胜后 cancel-ack 409、未请求取消 cancel-ack 409、**cancel 后 renew/progress 409**、宽限届满裁定强制 cancelled、终态重复取消 409、非 owner 404、cancel 后 release 409 不回 queued、不冒充取消。
8. release 重放（F+Revision 3 §3.2）：同 lease 重放 200 replay 返回**任务现状**；旧 lease release 成功→任务被另一 lease 重领→旧 lease 重放：receipt 身份验证通过、响应 status=现行 claimed/running（非历史 queued）、含 idempotent_replay:true 与 receipt 标识、新 lease 不受影响；终态后重放返回终态现状；跨 lease/跨 principal 凭据 404；fencing 不符 409；无凭据旧执行者 release 404；release 凭据冒充 cancel-ack 失败。
9. 长轮询：`wait_seconds=0` 立即返回；等待期间新任务入队被领到；超时返回空；等待不阻塞其他 claim；并发超 4 个长轮询 429（SQLite 语义层）。
10. 限流语义：小阈值注入下第 N+1 次 claim 429+`Retry-After`；progress 5s 间隔 429。
11. 审计：claim（含空领取/窗口耗尽）/ack/release/cancel_ack/reclaim/timed_out 事件与 outbox 落盘；审计写失败 503 且租约不建立。

PostgreSQL 层（真实 PG16 临时库，`pg_guard.py` 隔离，场景编号续 PG-19 起）：

12. 并发领取：N 进程/连接并发 claim 同批 queued，无双领、SKIP LOCKED 不阻塞、每任务 fencing 恰递增一次；含队首不兼容+队尾兼容的并发变体（A）。
13. **claim 幂等双进程并发**（B）：两独立进程以 barrier 同步同 `claim_request_id` 同参数并发 → 恰一建租约、另一返回完全相同的存储响应；同 ID 不同参数并发 → 一成功一 409；胜者事务回滚注入后败者转为胜者成功领取。
14. 并发回收+领取竞态：过期租约回收与新 claim 并发，单租约不变量。
15. 过期执行者防覆盖：A 领取→过期→B 重领→A 迟到 result/renew/progress/release 全拒且 B 不受影响。
16. 取消竞态：cancel-ack 与 result 并发恰一成功；强制取消与迟到 result 并发终态唯一。
17. **扫描器真实进程**（D3）：启动 `app/scanner.py`（短间隔注入）→ deadline 逾期任务 ≤30s 内 `timed_out`、租约逾期回收、cancel 宽限届满强制 cancelled；杀进程重启不重复裁定；双实例 advisory lock 单例。
18. **跨进程限流**（E）：两独立进程合计打满小阈值 → 超限者 429，计数不因进程分离而翻倍放行；长轮询槽位跨进程每 principal ≤4。
19. 迁移 007 up→down→up（含 `long_poll_slots`/`long_poll_config` 建/删与部分唯一索引、CHECK 约束负例（`id<>1`、`active_g` 越界插入被拒）） 实测（含 task_type 回填正/负例：有效字符串回填、缺失/非字符串/空留 NULL 且不可领）；006 基线 schema 核对记录。
20. **长轮询全局上限**（Revision 3 §3.1，真实 PG 多进程）：≥(G+8) 个不同 principal 同时长轮询（G 以小值注入，如 G=4、pool=G+R 贴边配置）→ 恰 G 个进入等待、其余快速 429 不排队；等待期间普通 API 请求与 scanner 裁定仍成功（预留 R 生效）；客户端断开后槽位与连接释放、新请求可入；`pg_stat_activity` 断言长轮询连接数 ≤G（每请求 1 连接，槽位事务与 poll 共用）；断言 `long_poll_slots` 中 global 行数恰 ≤G、每 principal 行数恰 ≤4。 **碰撞/隔离（R3-1，真实 PG）**：(a) 全局槽占满 G 时新 principal 的 principal 槽仍可分配（表内插入成功）但因全局层 429，且不残留槽位行；反之某 principal 四槽占满时其他 principal 全局+principal 双层均可入——证明两层不别名、不互占；(b) 两 principal 各并发 4 个长轮询（G≥8 注入）全部进入等待、第 5 个各自 429，互不消耗对方槽位（无哈希碰撞路径）；(c) 释放/断开后双层槽位行删除，新请求立即入；杀进程模拟崩溃未释放→行过期（短 expires 注入）后自动回收可入、未过期前不误放；(d) 同 principal 多进程并发抢四槽恰 4 胜、holder_id 误删防护（旧 holder 删除影响行数 0）。断言全局等待数恒 ≤G、每 principal 恒 ≤4。
21. **长轮询槽位隔离（Revision 4 R3-1，真实 PG 多进程）**：(a) global 槽占满 G 时新 principal 请求 429，且其 principal 槽无残留行（半占回滚）；某 principal 占满 4 槽时其第 5 个请求 429、其他 principal 仍可入且 global 行数不增（无半占）；(b) 构造大量不同 principal 并发（≥100 个 principal 轮换请求）断言任一 principal 的 429 只由自身 4 槽或 global G 决定、无跨 principal 误占（槽位表以真实 principal_id 隔离、无 hash 路径，代码审查断言无 `hash(principal` 与长轮询 advisory lock 调用）；(c) 持有进程被 kill/连接断开后槽位在过期界（注入短 expires_at 构造）内被清理回收、新请求可入；显式释放后立即可入；续期影响行数为 0 时请求停止等待返回 429；(d) 全局上限仍恰为 G、每 principal 上限仍恰为 4（与 §6.20 同跑断言）。
22. **混合 G 拒绝与排空切换（Revision 5 R4-1，真实 PG 多进程）**：(a) 集群 `active_g=16` 时以 G=4 启动第二实例→启动被拒（退出码/日志断言），反向（active_g=4、本地 16）同样被拒；同 G 第二实例正常启动并可取槽；(b) 存量长轮询占满旧 G（如 G=4 占 4 槽）时执行变更至 G=2：draining 期间新获取全 429、存量自然结束、槽位归零后切换提交、epoch 恰 +1，此后并发 4 请求恰 2 入等待 2 个 429——全程采样断言活跃数 ≤ 当时生效 G（切换前 ≤4、draining 期单调不增、切换后 ≤2），无任一时刻混合容量；调大（2→4）同法断言切换前 ≤2、切换后 ≤4；(c) draining 中途杀变更进程→`state='draining'` 持久、新实例启动被拒、新获取 429，重跑变更幂等完成切换；排空超时构造（注入长 expires 槽位行）→变更中止恢复 active 且旧 G 取槽恢复；(d) 运行期篡改某实例本地 G 后其获取被拒 429 且不产生槽位行；伪造旧 epoch 槽位行被清理并告警。

C2 测试（单独批次）：上传七元组矩阵、50MB/零字节/魔数、幂等同键同 SHA 重放/异 SHA 409、字节-元数据一致性与孤儿清理、cancel_requested 后上传 409。

CI：仍 BLOCKED（token 无 workflow scope）；不新增 workflow、不以本地通过冒充 CI。PG 覆盖如实标注范围，新增场景通过 ≠ 全覆盖 PASS。

## 7. 安全与授权影响

- 新增攻击面为 Muse 身份端点（含 cancel-ack）：全部经 P0-B principal 认证（无效/撤销 401、过期 410 `credential_expired`、scope 不足 403）；ADMIN 不可 claim/cancel-ack，Gateway 403 规则不变。
- 越权统一 404；claim 响应不泄露 owner principal_id 等合同外字段；ChatGPT 侧视图不含 lease_id/fencing/execution_id；lease_receipts 不对外暴露，重放响应仅含现状 status+replay 标志+receipt 标识。
- 限流见 §5.8（claim 60/min 跨进程、progress 5s、长轮询每 principal ≤4 且全局 ≤G（默认 16））；progress/result 脱敏与凭据正则拒绝（422+安全审计、不落原文）；result `output` ≤256KB、summary ≤1000。
- 审计成功与拒绝均记（拒绝含匿名指纹，沿 P0-B）；claim 空领取/窗口耗尽亦审计。
- 无新秘密、无新付费 API、无生产凭据变更；测试用独立测试凭据。

## 8. 排除项

- P0-C1/C2 实施本身（本版复审批准前不编码/不迁移/不部署，含扫描器生产常驻部署）。
- MCP Gateway（P0-E）、非生产 E2E 十步（P0-F）、安全/Redis 中断专项（P0-D；本期仅含 §6 并发与竞态）。
- Artifact 字节存储/MinIO 选型变更（上传端点归 C2，下载侧 P0-B 只读路径不动）。
- Provider/Agent 接入（Cue/豆包/Today/Hark）、R11、M2-1B、生产部署与生产迁移、CI workflow 新增、付费 API/套餐升级。
- claim_requests/lease_receipts 过期清理定时任务（仅留索引/保留期约定）。

## 9. D1–D5 裁定落实（无待裁定项）

- D1：C1 核心协议 + C2 Artifact 上传分批，各自固定 SHA 复审，两批通过才算 P0-C 完成（§1、§2、§10）。
- D2：`tasks.task_type` 可空列 + 确定性回填 + `(status, task_type, created_at)` 索引，不用 JSON 提取、不设一刀切默认值、暂不 NOT NULL（§4.1）。
- D3：惰性裁定 + ≤30s 周期扫描器共用同一裁定函数，扫描器进程运行证据入 C1 验收（§5.2、§6.17）。
- D4：新增 `POST /muse/v1/tasks/{id}/cancel-ack` 专司取消确认，release 语义不变，Result status 不冒充取消（§5.4）。
- D5：DB 轮询 500ms，短事务、断开即停、并发上限与连接池保护（§5.8）。

## 10. 验收标准（实施获批后，C1/C2 各自固定 SHA 交付）

1. §6 对应批次全部用例通过并附原始输出证据（SQLite 全套 + PG 新增场景，含双进程幂等、跨进程限流、扫描器真实进程），失败/未跑如实标 BLOCKED/PARTIAL，不以总 PASS 掩盖。
2. API 矩阵与冻结 §5.15 + D4 增补行逐行对账（方法/路径/身份/scope/成功码/幂等键），偏差逐条列明。
3. 七元组矩阵（§6.5）全格有断言；410/409/404 语义各有正反例；execution_id 来源区分与 §5.6 一致。
4. 并发不变量（单租约、fencing 单调、终态唯一、幂等单胜者、限流跨进程）在 PG 真实多进程下断言通过。
5. 迁移 007 up→down→up 实测记录（含 task_type 回填正/负例）；生产未触碰声明与基线 SHA 对照。
6. 交付仓固定 SHA + 脱敏快照 + manifest，暂停等独立复审；CI 仍 BLOCKED、PG 覆盖范围如实标注。
7. 实施不偏离 D1–D5 裁定与 A–G 修正；偏离须停工回报。C1 通过不自动授权 C2 实施细节之外的范围扩张，C2 仍按本方案 §1/§6 交付复审。

## 11. 复审修正对照表（07167c5 → 本版）

| 复审项 | 落实位置 |
|---|---|
| D1 拆 C1/C2 | §1、§2、§10 |
| D2 task_type 独立列 | §4.1、§6.1/6.19 |
| D3 惰性+≤30s 扫描器 | §5.2、§6.6/6.17 |
| D4 cancel-ack 端点 | §1 API 矩阵、§5.4、§6.7 |
| D5 DB 轮询 500ms | §5.8、§6.9 |
| A 能力过滤饥饿 | §5.1 候选窗扫描、§6.2/6.12 |
| B 并发幂等败者路径 | §5.7 插入优先协议、§6.13 双进程 |
| C execution_id 绑定 | §5.6 逐端点来源表、§6.4/6.5 |
| D max_claims 第五次终局 | §5.3 裁定优先级、§6.6 |
| E 跨进程限流 | §5.8 PG 原子计数、§6.18 |
| F release 重放凭据 | §5.5 lease_receipts、§6.8 |
| G cancel 后 renew | §5.4 宽限时钟+renew 409、§6.7 |
| Revision 3 §3.1 长轮询全局上限 | §5.8 双层上限 G 默认16+连接预算公式 pool>=G+R(R=7)、§6.20 PG 多进程贴边测试 |
| Revision 3 §3.2 release 重放返回现状 | §5.5 receipt 验身份+返回当前 status+replay 标志、§6.8 重领后重放测试 |
| Revision 4 R3-1 advisory-lock 命名空间/碰撞 | §4.7 `long_poll_slots` 槽位表（部分唯一索引、真实 principal_id 隔离、无 hash、无长轮询 advisory lock）、§5.8 双层获取/回滚/过期回收协议、§6.20/6.21 PG 隔离与回收测试 |
| Revision 5 R4-1 G 集群级一致性 | §4.7 `long_poll_config` 单行权威源（active_g/config_epoch/state）+槽位行 config_epoch、§5.8 启动门禁（本地 G≠active_g 或 draining 拒绝启动）+获取事务 FOR SHARE 校验+排空后切换协议（draining→归零→epoch+1，崩溃幂等恢复）、§6.22 混合 G 多进程拒绝/排空切换测试 |
