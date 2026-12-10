# AMOS P0-C 方案（仅设计，待复审授权后实施）

- 日期：2026-12-11
- 授权依据：`REVIEWS/P0B_REVISION6_REVIEW_20261211.md`（交付仓 `4abde77`）§5——P0-C 仅授权方案设计；实施/迁移/部署均未授权，须本方案复审通过后另行批准。
- 合同依据：V3.1 冻结合同（`AMOS_CHATGPT_MUSE_INTEGRATION_TECHNICAL_PLAN_V3.md` §5.6–§5.13、§6、§7、§8.1；`P0_AUTHORIZATION_DESIGN.md` §3 七元组；`P0_IMPLEMENTATION_PLAN.md` P0-C 行）。
- 实现基线：私有实现仓 `yspeng0366/amos-hub-impl` HEAD `b73d299`；P0-B 已验收（交付 `d69bb51`）。PostgreSQL 覆盖仍 PARTIAL、CI 仍 BLOCKED，本方案不改变这两项标注。
- 边界确认：本方案不含任何实现代码；生产 VPS/DB/Redis/容器/凭据、原始证据、`source_snapshot/` 全部不动；不启 R11/M2-1B、不接 Cue/豆包/Today/Hark Provider、不新增付费 API。

## 1. 目标

在 P0-B 身份/owner/对象级授权之上，补齐 Muse 执行端外部协议与租约机制，使「ChatGPT 创建 → Muse 领取执行 → 回传结果」在非生产环境可闭环：

1. **claim**：`POST /muse/v1/tasks/claim`（scope `tasks:claim`），请求 `supported_task_types`*（1–32 项）、`claim_request_id`*（客户端 UUID）、`capabilities`、`max_tasks`（1–10，缺省 1）、`wait_seconds`（0–25 长轮询，缺省 0）；空领取返回 `200 {tasks:[]}` 非错误；审计 `task.claim`（含空领取 `outcome=empty`）。
2. **租约建立**：claim 即转 `claimed` 并写租约：`lease_owner=principal_id`、新 `lease_id`、新 `execution_id`、`fencing_token` 严格递增、`lease_expires_at=now+120s`（且不超过 `deadline_at`）、`claim_count+1`。响应含 `task_id/objective/payload/required_agents/deadline_at/lease_id/fencing_token/lease_expires_at/execution_id`。
3. **ack / renew / release**：`ack`（`tasks:claim`，`claimed→running`，同 lease 重复 ack 幂等 200）；`renew`（`tasks:execute`，到期 = now+120s 只延不缩、不超 `deadline_at`；执行端建议 40s 周期续租）；`release`（`tasks:execute`，回 `queued`、清租约字段、fencing 基数不回退、已释放重复 release 幂等 200）。
4. **回收与上限**：租约过期任务在 claim 事务前段惰性回收（+ 服务端扫描兜底，二者并用），`claim_count` 不清零；`claim_count` 达 `max_claims=5` 仍未终态 → `failed`（`error.code=max_claims_exceeded`）；`deadline_at` 到达 → `timed_out` 裁定（与回收同路径，见 §6 决策点 D3）。
5. **七元组校验**（`P0_AUTHORIZATION_DESIGN.md` §3）：ack/renew/progress/result/release/Artifact 上传下载全部校验——当前 `principal_id == lease_owner`、`lease_id`、`execution_id`、`fencing_token`、`lease_expires_at` 未过期、任务状态合法、scope 匹配。写入类操作以带条件 UPDATE 落地（`WHERE id AND lease_owner AND fencing_token AND status NOT IN 终态`），影响行数 0 即拒绝，防过期执行者覆盖新租约。
6. **错误语义**：非 lease_owner / 不存在统一 `404`（不可见，不泄露存在性）；租约过期且未被接管 `410 lease_expired`；fencing 已被新租约取代 `409 stale_fencing_token`；终态写入/终态 release/终态 renew `409 state_conflict`；`claimed` 未 ack 时 progress `409`；参数越界（类型为空/超 32、`max_tasks`/`wait_seconds` 越界）`422`；领取过频 `429`（claim 单独 60 req/min，带 `Retry-After`）。
7. **幂等**：`principal_id + claim_request_id` 唯一约束兜底——同 ID 同参数重放返回同一批领取结果、不重复占用；同 ID 不同参数 `409`。不得用无约束「先查后插」。
8. **取消 202 联动**（合同 §5.13 中与租约相关部分）：`claimed` 取消立即作废租约+fencing 递增→`cancelled` 200；`running` 取消写 `cancel_requested` 标志+事件、返回 202、状态保持 `running` 并保留租约供确认停止；确认/强制取消后旧执行者写入全拒 409；取消与 result 竞态以先提交事务为准、后到 409；终态重复取消 409；非 owner 404。

### 范围切分建议（请复审裁定，见 §9 D1）

P0 实施计划将 P0-C 定义为「外部协议全端点、租约/fencing/取消202/幂等」。建议 P0-C 一次交付 claim/ack/renew/release/progress/result + 取消 202 联动（七元组守卫无写入端点则无法验收）；Artifact 上传（§5.10，含 multipart/魔数/MinIO）建议仍归 P0-C 但可拆为 P0-C2 子批次单独固定 SHA 交付，避免单批过大。若复审要求严格单批，则按全端点一次交付，测试矩阵相应扩容。

## 2. 文件范围（实施时，全部在私有实现仓）

| 文件 | 变更 |
|---|---|
| `app/p0c_api.py`（新增） | `/muse/v1/tasks/claim|{id}/ack|renew|progress|result|release` 路由与请求/响应 Schema；取消 202 联动改 `app/p0b_api.py` 既有 cancel 路由 |
| `app/lease.py`（新增） | 租约服务：claim 事务（`FOR UPDATE SKIP LOCKED`，SQLite 降级路径见 §5）、惰性回收、七元组校验、条件 UPDATE 写入守卫、claim 幂等记录读写 |
| `app/models.py` | 新增 `ClaimRequest` 模型（见 §4）；Task 租约字段 P0-B 已建（`lease_owner/lease_id/lease_expires_at/fencing_token/claim_count/execution_id`），原则上不改 |
| `migrations/versions/007_p0c_claim.py`（新增） | `claim_requests` 表 + 索引（见 §4）；可逆 down |
| `app/principal_auth.py` | 复用 P0-B principal/scope 解析；如需 claim 限流计数器在此扩展，不改既有语义 |
| `app/audit_outbox.py` | 复用既有 outbox；新增审计动作 `task.claim/ack/renew/release`（renew 可采样、失败必记）、`task.reclaimed` |
| `tests/test_p0c_claim.py`（新增） | SQLite 层 API 矩阵 |
| `tests/test_p0c_pg.py` + `tests/pg_scenarios.py` 扩展 | PG 并发领取/回收/fencing 场景（复用 `tests/pg_guard.py` 临时库隔离） |
| 交付仓 | 交付报告 + 脱敏源码快照 + evidence（沿 P0-B 固定 SHA 模式） |

不触碰：生产任何文件、`source_snapshot/`、既有迁移 001–006、CI workflow（仍 BLOCKED，不以本地结果冒充）。

## 3. 依赖与兼容假设

- P0-B 已验收能力：三 principal、scope 体系（`tasks:claim` 含 ack、`tasks:execute`、`artifacts:write`）、owner 绑定、拒绝审计、audit_outbox 事务性持久化、PG 测试库隔离。
- 任务创建侧现状：`task_type` 目前存于 `payload["task_type"]`（`app/p0b_api.py:58`），tasks 表无独立列。claim 按类型匹配需可索引查询——方案二选一（§9 D2）：(a) 迁移 007 增加 `tasks.task_type` 列并从 payload 回填（仅测试数据）；(b) 查询 JSON 字段（PG `payload->>'task_type'`，SQLite `json_extract`），不加列。推荐 (a)：匹配语义明确、索引简单、与合同 §7.3 SQL 一致；回填仅非生产测试数据。
- `capabilities` 与 `required_agents` 求交集匹配：`required_agents` 为 JSON 列，匹配在候选集内应用层过滤（候选集由 `status='queued' AND task_type IN (...)` 行锁圈定后过滤，仍在同一事务内，避免竞态）。
- 长轮询 `wait_seconds`：服务端轮询间隔建议 500ms、总时长不超 `wait_seconds`；等待期间不持有行锁/事务（每轮独立短事务尝试领取），防连接池耗尽；客户端断开即停。
- 时钟：租约到期以服务端 `now()` 为准；测试用可注入时钟或直接改 `lease_expires_at` 构造过期，不 sleep 等真实 120s。
- Redis 非权威：P0-C 不依赖 Redis 正确性；通知/唤醒不在本期（长轮询为 DB 轮询）。

## 4. 迁移与回滚

迁移 007（仅非生产库，实施获批后执行）：

- 新增表 `claim_requests`：`id`、`principal_id`（FK principals）、`claim_request_id`、`request_digest`（参数摘要，判同 ID 不同参数 409）、`response_json`（重放返回同一批结果）、`created_at`；唯一约束 `(principal_id, claim_request_id)`；索引 `created_at`（供过期清理，保留期建议 24h，清理任务不在本期、仅留索引）。
- （若采 D2-a）`tasks` 加 `task_type` 列（可空→回填→非空默认 `''` 视回填结果定）+ 索引 `(status, task_type, created_at)` 支撑 claim 查询；`tasks` 加索引 `(status, lease_expires_at)` 支撑回收扫描。
- Task 租约字段已存在于 006，不重复加列；实施前以 `\d tasks` 实测核对字段与类型，差异写入交付报告。
- 前向：`alembic upgrade head` 于一次性测试库；回滚：`alembic downgrade -1` 删除新表/新列/新索引（数据仅测试数据，无生产回滚议题）；验收含 up→down→up 三段实测（沿 P0 计划）。
- 已知遗留：全链 sqlite migration 在既有 005 失败（非 006/007 引入，P0-B 已记录）；007 的 sqlite 可逆性以「006 基线库」为起点验证并如实标注，不掩盖 005 问题。

## 5. 并发与一致性设计

- PG claim 单事务：前段惰性回收（行锁圈定 `status IN ('claimed','running') AND lease_expires_at < now()`，转 `queued` 或达上限转 `failed`，写 `reclaimed` 事件+审计）→ `SELECT ... WHERE status='queued' AND task_type = ANY(:types) AND (deadline_at IS NULL OR deadline_at > now()) ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT :max_tasks` → 同事务 UPDATE 建租约（fencing+1）→ 写 `claim_requests` 幂等记录 + 事件 + outbox → commit。任一步失败全回滚，审计失败按 P0-B 语义 503 且操作不执行。
- SQLite 降级：无 `SKIP LOCKED`，以 `BEGIN IMMEDIATE` 写锁 + 条件 UPDATE（`WHERE status='queued'`，影响行数校验）保证单领取；SQLite 层只验语义正确性，并发强度结论以 PG 为准，不以 SQLite 代替 PG 验收。
- fencing 防覆盖：所有执行端写入走条件 UPDATE；过期执行者迟到 result/progress/renew 影响行数 0 → `409 stale_fencing_token`，结果不落库（仅审计摘要，不存 payload）。
- at-least-once 明示：租约过期重领意味着任务可能执行两次；Hub 只保证记录不重复，不撤销外部副作用（合同 §8.2），交付报告须原样声明。
- 取消竞态：cancel 与 result 均以行锁+状态条件提交，先提交者胜、后到 409；`running` 取消 202 后租约保留，执行者确认停止的通道为 release/result(failed,error.code=cancelled) 二选一（§9 D4 请裁定），宽限期（建议 = 租约剩余时长）后回收路径强制 `cancelled`。

## 6. 测试计划

SQLite 层（`pytest -q`，新增 `tests/test_p0c_claim.py`）：

1. claim 基本流：类型匹配/不匹配、空领取 200 `[]`、`max_tasks` 上限与越界 422、`supported_task_types` 空/超 32 项 422、缺 `claim_request_id` 422、scope 不足 403、ChatGPT/ADMIN 身份 claim 403。
2. 幂等：同 `claim_request_id` 同参数重放返回同一批（lease_id/fencing 不变、`claim_count` 不增）；同 ID 不同参数 409；不同 principal 同 ID 互不干扰。
3. ack/renew/release：正常转换、重复 ack/release 幂等、renew 只延不缩且不超 deadline、终态 renew/release 409、未 ack progress 409。
4. 七元组矩阵：逐项破坏（错 owner→404、错 lease_id、错 execution_id、旧 fencing→409、过期未接管→410、非法状态→409、错 scope→403）× ack/renew/progress/result/release。
5. 回收与上限：构造过期租约后 claim 触发回收再领取（fencing 递增、claim_count 累计）；`claim_count=5` 后回收转 `failed/max_claims_exceeded`；deadline 到达转 `timed_out`（按 D3 裁定）。
6. 取消联动：queued 取消 200、claimed 取消作废租约 200 且旧执行者写入 409、running 取消 202 状态不变+`cancel_requested`、终态重复取消 409、非 owner 404。
7. 长轮询：`wait_seconds=0` 立即返回；等待期间新任务入队被领到；超时返回空；等待不阻塞其他 claim。
8. 审计：claim（含空领取）/ack/release/reclaim 事件与 outbox 落盘；审计写失败 503 且租约不建立（复用 PG-17 手法，SQLite 层以故障注入模拟）。

PostgreSQL 层（真实 PG16 临时库，`pg_guard.py` 隔离，新增场景编号续 PG-19 起）：

9. 并发领取：N 个进程/连接并发 claim 同一批 queued 任务，断言无任务被双领、`SKIP LOCKED` 不阻塞、每任务 fencing 恰递增一次。
10. 并发回收+领取竞态：过期租约回收与新 claim 并发，断言单租约不变量。
11. 过期执行者防覆盖：A 领取→过期→B 重领→A 迟到 result/renew/progress 全 409 且 B 结果不受影响。
12. 取消与 result 竞态：并发提交，断言恰一成功、另一 409、终态唯一。
13. 迁移 007 up→down→up 实测；claim 幂等唯一约束并发重放（同 ID 并发两请求恰一建租约、另一重放同一结果）。

CI：仍 BLOCKED（token 无 workflow scope）；本期不新增 workflow、不以本地通过冒充 CI；解锁路径不变（用户给 token 加 scope 或网页端添加），解锁后补真实 run 证据。PG 覆盖在 P0-C 验收后仍如实标注范围（新增场景通过 ≠ 全覆盖 PASS）。

## 7. 安全与授权影响

- 新增攻击面为 Muse 身份端点：全部经 P0-B principal 认证（无效/撤销 401、过期 410 `credential_expired`、scope 不足 403）；ADMIN 经 Gateway 403 规则不变，ADMIN 不可 claim。
- 越权统一 404：非 lease_owner 与任务不存在同响应，防存在性探测；claim 响应只含被领任务字段，不泄露 owner principal_id 等合同外字段；ChatGPT 侧视图仍不含 lease_id/fencing/execution_id。
- 限流：claim 60 req/min/principal、progress 同任务 ≥5s 间隔，429 带 `Retry-After`；长轮询连接数按 principal 限并发（建议 ≤4，超限 429）。
- progress/result 内容沿合同脱敏与凭据正则拒绝（422+安全审计、不落原文）；result `output` ≤256KB、summary ≤1000。
- 审计：成功与拒绝均审计（拒绝含匿名指纹，沿 P0-B）；claim 空领取也审计防探测不可见。
- 无新秘密、无新付费 API、无生产凭据变更；测试用独立测试凭据。

## 8. 排除项

- P0-C 实施本身（本方案复审批准前不编码/不迁移/不部署）。
- MCP Gateway（P0-E）、非生产 E2E 十步（P0-F）、安全/Redis 中断专项（P0-D；本期仅含 §6 所列并发与竞态）。
- Artifact 字节存储/MinIO 选型变更（若 D1 拆分，上传端点归 P0-C2；下载侧 P0-B 已有只读路径不动）。
- Provider/Agent 接入（Cue/豆包/Today/Hark）、R11、M2-1B、生产部署与生产迁移、CI workflow 新增、付费 API/套餐升级。
- claim_requests 过期清理定时任务、服务端扫描回收的常驻进程部署（本期只实现扫描函数+测试调用，常驻调度另议）。

## 9. 待复审裁定的决策点

- D1 范围切分：全端点单批 vs claim 核心 + Artifact 上传拆 P0-C2（§1 建议后者）。
- D2 `task_type` 落列（迁移加列+回填）vs JSON 查询（§3 推荐前者）。
- D3 `timed_out` 裁定触发：仅回收扫描时裁定 vs claim/读取时惰性裁定并用（建议并用，与回收同路径）。
- D4 running 取消后执行者确认停止通道：release vs result(failed/cancelled)（建议两者皆可、Hub 均转 `cancelled`）。
- D5 长轮询实现：DB 轮询 500ms（本期）是否接受，或要求 LISTEN/NOTIFY（建议 DB 轮询，P0-D 再评估）。

## 10. 验收标准（实施获批后，固定 SHA 交付）

1. §6 全部用例通过并附原始输出证据（SQLite 全套 + PG 新增场景），失败/未跑如实标 BLOCKED/PARTIAL，不以总 PASS 掩盖。
2. API 矩阵与合同 §5.15 逐行对账（方法/路径/身份/scope/成功码/幂等键），偏差逐条列明。
3. 七元组矩阵（§6.4）全格有断言；410/409/404 语义各有正反例。
4. 并发不变量（单租约、fencing 单调、终态唯一）在 PG 真实并发下断言通过。
5. 迁移 007 up→down→up 实测记录；生产未触碰声明与基线 SHA 对照。
6. 交付仓固定 SHA + 脱敏快照 + manifest，暂停等独立复审；CI 仍 BLOCKED、PG 覆盖范围如实标注。
7. 本方案 §9 决策点在实施前全部有裁定记录，实施不偏离裁定；偏离须停工回报。
