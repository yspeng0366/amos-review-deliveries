# AMOS ChatGPT ↔ Muse 端到端验收测试计划 V3

> 状态声明：本文件为**设计阶段验收标准**。文中接口、状态机、租约与幂等语义均为待实现规格；
> 所有用例当前执行状态为 `NOT STARTED`，依赖外部条件者为 `BLOCKED`。
> 不得将本计划中的“预期结果”表述为已通过、已连通或已部署。
> SQLite 既有测试通过不等于 PostgreSQL 集成验收通过；人工复制成功不等于自动交接成功。

## 1. 范围与被测接口

### 1.1 目标闭环

ChatGPT 创建任务 → AMOS Hub 保存任务及服务端 owner → Muse 领取并执行 →
Muse 回传进度、结果与 Artifact → Hub 落库并完成任务 → ChatGPT 查询并下载。
验收对象是该闭环的**功能正确性、并发安全、幂等、租约、故障恢复与可审计性**，
不包含生产部署、生产数据变更与真实凭据使用。

### 1.2 接口清单（设计合同）

| 编号 | 方法与路径 | 调用身份 | 用途 |
|---|---|---|---|
| API-C1 | `POST /chatgpt/v1/tasks` | ChatGPT | 创建任务 |
| API-C2 | `GET /chatgpt/v1/tasks/{id}` | ChatGPT | 查询自己任务 |
| API-C3 | `GET /chatgpt/v1/tasks/{id}/events` | ChatGPT | 查询自己任务事件 |
| API-C4 | `GET /chatgpt/v1/tasks/{id}/result` | ChatGPT | 读取自己任务结果 |
| API-C5 | `GET /chatgpt/v1/tasks/{id}/artifacts` | ChatGPT | 列出自己任务 Artifact |
| API-C6 | `GET /chatgpt/v1/artifacts/{id}/download` | ChatGPT | 下载自己任务 Artifact |
| API-C7 | `POST /chatgpt/v1/tasks/{id}/cancel` | ChatGPT | 取消自己有权取消的任务 |
| API-M1 | `POST /muse/v1/tasks/claim` | Muse | 领取待处理任务 |
| API-M2 | `POST /muse/v1/tasks/{id}/ack` | Muse | 确认领取 |
| API-M3 | `POST /muse/v1/tasks/{id}/renew` | Muse | 续租 |
| API-M4 | `POST /muse/v1/tasks/{id}/progress` | Muse | 提交进度 |
| API-M5 | `POST /muse/v1/tasks/{id}/result` | Muse | 回传结果 |
| API-M6 | `POST /muse/v1/tasks/{id}/artifacts` | Muse | 上传 Artifact |
| API-M7 | `POST /muse/v1/tasks/{id}/release` | Muse | 释放租约 |

### 1.3 状态机（验收基准）

对外状态集合：`queued / claimed / running / succeeded / partial / failed / cancelled / timed_out`（draft 仅内部状态，不对外开放，创建直接 queued）。

| 当前状态 | 合法后继 | 触发主体 | 说明 |
|---|---|---|---|
| queued | claimed, cancelled, timed_out | Muse / ChatGPT / 系统 | 被领取、取消、排队超时 |
| claimed | running, queued, cancelled, timed_out | Muse / 系统 / ChatGPT | ack 后运行；释放或租约过期回队列 |
| running | succeeded, partial, failed, cancelled, timed_out | Muse / ChatGPT / 系统 | 终态或取消/超时 |
| succeeded / partial / failed / cancelled / timed_out | （无） | — | 终态不可重开、不可续租、不可改结果 |

非法转换（如 `queued → succeeded`、`succeeded → running`、`cancelled → claimed`）
一律返回 `409`，且不得产生 DB 状态变化，仅记录拒绝审计事件。

### 1.4 全局语义（每条用例默认适用）

- **owner 服务端绑定**：任务 owner 取自认证上下文 `principal_id`，请求体 `requester`
  仅为显示字段，不参与授权。
- **幂等范围**：`principal_id + idempotency_key` 唯一；同身份重复提交返回原任务，
  不同身份同 key 各自独立、互不可见。
- **租约与 fencing**：领取产生 `lease_id`、`lease_owner`、`lease_expires_at` 与单调递增
  `fencing_token`；续租、进度、结果、Artifact、释放均须校验当前租约与 fencing_token，
  旧 token 写入：租约过期未被接管 `410 lease_expired`，已被新租约取代 `409 stale_fencing_token`。
- **越权不可见**：访问他人任务/Artifact 统一返回 `404`，响应体与不存在资源不可区分。
- **错误信封**：`400/401/403/404/409/410/413/415/422/429/500/503/504` 均返回统一 error envelope，
  含 `code`、`message`、`correlation_id`；不得泄露 Token、堆栈、SQL 或内部路径。
- **审计**：每次状态转换与拒绝均写审计事件，含 `principal_id`、`principal_type`、`action`、
  `resource_type`、`resource_id`、`correlation_id`、`execution_id`、`outcome`、`timestamp`、
  `failure_reason`；严禁记录 Token/密码/API Key/私钥/敏感文件内容。
- **关联标识**：全链路透传 `correlation_id`；每次领取生成唯一 `execution_id`，
  外部副作用以 `execution_id` 为幂等键，DB 幂等不自动保证外部操作只执行一次。

## 2. 测试环境分层

| 层级 | 环境 | 覆盖内容 | 当前状态 | 说明 |
|---|---|---|---|---|
| L1 | SQLite 单元测试 | 状态机、Schema 校验、幂等逻辑、权限判断纯逻辑 | PARTIAL（既有测试存在） | 快速反馈；**不得替代 PG 验收** |
| L2 | PostgreSQL 16 集成 | 并发 claim、行锁、唯一约束、事务回滚、隔离 | BLOCKED | CI workflow scope 未开通，见 §6 |
| L3 | 隔离全栈 | Hub + Redis + PG + Gateway + 模拟 Muse/ChatGPT 客户端 | NOT STARTED | 独立网络/端口/数据卷，与生产隔离 |
| L4 | ChatGPT 真实平台 | 自定义 MCP、写入工具、认证模式、Secure MCP Tunnel | BLOCKED | 平台能力未验证，不得推测 PASS |

分层原则：

1. L1 只证明逻辑正确，不证明并发与隔离；L2 未通过前不得宣称“集成验收通过”。
2. L3 故障注入（停 Redis、停 PG、杀 Worker、断 Gateway）只在隔离环境执行，
   禁止对生产 VPS、生产 DB、生产 Redis 做任何注入或重启。
3. L4 在获得真实工作空间验证证据（截图/日志/工具调用记录，脱敏）前保持 `BLOCKED`，
   其阻塞不影响 L1–L3 推进，但影响“可进入生产接入”的最终结论。
4. 每层使用独立凭据与独立数据，测试 Token 不得与 ADMIN Token 共用，
   不得写入仓库、日志或报告原文。

## 3. 前置条件与测试数据 / 身份夹具

### 3.1 前置条件

- [ ] 被测版本固定 commit SHA 已记录，源码快照 SHA256 与被测构建一致。
- [ ] 数据库 Migration 在空库可重复执行，`upgrade → downgrade → upgrade` 无报错（L2/L3）。
- [ ] 服务健康检查通过：Hub `/health`、PostgreSQL、Redis、Gateway 分别可探活。
- [ ] 时钟同步（NTP），租约/过期类用例以服务端时间为准，测试端记录时钟偏差。
- [ ] 审计与日志采集开启，`correlation_id` 可检索；日志脱敏规则已配置。
- [ ] Artifact 存储为隔离卷/桶，配额与单文件上限已按规格配置。

### 3.2 身份夹具

| 夹具 | principal_type | scopes（设计） | 用途 |
|---|---|---|---|
| `chatgpt-a` | chatgpt | tasks:create/read/cancel, artifacts:read | 主创建者 |
| `chatgpt-b` | chatgpt | 同上 | 越权/隔离对照 |
| `muse-1` | muse | tasks:claim/ack/renew/progress/result/release, artifacts:write | 主执行者 |
| `muse-2` | muse | 同上 | 并发领取/接管对照 |
| `admin-1` | admin | 全部管理 scope | 仅验证隔离，不参与正常闭环 |
| `revoked-1` | chatgpt | 已撤销 | 撤销后拒绝验证 |
| `expired-1` | muse | 已过期 | 过期拒绝验证 |

夹具要求：每身份独立凭据、独立 `principal_id`；Token 仅存哈希；
用例结束轮换或销毁测试凭据；报告只记录夹具名，不记录 Token 原文。

### 3.3 测试数据

| 数据 | 规格 |
|---|---|
| 标准任务 | objective 非空、payload 为合法 JSON、任务类型在 muse-1 能力内、deadline 未过期 |
| 无能力任务 | 任务类型不在任何 Muse 能力声明内（验证无可领取） |
| 大 payload | 接近规格上限与超上限各一份（上限以 API 合同为准） |
| Artifact 样本 | 小文本文件、合法二进制、空文件、超限文件、非法 MIME（安全计划详测） |
| 幂等键 | 每用例独立 UUID；幂等专项用例复用同 key |
| 时间参数 | lease_duration、renew_interval、reclaim_after、任务 deadline 均可配置为秒级以便测试 |

每条用例须自带数据隔离：独立任务、独立幂等键、独立 correlation_id；
用例间不依赖执行顺序；清理只删测试数据，不触碰生产数据。

## 4. 端到端正常往返用例 AT-E2E-01（13 步）

前置：L3 隔离全栈健康；`chatgpt-a`、`muse-1` 凭据有效；无历史同幂等键任务。
全程同一 `correlation_id`（或可关联的派生 id）。

| 步 | 请求（身份） | 预期 HTTP / 响应要点 | 预期 DB 变化 | 预期审计事件 |
|---|---|---|---|---|
| 1 | `POST /chatgpt/v1/tasks`（chatgpt-a，含 idempotency_key） | `201`，返回 task_id、status=`queued` | 新建 task，owner=`chatgpt-a` 的 principal_id，status=queued | task.created / success |
| 2 | Hub 内部校验（无外部请求） | — | owner、幂等唯一键、deadline、payload 哈希落库 | （与步 1 同事务） |
| 3 | `POST /muse/v1/tasks/claim`（muse-1，supported_task_types、capabilities、max_tasks=1、claim_request_id、wait_seconds=0） | `200`，返回 task_id、objective、payload、required_agents、deadline_at、lease_id、execution_id（Hub 生成）、fencing_token、lease_expires_at | status queued→claimed，lease_owner=muse-1，fencing_token 初始化/递增，execution_id 生成 | task.claimed / success |
| 4 | （领取即占用）`POST /muse/v1/tasks/claim`（muse-2） | `200` 且 `tasks:[]` | 无变化，任务不被重复领取 | task.claim / empty |
| 5 | `POST /muse/v1/tasks/{id}/ack`（muse-1，带 fencing_token） | `200`，status=`running` | status claimed→running，ack 时间落库 | task.acked / success |
| 6 | Muse 本地执行（模拟，记录 execution_id） | — | 无 Hub DB 变化 | — |
| 7 | `POST /muse/v1/tasks/{id}/progress`（muse-1，带 fencing_token） | `202` | 新增 task_event（progress），最终结果字段不变 | task.progress / success |
| 8 | `POST /muse/v1/tasks/{id}/artifacts`（muse-1，artifacts:write，带 lease_id/fencing_token/idempotency_key） | `201`，返回 artifact_id、sha256、size | artifact 绑定 task_id，owner 自任务 owner 继承，真实字节落存储，SHA256 落库 | artifact.uploaded / success |
| 9 | `POST /muse/v1/tasks/{id}/result`（muse-1，Result Envelope schema_version=1.0，artifacts=[步 8 的 artifact_id]） | `200`，status=`succeeded` | Hub 校验 fencing/Artifact 归属/合同后原子提交终态：status running→succeeded，result 落库，completed_at 写入，租约失效 | task.result_submitted / success |
| 10 | Hub 完成校验（无外部请求） | — | 任务终态、结果、Artifact 三者一致；无悬挂租约 | task.completed / success |
| 11 | `GET /chatgpt/v1/tasks/{id}`（chatgpt-a） | `200`，status=`succeeded`，owner 字段不泄露他人信息 | 无变化（只读） | task.read / success |
| 12 | `GET /chatgpt/v1/tasks/{id}/result` + `/events`（chatgpt-a） | `200`，结果与步 8 一致；事件含 created/claimed/acked/progress/artifact_uploaded/result 全序 | 无变化 | task.result_read、task.events_read / success |
| 13 | `GET /chatgpt/v1/tasks/{id}/artifacts` + `GET /chatgpt/v1/artifacts/{aid}/download`（chatgpt-a） | `200`，下载字节 SHA256 与步 8 一致，Content-Type 正确 | 无变化（下载计数如有则 +1） | artifact.listed、artifact.downloaded / success |

唯一顺序（P2-01）：先上传 Artifact（步 8）后提交 Result 引用 artifact_id（步 9）；终态或租约失效后禁止再上传（AT-09、ST 相关用例）。
验收要点：13 步全通、状态序列合法、事件顺序完整、Artifact 字节一致、
全程无 ADMIN 凭据参与、审计可按 correlation_id 串联。

## 5. 功能用例表

约定：`DB 变化` 列写明预期落库变化；“无”表示不得产生状态/结果/租约变化
（拒绝审计事件除外）。每条用例执行状态初始为 `NOT STARTED`。

| 编号 | 场景与步骤 | 预期 HTTP | 预期 DB / 事件 |
|---|---|---|---|
| AT-01 | 无可领取任务：队列为空或任务类型与 muse-1 能力不匹配时 claim | `200` 且 `tasks:[]` | 无任务状态变化；无租约生成 |
| AT-02 | 多 Muse 并发领取：1 个 queued 任务，muse-1/muse-2 同刻 claim（≥10 并发，L2/L3） | 恰 1 个 `200` 含任务，其余空/冲突 | 仅 1 条租约、1 个 execution_id；status=claimed 一次 |
| AT-03 | 重复领取：同一 muse-1 以相同 claim 幂等标识重试 claim | `200` 返回同一 task/lease（不重复占用） | 返回原领取结果，fencing_token 不递增 |
| AT-04 | 领取后崩溃：muse-1 claim+ack 后进程被杀，不续租、不回传 | 崩溃期间无请求；租约过期后 muse-2 claim 成功 | 过期回收：status 回 queued 后被 muse-2 claimed；fencing_token 递增；事件含 lease_expired/reclaimed |
| AT-05 | 续租：running 中 muse-1 在过期前 renew（正确 fencing_token） | `200`，lease_expires_at 顺延 | 租约到期时间更新；status 不变；事件 task.renewed |
| AT-06 | 租约过期回收：不续租等待 reclaim_after 后由 muse-2 claim | muse-2 `200` 领取成功 | lease_owner 变更、fencing_token 递增、旧 execution_id 失效 |
| AT-07a | 已被新租约接管的旧执行者回传：AT-06 后 muse-1 以旧 fencing_token 提交 result/progress/artifact | `409` stale_fencing_token | 结果/进度/Artifact 均不落库；status 以新执行者为准；拒绝审计 |
| AT-07b | 租约过期未被接管时原执行者回传 | `410` lease_expired | 同上不落库；任务可被重新 claim |
| AT-08 | 结果重复回传幂等：同一 execution_id+fencing_token 重复 POST result（内容相同） | `200` 返回原结果（幂等） | 仅一条最终结果；completed_at 不变；不重复写完成事件 |
| AT-09 | 结果冲突回传：终态后以不同内容再次 POST result | `409` | 原结果不变；拒绝审计 |
| AT-10 | Artifact 重复上传：同 task、同内容哈希、同幂等标识重复上传 | `200` 返回同一 artifact_id（首次 `201`） | 仅一份字节与一条记录；SHA256 一致 |
| AT-11 | Artifact 同名异内容上传：同文件名不同字节再次上传 | `201` 新 artifact_id | 两条记录并存，哈希各异，互不覆盖 |
| AT-12 | 取消 queued/claimed 任务：chatgpt-a cancel 未领取或已领取未运行任务 | `200`，status=`cancelled` | queued 直接 cancelled；claimed 作废租约（fencing 递增）后 cancelled；后续 claim 不再返回该任务 |
| AT-13 | 协作取消 running 任务：chatgpt-a cancel 运行中任务 | cancel `202`，status 仍 `running` 且 cancel_requested=true、写 cancel_requested 事件；muse-1 确认停止（release/ack 取消）后转 `cancelled`；超宽限期且租约失效由 Hub 强制终止并递增 fencing | 取消确认前不进终态；确认/强制后旧执行者 progress/result/Artifact 全部 `409`；取消与结果回传竞态以先成功提交事务为准，后者 `409` |
| AT-14 | 取消终态任务：对 succeeded/failed/cancelled 任务 cancel | `409` | 状态不变；拒绝审计 |
| AT-15a | 执行超时状态冲突：deadline 到期转 timed_out 后原执行者提交 result | `409` state_conflict；GET 显示 `timed_out` | status→timed_out；事件 task.timed_out |
| AT-15b | 超时后租约过期未接管时 renew | `410` lease_expired | 租约失效，不复活任务 |
| AT-16 | 排队超时：queued 超过排队时限未被领取 | GET 显示 `timed_out`；claim 不再返回 | status queued→timed_out；事件齐全 |
| AT-17 | Muse 失败回传：muse-1 提交 status=`failed` 的 Result Envelope（含 error） | `200`，status=`failed` | error 落库；终态；ChatGPT 可读失败原因（脱敏） |
| AT-18 | Muse 部分成功：提交 status=`partial`（部分 output + error） | `200`，status=`partial` | output 与 error 均落库；终态不可重开 |
| AT-19 | 主动释放：muse-1 claim 后 release，muse-2 再 claim | release `200`；muse-2 claim `200` | status claimed→queued→claimed；fencing_token 递增 |
| AT-20 | 非租约持有者释放/续租：muse-2 对 muse-1 租约 release/renew | `404`（非持有者不可见） | 租约不变；拒绝审计 |
| AT-21 | Gateway 超时：Gateway 调 Hub 超时后向 ChatGPT 返回，任务实际已创建 | Gateway 返回 `504` gateway_timeout 统一错误信封（含 correlation_id，与 Hub 503 区分）；ChatGPT 以同幂等键重试得原 task_id | 仅一条任务；无重复创建；correlation_id 可追踪 |
| AT-22 | Hub 短暂不可用：L3 停 Hub 后请求，再恢复重试（同幂等键） | 不可用期 `503`；恢复后重试成功且不重复 | 无半成品任务；恢复后状态一致；审计含失败与重试关联 |
| AT-23 | Redis 不可用、PG 正常：L3 停 Redis 后创建/领取/回传 | 外部 Hub API 以 PG 为权威继续执行（不返回 503）；内部 Worker 派发暂停并告警 | PG 无不一致；Redis 恢复后队列与 DB 对账一致，积压派发补齐 |
| AT-24 | PostgreSQL 不可用：L3 停 PG 后请求 | `503` 错误信封，无堆栈泄露 | 无部分写入；恢复后无脏数据、无重复任务（同幂等键重试） |
| AT-25 | Worker/内部队列恢复：Redis Stream 消费中断后恢复（内部机制，非 Muse 合同） | 恢复后积压被消费或明确告警 | 任务不丢失、不重复执行内部副作用；事件可查 |
| AT-26 | 创建幂等：chatgpt-a 同 idempotency_key 重复 POST tasks（内容相同） | 返回原 task_id，`200` 且 idempotent_replay=true（首次 `201`） | 仅一条任务；owner 不变 |
| AT-27 | 创建幂等冲突：同 key 不同 payload 重复提交 | `409` state_conflict | 不产生第二条任务；原 payload 不被覆盖 |
| AT-28 | 最大领取次数：任务反复被领取后崩溃，达到上限 | 达到 max_claims=5 后 status=`failed`，错误原因 `max_claims_exceeded`，不再被 claim | 领取计数落库；终态事件含原因 |
| AT-29 | 进度限长：progress message 超过 2000 字符 | `422` validation_failed | 进度事件不落库；任务状态不变 |
| AT-30 | 结果 Schema 校验：Result Envelope 缺字段/类型错误/status 非法 | `422` | 结果不落库；status 不变；拒绝审计 |

补充说明：

- AT-02、AT-04、AT-06、AT-07 必须在 L2（PostgreSQL）复跑，SQLite 结果不计入通过。
- AT-21–AT-25 为故障注入，仅 L3 隔离环境；注入与恢复步骤、时间点须记入证据。
- 租约错误码已冻结（过期未接管 410、已被接管 409、非执行者 404、终态 409），用例按固定值断言。

## 6. PostgreSQL 专项（L2）

现状：PostgreSQL 集成验收未完成，CI 因 workflow scope 限制 `BLOCKED`。
在解除阻塞（获得 workflow scope 或等价的 PG CI 通道）前，本节全部用例状态为 `BLOCKED`，
不得以 SQLite 结果替代、不得标记 PASS。

| 编号 | 验证项 | 方法要点 | 通过标准 |
|---|---|---|---|
| PG-01 | 多进程并发 claim | ≥4 进程、≥50 并发 claim 抢 10 个任务，`SELECT … FOR UPDATE SKIP LOCKED` 或等价机制 | 每任务恰被领取一次；无重复租约；无死锁报错外溢为 500 |
| PG-02 | 事务原子性 | claim 事务中途注入失败（约束冲突/连接中断） | 任务状态、租约、事件三者全有或全无 |
| PG-03 | owner 隔离 | chatgpt-a/b 各建任务，交叉查询/取消/读结果 | 交叉访问统一 `404`；DB 层查询带 owner 条件（代码审查+用例双证） |
| PG-04 | Artifact owner 隔离 | 交叉列出/下载他人 Artifact | 统一 `404`；字节不返回；审计拒绝事件 |
| PG-05 | fencing token | 旧 token 在新租约建立后写 result/progress/artifact/renew | 全部拒绝；新执行者结果不被覆盖 |
| PG-06 | 幂等唯一约束 | 并发同 principal+key 创建；不同 principal 同 key 创建 | 前者仅一条任务；后者两条独立任务；唯一索引存在且生效 |
| PG-07 | Token 撤销 | 撤销后立即以旧 Token 请求各接口 | 全部 `401`；撤销在 DB 生效且无缓存窗口（或窗口有界且已声明） |
| PG-08 | 状态转换并发 | cancel 与 result、超时扫描与 renew 并发竞态 | 恰一方成功，另一方 `409`；终态唯一；无非法状态 |
| PG-09 | 失败回滚 | result 落库失败注入（如 Artifact 关联失败） | 任务不进入终态或整体回滚；可重试且幂等 |
| PG-10 | Migration 一致性 | 空库 upgrade、模型与 Migration 对比、downgrade/upgrade | 无漂移；索引/唯一约束与设计一致 |
| PG-11 | 连接池与长事务 | 并发压测下观察连接数、锁等待 | 无连接耗尽 500；claim 延迟在规格阈值内 |
| PG-12 | 备份恢复演练（隔离库） | 备份后恢复到新库，核对任务/审计/Artifact 元数据 | 数据完整；恢复步骤可重复执行 |

SQLite 定位声明：SQLite 仅用于 L1 快速单元测试（状态机、校验、纯逻辑）。
SQLite 的锁语义、并发模型与 PostgreSQL 不同，**SQLite 通过不能证明**
SKIP LOCKED、行锁、唯一约束并发、事务隔离等任何 PG 专项结论。
报告中凡引用 SQLite 结果，必须标注层级 L1，不得与 L2 混写。

## 7. 通过判据

### 7.1 分层判据

| 层级 | 通过条件 |
|---|---|
| L1 | 单元测试全绿；状态机非法转换、Schema 校验、幂等逻辑用例齐全 |
| L2 | PG-01–PG-12 全过（PG-12 可在隔离库演练）；并发用例无 flaky（连跑 3 次全过） |
| L3 | AT-E2E-01 十三步全通；AT-01–AT-30 全过或有经批准的豁免记录 |
| L4 | 真实 ChatGPT 工作空间完成创建→领取→回传→下载闭环并留脱敏证据；未验证前为 BLOCKED |

### 7.2 总体判据（建议进入实现/接入阶段前）

1. L1、L2、L3 全部通过；L4 若仍 BLOCKED，结论只能写“隔离环境验收通过，
   ChatGPT 平台连通未验证”，不得写“端到端连通”。
2. 无 P0/P1 缺陷未关闭：越权可见、重复领取、旧 fencing 覆盖、幂等串号、
   终态被改写、审计含 Token，任一出现即整体不通过。
3. 每条 PASS 用例具备：固定 commit、环境层级、请求/响应（脱敏）、DB 断言结果、
   审计事件、执行时间、执行人/执行器标识。
4. 失败用例须附根因与对策；不允许以“重试后通过”掩盖并发 flaky，
   并发类用例须给出重复运行次数与失败率。

### 7.3 状态标注规则

`PASS` 有直接可重复证据；`PARTIAL` 部分完成有明确缺口；`BLOCKED` 缺权限/环境/外部条件；
`FAIL` 已验证不符合；`NOT STARTED` 未实施未检查。
设计完成 ≠ 功能实现；路由存在 ≠ 端到端连通；SQLite 通过 ≠ PostgreSQL 通过。

## 8. 证据留存要求

| 证据 | 内容 | 要求 |
|---|---|---|
| 测试报告 | 每用例编号、层级、状态、时间、commit SHA | 与交付仓固定 SHA 绑定，不引用可变分支 |
| 请求/响应 | 方法、路径、状态码、响应体（脱敏） | Token/Cookie/凭据一律打码或移除 |
| DB 断言 | 查询语句与结果摘要（任务状态、租约、计数） | 只含测试数据；不导出生产数据 |
| 审计摘录 | correlation_id 串联的事件序列 | 不含 Token/密码/敏感内容 |
| Artifact 校验 | 上传/下载 SHA256、大小、MIME | 字节一致性以哈希为准 |
| 故障注入记录 | 注入动作、时间点、恢复动作（L3） | 证明未触碰生产环境 |
| 环境清单 | PG/Redis/Hub/Gateway 版本、镜像 digest、配置摘要（无密钥值） | 变量只列名称与是否配置 |
| 缺陷清单 | 失败用例、根因、对策、复测结果 | 根因不得写“未查明”后关闭 |

留存位置：随交付版本提交至交付仓（脱敏后），原始日志如含敏感信息只留隔离环境并记录哈希。
证据保留期与审计保留策略一致；删除证据须走可恢复路径并记录。

## 9. 风险与未决事项

- ChatGPT 自定义 MCP / 写入工具 / Secure MCP Tunnel 可用性未验证（L4 BLOCKED），
  影响网络入口选型与最终连通结论，需平台侧证据解除。
- PostgreSQL CI workflow scope 阻塞未解除前，L2 无法在 CI 复跑，
  并发与隔离结论只能来自隔离环境手工/脚本执行，须标注执行方式。
- 合同细节已冻结（见一致性报告），
  冻结后回填本计划断言值，避免用例与实现互相迁就。
- 外部副作用 exactly-once 不可由 DB 幂等保证；execution_id 幂等键的
  外部执行侧落实情况须单独验证，不在本计划 PASS 范围内默认成立。
