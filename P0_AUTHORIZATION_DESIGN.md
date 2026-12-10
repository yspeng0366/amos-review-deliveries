# P0-B 独立身份与任务归属设计（R1–R7 修订版，待审查，未实现）

> 依据冻结合同 V3.1/1.0 与权限矩阵。设计 PASS 不代表实现。审查通过后才写 P0-B 代码。

## 1. Principal 与凭据模型
三类 principal：`chatgpt`、`muse`、`admin`。表 `principals`(id UUID, type, display_name, status, created_at) 与 `credentials`(id, principal_id, token_hash, pepper_version, audience=`amos-hub`, scopes, issued_at, expires_at, revoked_at, rotation_version, last_used_at)。
- 不透明 Token 原文仅签发时出现一次；库中存 HMAC-SHA256(token, pepper)，**pepper 不存数据库**，由环境/密钥管理注入，带 pepper_version 支持双版本并行校验的安全轮换：新签发用新版本，旧版本凭据在过期/撤销后退役。
- 轮换：签发新凭据（rotation_version+1）→ 旧凭据设短宽限过期 → 撤销旧凭据，全程审计。
- 过期状态码存在冻结合同冲突（主规格/Schema/一致性报告与矩阵 §5 为 410 credential_expired，矩阵 §10 表为 401），见 P0_CONTRACT_CONFLICTS.md CC-01；合同层裁定前不实现认证过期语义，本设计暂以 410 为待裁定占位。无效/撤销/audience 不符 401；scope 不足或 principal_type 不匹配 403。

## 2. ADMIN scope 与管理 API 映射（R5/R11，依据冻结权限矩阵 §4/§9）
全部仅 principal_type=admin、独立管理入口、Gateway 不暴露、不代理 ADMIN 凭据；成功与拒绝均审计（字段见 §7）；对象级条件：目标对象存在性对 ADMIN 可见但操作须记原因（取消/转交/撤销/配置变更必填 reason）。
| 能力（矩阵行） | scope | method + path | 对象级条件 |
|---|---|---|---|
| Agent Registry 管理（#14） | agents:write | POST/GET/PATCH/DELETE /admin/v1/agents[/{id}] | agent 存在；删除须无在途任务或强制标记 |
| Provider 管理（#15） | providers:write | POST/GET/PATCH/DELETE /admin/v1/providers[/{id}] | Provider 凭据永不下发 ChatGPT/Muse，响应脱敏 |
| 全局审计读取（#16） | admin:audit:read | GET /admin/v1/audit-logs | 只读；过滤参数不含敏感内容 |
| principal 创建/停用/撤销（#17） | admin:principals | POST/GET /admin/v1/principals；PATCH /admin/v1/principals/{id}；POST /admin/v1/principals/{id}/revoke | 被撤销者不能自恢复；撤销写 revoked_at |
| credential 签发/轮换/撤销 | admin:credentials | POST /admin/v1/principals/{id}/credentials；POST /admin/v1/credentials/{id}/rotate；DELETE /admin/v1/credentials/{id} | 原文仅签发响应出现一次 |
| 系统配置管理（#18） | admin:config | GET/PATCH /admin/v1/config | 变更审计含前后值摘要（非秘密）；秘密配置不可经 API 读原文 |
| 任务跨 owner 查询（#3/#11） | admin:tasks:read | GET /admin/v1/tasks[/{id}]、GET /admin/v1/tasks/{id}/artifacts[/{aid}/download] | 跨 owner 只读+审计 |
| 任务代创建（#1/§6） | admin:tasks:create-for | POST /admin/v1/tasks（显式 target owner） | 见 §5 幂等 |
| 任务取消（#13） | admin:tasks:cancel | POST /admin/v1/tasks/{id}/cancel | 必填 reason；状态机规则同外部取消 |
| 任务转交（§9） | admin:tasks:transfer | POST /admin/v1/tasks/{id}/transfer | 指定目标 principal+reason；终态默认只读转交；租约不受影响 |
| Artifact 删除/保留策略（矩阵 §8） | admin:artifacts:delete | DELETE /admin/v1/tasks/{id}/artifacts/{aid} | 不破坏审计元数据 |
禁止项（#19/#20）：直连 Redis、执行 Shell 对所有 principal 拒绝；ADMIN 业务权限不等于 Shell/Redis/DB 直连，运维走带外通道。未在冻结矩阵授权的管理能力不新增。

**ADMIN_BOOTSTRAP_TOKEN**：仅一次性 ADMIN 凭据初始化/引导机制，不作 ChatGPT/Muse 身份，不作永久业务 API 旁路。流程：首次启动以其调用初始化端点创建首个 admin principal+正式凭据 → 立即停用 bootstrap（配置移除/开关关闭，审计记录）→ 后续仅正式凭据。Break-glass 如确需：单独开关、启用须双人/用户确认、时限≤1h、自动过期、全程审计、事后轮换；不得隐式沿用旧 Bearer 认证。

## 3. 认证上下文与租约绑定 Muse principal（R1）
认证中间件注入不可变 context(principal_id/type/scopes/correlation_id)；请求体 requester/actor/owner/lease_owner 一律不信任，服务端字段注入按合同 422。
- claim 时服务端从 context 取 principal_id，原子写入 `lease_owner = principal_id`（与 lease_id/execution_id/fencing 递增同事务、行锁）。
- ack/renew/progress/result/release/Artifact upload/download 全部校验七元组：当前 principal_id == lease_owner、lease_id、execution_id、fencing_token、lease_expires_at 未过期、任务状态合法、scope。
- 仅获知他人 lease_id/execution_id/fencing 不能操作：principal 不匹配统一 404（内部审计记真实原因）。
- 多 Muse principal 相互隔离进入 P0-D PG 并发与越权测试清单。

## 4. Artifact 授权（R2/R3）
三种读取路径，互不等同：
- ChatGPT：`artifacts:read-own` + 所属 Task owner == 当前 principal。
- Muse：关联任务当前有效租约 + 当前 principal == lease_owner（七元组校验），**不是** artifacts:read-own。
- ADMIN：admin:tasks:read 独立入口 + 审计。
Artifact 无独立 owner 语义，权限继承所属 Task，**联表校验 Task owner 为唯一权威**。若保留 artifacts.owner_principal_id 冗余列：非授权来源；ADMIN 转交时与 Task owner 同事务同步；不一致拒绝访问并审计。禁止两套独立 owner 关系。

## 5. 创建与幂等（R4）
字段区分：`owner_principal_id`（实际归属）、`created_by_principal_id`（操作者）、`idempotency_key`。唯一范围 `(effective_owner_principal_id, idempotency_key)`：ChatGPT 创建 effective owner=自身；ADMIN 代创建必须显式指定目标 owner，幂等范围用目标 owner、不用 ADMIN 操作者 ID，操作者入审计。同 owner 同键同内容重放原任务、同键异内容 409、不同 owner 不可探测存在性。

## 6. 对象级授权全链路
ChatGPT detail/list/events/result/Artifact/cancel：`WHERE id=? AND owner_principal_id=?`，不命中统一 404。Muse：§3 七元组。终态写入 409、租约过期未接管 410、旧 fencing 409。

## 7. 全链路审计（R6）
成功与拒绝均审计。字段：principal_id, principal_type, action, resource_type, resource_id, correlation_id, execution_id, outcome, failure_reason, created_at。不记 Token/密码/API Key/Cookie/完整 payload/Artifact 内容。
- 写入型操作：业务状态变更+事件+审计同事务提交。
- 审计可靠性（R13，详见 P0_AUDIT_RELIABILITY_DESIGN.md）：写入型操作业务+事件+审计同事务，审计失败事务回滚、API 503；只读成功/拒绝审计经 PostgreSQL 事务性 outbox 持久化（与请求处理同库落盘后异步投递 audit_logs），禁止进程内内存队列作唯一重试。DB/outbox 不可用时：写入型与敏感只读（跨 owner 查询、Artifact 下载、审计读取）返回 503 拒绝服务；普通只读拒绝仍返回原 404/403 但必须先成功写 outbox，否则 503。不得忽略审计错误宣称审计完整。
- 越权 404 外部响应一致，内部审计记真实拒绝原因。

## 8. 迁移边界与完整性（R7）
Migration 006 起仅非生产库。既有无 owner 任务：不猜测、不由 requester 推导、不自动分配给 ChatGPT/Muse、不默认暴露给外部主体；测试库非空且无法安全映射时迁移前置检查停止并报告（owner 列先 nullable+检查，确认空/已映射后才加 NOT NULL 与 FK）。
复合幂等唯一索引升级：先建 (effective_owner, idempotency_key) 唯一索引再删全局唯一；downgrade 恢复全局唯一前预检跨 owner 重复 key，存在则安全失败并报告，不删改任务数据。
**external_status 唯一实现方式：服务端映射函数 + 响应层计算，不建列不建视图**；内部状态为存储真源，外部八状态由冻结映射表确定性导出，映射变更须合同修订。draft/validating/planned/approval_required 不映射为外部状态。
