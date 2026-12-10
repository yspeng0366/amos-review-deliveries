# AMOS ChatGPT ↔ Muse 权限矩阵 V3
> 文档性质：目标设计规格，未实施。适用范围：ChatGPT 经 MCP Gateway 向 AMOS Hub 提交任务，Muse 以独立服务身份领取、执行并回传结果与 Artifact。
> 本文“允许 / 拒绝 / 条件允许”均为目标规则，不表示当前生产已实现；完成本文不等于生产部署授权。

## 1. 已验证现状基线
| 项目 | 已验证现状 | 证据位置 |
|---|---|---|
| 认证主体 | 仅单一 ADMIN Bearer Token | `app/auth.py` |
| ChatGPT / Muse 身份 | 均无独立 Service Identity | `app/auth.py` |
| 任务 requester | 普通字段，不是认证主体 | `app/models.py:87` |
| 任务幂等键 | `idempotency_key` 全局 unique | `app/models.py:94` |
| 租约字段 | `lease_owner` / `lease_expires_at` / `fencing_token` 已存在 | `app/models.py:97-99` |
| Artifact owner | 无 owner 字段，无任务 owner 继承规则 | `app/models.py`（Artifact 模型） |
| scope / audience / 身份撤销 | 均未建立 | `app/auth.py` |

结论：现有 ADMIN Token 不得转发给 ChatGPT 或 Muse；`requester` 不得参与授权；全局幂等键存在跨身份碰撞与泄露风险；Artifact 不能仅凭 `artifact_id` 授权下载。三主体隔离、owner 绑定、scope 检查均为待实现项。

## 2. 安全原则
- **最小权限**：ChatGPT 只操作自己创建的任务；Muse 只操作可领取池与当前有效租约任务；ADMIN 只走独立管理入口；MCP Gateway 不持有、不转发 ADMIN 权限；任何主体不得经业务 API 直连 Redis 或执行 Shell。
- **服务端身份为准**：真实身份只来自服务端认证上下文；请求体 `requester` 只是显示字段；请求体 `owner_id` / `principal_id` 必须忽略或拒绝；查询参数与自报 Header 不得覆盖认证 principal；Gateway 身份断言必须可验证，不能只信任明文 Header。
- **默认拒绝**：矩阵未列明操作、未授予 scope、owner 不满足、租约不满足、状态不满足，一律拒绝；无法确认归属按不可见处理；条件允许不满足时不得降级为部分允许。
- **不泄露存在性**：越权读他人任务/Artifact 与读不存在资源返回相同 `404` 与相同错误结构；错误消息不含 owner、principal、任务标题；审计内部记录真实原因，对外不暴露。
- **审计不可绕过**：允许与拒绝都记审计（principal、action、resource、outcome）；不记 Token、密码、API Key、私钥、Artifact 敏感内容；ADMIN 操作同样审计，无免审计通道。

## 3. 三个安全主体
### 3.1 ChatGPT Service Identity
| 属性 | 定义 |
|---|---|
| `principal_type` | `chatgpt`；`principal_id` 由服务端生成且稳定唯一 |
| 用途 | 创建任务、查询自己任务、读结果、下载自己 Artifact、取消自己任务 |
| 数据范围 | 仅 `owner_principal_id = 当前 principal_id` 的任务 |
| 禁止 | 领取、回传、管理 Provider、查全局审计、调用 ADMIN API |

| Scope | 含义 | 典型接口 |
|---|---|---|
| `tasks:create` | 创建属于自己的任务 | `POST /chatgpt/v1/tasks` |
| `tasks:read-own` | 读自己任务、事件、结果、Artifact 列表 | `GET /chatgpt/v1/tasks/{task_id}` 等 |
| `tasks:cancel-own` | 取消自己有权取消的任务 | `POST /chatgpt/v1/tasks/{task_id}/cancel` |
| `artifacts:read-own` | 下载自己任务的 Artifact | `GET /chatgpt/v1/artifacts/{artifact_id}/download` |

明确不授予：`tasks:claim`、`tasks:execute`、`artifacts:write`、`agents:write`、`providers:write`、`audit:read-global`、`identities:revoke`、`system:config-write`。

### 3.2 Muse Service Identity
| 属性 | 定义 |
|---|---|
| `principal_type` | `muse`；多个 Muse 实例应使用不同 `principal_id` 以便审计与撤销 |
| 用途 | 领取授权任务、ack、续租、报进度、回传结果、上传 Artifact、释放任务 |
| 数据范围 | 仅可领取池任务与当前有效租约任务 |
| 禁止 | 读任意用户任务、管理 Provider、调用 ADMIN API、改他人租约 |

| Scope | 含义 | 典型接口 |
|---|---|---|
| `tasks:claim` | 从授权池领取并 ack | `POST /muse/v1/tasks/claim`、`POST /muse/v1/tasks/{task_id}/ack` |
| `tasks:execute` | 续租、进度、结果、释放、失败报告 | `renew` / `progress` / `result` / `release` |
| `artifacts:write` | 向当前租约任务上传 Artifact | `POST /muse/v1/tasks/{task_id}/artifacts` |

明确不授予：`tasks:create`（V1 默认）、`tasks:read-own`、`tasks:cancel-own`、`artifacts:read-own`、`agents:write`、`providers:write`、`audit:read-global`、`identities:revoke`、`system:config-write`。
说明：Muse 读任务内容是领取响应的一部分，不是任意查询权；查看已领取任务详情必须同时满足有效租约；租约过期或被回收后立即失去该任务读写权；不得冒充另一执行者续租或回传。

### 3.3 ADMIN Identity
| 属性 | 定义 |
|---|---|
| `principal_type` | `admin`；凭据与 ChatGPT、Muse 完全分离 |
| 用途 | 系统管理、Agent Registry、Provider、全局审计、身份撤销 |
| 入口 | 独立管理入口，不经 ChatGPT MCP Gateway；Gateway 不代理、不保存 ADMIN Token |

ADMIN 在 AMOS 管理 API 范围内全权，但仍须逐条审计；该全权不延伸到 Shell、Redis 直连、数据库直连——主机与 Redis 运维走带外运维通道，与业务身份分离。

### 3.4 身份数据模型（目标）
| 字段 | 说明 |
|---|---|
| `principal_id` / `principal_type` | 主体稳定 ID 与类型（`chatgpt`/`muse`/`admin`），服务端生成 |
| `service_identity_id` | 凭据所属服务身份 ID |
| `scopes` / `audience` | 已授予 scope 集合；凭据适用受众（如 `amos-hub`） |
| `issued_at` / `expires_at` / `revoked_at` | 签发、过期、撤销时间 |
| `created_at` / `last_used_at` / `credential_version` | 创建、最近成功认证、轮换版本 |

约束：Token 不以明文存储，服务端只存安全哈希或等价校验材料；撤销后立即拒绝；轮换后旧凭据按策略失效；scope 变更记审计；已绑定任务 owner 的 `principal_id` 不得复用给他人。

## 4. 完整权限矩阵
图例：**允许**＝满足 scope 与资源条件后允许；**拒绝**＝返回 `403` 或统一 `404`；**条件允许**＝除 scope 外还须满足 owner、租约、状态等条件。

| # | API / 操作 | ChatGPT | Muse | ADMIN | 服务端强制点 |
|---|---|---|---|---|---|
| 1 | 创建任务 | 允许 | 拒绝 | 允许 | 查 `tasks:create`；owner 由服务端写入当前 principal；请求体 owner/requester 不参与授权 |
| 2 | 查询自己的任务 | 条件允许 | 条件允许 | 允许 | ChatGPT 查 `tasks:read-own` 且 SQL 带 `owner_principal_id = :principal_id`；Muse 仅限当前有效租约任务 |
| 3 | 查询他人任务 | 拒绝 | 拒绝 | 允许 | owner/租约条件不满足统一 `404`；ADMIN 走管理入口并审计 |
| 4 | 领取任务 | 拒绝 | 条件允许 | 条件允许 | 查 `tasks:claim`；领取池按任务类型与能力过滤；行锁内写 lease 与 fencing |
| 5 | ack 确认领取 | 拒绝 | 条件允许 | 条件允许 | 查 `tasks:claim`；校验 `lease_owner = principal_id`、fencing、租约未过期 |
| 6 | 续租 | 拒绝 | 条件允许 | 条件允许 | 查 `tasks:execute`；仅当前 lease_owner；旧 fencing 拒绝；终态拒绝 |
| 7 | 提交进度 | 拒绝 | 条件允许 | 条件允许 | 查 `tasks:execute`；校验租约与 fencing；限长；只写事件不写最终结果 |
| 8 | 回传结果 | 拒绝 | 条件允许 | 条件允许 | 查 `tasks:execute`；校验租约、fencing、状态、result 幂等；事务内写结果与状态 |
| 9 | 上传 Artifact | 拒绝 | 条件允许 | 条件允许 | 查 `artifacts:write`；强制绑定当前租约 task_id；校验类型、大小、SHA256 |
| 10 | 下载自己的 Artifact | 条件允许 | 条件允许 | 允许 | ChatGPT 查 `artifacts:read-own` 且经任务 owner 联表校验；Muse 仅限当前租约任务 Artifact |
| 11 | 下载他人 Artifact | 拒绝 | 拒绝 | 允许 | owner/租约条件不满足统一 `404`，不泄露是否存在 |
| 12 | 取消自己的任务 | 条件允许 | 拒绝 | 允许 | ChatGPT 查 `tasks:cancel-own` 且 owner 成立；再按状态机判可取消性 |
| 13 | 取消他人任务 | 拒绝 | 拒绝 | 允许 | owner 不满足统一 `404`；ADMIN 取消记原因并审计 |
| 14 | 修改 Agent Registry | 拒绝 | 拒绝 | 允许 | 管理路由独立认证；ChatGPT/Muse 无 `agents:write` 返回 `403` |
| 15 | 管理 Provider | 拒绝 | 拒绝 | 允许 | 管理路由独立认证；Provider 凭据永不下发 ChatGPT/Muse |
| 16 | 查询全局 Audit | 拒绝 | 拒绝 | 允许 | 管理路由独立认证；ChatGPT 只能看自己任务事件 |
| 17 | 撤销身份 | 拒绝 | 拒绝 | 允许 | 管理路由独立认证；写 `revoked_at` 并审计；被撤销者不能自恢复 |
| 18 | 修改系统配置 | 拒绝 | 拒绝 | 允许 | 管理路由独立认证；变更审计；Gateway 无此工具 |
| 19 | 直连 Redis | 拒绝 | 拒绝 | 拒绝 | 业务 API 不暴露 Redis；Redis 仅内部服务网络可达 |
| 20 | 执行 Shell | 拒绝 | 拒绝 | 拒绝 | 业务 API 与 MCP 工具均无 Shell；运维走带外通道 |

补充：Muse 创建任务 V1 为拒绝，未来如需子任务必须另授 `tasks:create` 并重审 owner 语义；ChatGPT 读任务事件属 `tasks:read-own` 而非全局审计；Muse 读 payload 只发生在领取成功响应中。

## 5. 服务端强制顺序
每请求按固定顺序校验，任一步失败即终止：
1. **认证**：无凭据/无效/已撤销/audience 不符（统一 amos-hub）返回 `401`；已过期返回 `410 credential_expired`；均不进入 scope 判断。
2. **主体类型**：ChatGPT 路由拒 Muse/ADMIN 凭据冒用，Muse 路由拒 ChatGPT 凭据，管理路由只接受 ADMIN，否则 `403`。
3. **Scope**：缺接口所需 scope 返回 `403`；判断不依赖请求体字段。
4. **资源可见性**：ChatGPT 查询 SQL 必须带 owner 条件；Muse 写入 SQL 必须带 lease_owner 与 fencing 条件；查不到统一 `404`。
5. **状态与租约**：状态冲突 `409`；租约过期未接管 `410 lease_expired`；已被接管旧 fencing `409 stale_fencing_token`；非当前执行者 `404`；终态写入 `409 state_conflict`；幂等同键异内容 `409`。
6. **参数与 Schema**：校验结构、长度、类型，失败 `422`；不得先按未校验参数查资源再补授权。
7. **执行与审计**：事务内完成写入、事件、审计；审计失败策略须在实现规格写死，不得静默丢弃关键审计。

owner 条件必须进入 SQL 而非查出后应用层比较（后者在分页、联表、缓存路径易遗漏）；Artifact 下载必须联表任务校验 owner，不能只查 Artifact 表。目标 SQL 语义示例（非现实现）：
```sql
SELECT * FROM tasks WHERE id = :task_id AND owner_principal_id = :principal_id;
SELECT a.* FROM artifacts a JOIN tasks t ON t.id = a.task_id
WHERE a.id = :artifact_id AND t.owner_principal_id = :principal_id;
UPDATE tasks SET status = :next_status WHERE id = :task_id
  AND lease_owner = :principal_id AND fencing_token = :fencing_token
  AND lease_expires_at > now();
```

## 6. Owner 绑定规则
- **创建时**：从认证上下文取 `principal_id`，服务端写 `owner_principal_id`（可同时写 `owner_principal_type`）；`requester` 只作显示名；客户端 owner/lease/status/fencing 字段一律 `422` 拒绝（additionalProperties:false）；ADMIN 代创建必须显式指定目标 owner 并审计，不得默认写成 ADMIN 再让 ChatGPT 读。
- **读取时**：列表、单任务、事件、结果、Artifact 列表均先带 owner 条件；Artifact 下载经任务 owner 联表；分页/排序/搜索参数不得绕过 owner；缓存键必须含 principal/owner 维度防串读。
- **修改时**：ChatGPT 取消须先满足 owner；ChatGPT/Muse 均不能改 owner、租约、fencing、执行者（Muse 仅租约内改执行字段）；终态 owner 与结果不可被普通主体改写。
- **不可变原则**：owner 创建后默认不可变，唯一例外为第 9 节转交；转交不改历史审计原 owner；转交后原 owner 默认失权；共享读取须单独设计 share 模型，不得复用转交。

## 7. 幂等键隔离规则
现状问题：`idempotency_key` 全局 unique（`app/models.py:94`），不同身份同 key 互相碰撞，碰撞响应可能泄露或返回他人任务。
目标唯一性范围：`(owner_principal_id, idempotency_key)`，即 `principal_id + idempotency_key` 复合唯一。
- 同 principal 同 key 同请求返回原任务；同 key 不同请求体返回 `409`（须存请求摘要判定）。
- 不同 principal 同 key 创建各自独立任务，幂等响应不得泄露对方任务 ID 或状态。
- key 可选；缺失时不去重（每次新建），提供时按 principal_id+key 去重；key 长度与字符集在 Schema 限制；ADMIN 代创建以目标 owner 为幂等范围并记操作者。

| 操作 | 幂等范围 | 说明 |
|---|---|---|
| 创建任务 | `principal_id + idempotency_key` | 防重复创建与跨身份碰撞 |
| 领取任务 | `principal_id + claim_request_id` | 重试返回同一领取结果或明确无任务 |
| 回传结果 | `task_id + execution_id + fencing_token` | 同执行重复回传返回原结果 |
| 上传 Artifact | `task_id + artifact_idempotency_key` | 重复上传不产生重复记录 |
| 取消任务 | `task_id + owner_principal_id` | 终态（含已取消）重复取消统一 `409` |

## 8. Artifact 权限继承规则
- **继承原则**：Artifact 无独立 owner 语义，权限完全继承所属任务 owner；能读任务不自动能下载，仍需 `artifacts:read-own`；脱离任务查询必须回查任务 owner。
- **上传**：仅当前有效租约持有者；强制绑定其租约 `task_id`，不得绑他人或已终态任务（合同明确补传除外）；服务端算 SHA256 并存真实字节或对象引用；限大小、MIME、文件名安全；记录 uploader、execution_id、时间。
- **下载**：ChatGPT 需 `artifacts:read-own` 加任务 owner；Muse 仅当前租约任务 Artifact 且以执行需要为限；ADMIN 走管理入口并审计；签名 URL 须短期且绑定 principal 与 artifact，不得转发长期使用；越权统一 `404`。
- **删除与保留**：ChatGPT/Muse 默认无删除权；删除由 ADMIN 或保留策略执行并审计；任务取消不自动删 Artifact；保留策略不得破坏审计所需元数据。

## 9. 任务转交规则
- **默认禁止**：ChatGPT/Muse 不能转交；改 `requester` 或请求体 owner 不构成转交。
- **允许路径**：仅 ADMIN 经管理入口转交，须指定目标 principal、记录原因、写审计；终态是否可转交合同写死，默认允许只读转交。未来 owner 主动转交须新增独立 scope 与确认流程，不得复用现有 scope。
- **转交后**：新 owner 获得读任务与下载 Artifact 权，原 owner 默认失权；执行中租约不受影响；幂等记录随任务保留；历史事件原 owner 信息保留在审计不对外改写。

## 10. 错误语义
| 场景 | HTTP | 对外说明 |
|---|---|---|
| 无凭据/无效/已撤销/audience 错误 | `401` | 凭据无效，不区分细节 |
| 凭据已过期 | `410 credential_expired` | 提示轮换（CC-01 裁定，2026-12-11） |
| 主体类型不符 / 缺 scope | `403` | 无权访问或执行 |
| 任务/Artifact 不存在或属于他人 | `404` | 资源不存在或不可见（结构完全一致） |
| 状态冲突 / 幂等键冲突 | `409` | 当前状态不允许或请求冲突 |
| 租约过期未接管 / 已被接管旧 fencing | `410 lease_expired` / `409 stale_fencing_token` | 两种不同场景，分别断言 |
| Schema 校验失败 | `422` | 参数校验失败 |
| 限流 / 内部错误 / Hub 不可用 | `429` / `500` / `503` | 不泄露堆栈与内部拓扑 |
错误体不含他人 principal、owner、任务标题；内部审计记真实原因与 correlation_id，对外可返回 correlation_id 便于排障。

## 11. 现状差距表
口径：`PASS` 有直接证据；`PARTIAL` 部分具备；`FAIL` 已验证不符合目标；`NOT STARTED` 未实施；`BLOCKED` 外部条件无法验证。
| # | 目标能力 | 现实现 | 差距 | 状态 |
|---|---|---|---|---|
| 1 | ChatGPT 独立身份 | 无，仅 ADMIN Bearer | 新建 Service Identity 与凭据 | NOT STARTED |
| 2 | Muse 独立身份 | 无，仅 ADMIN Bearer | 新建 Service Identity 与凭据 | NOT STARTED |
| 3 | ADMIN 与业务身份分离 | ADMIN 为唯一身份 | 拆分主体与入口，禁止转发 | FAIL |
| 4 | scope 体系 | 无 | scope 存储、校验、矩阵 | NOT STARTED |
| 5 | audience 校验 | 无 | 认证层校验 | NOT STARTED |
| 6 | 凭据撤销与轮换 | 无独立机制 | 撤销、过期、版本管理 | NOT STARTED |
| 7 | 任务 owner 服务端绑定 | `requester` 普通字段（`app/models.py:87`） | 新增 owner 并由认证上下文写入 | FAIL |
| 8 | 查询 owner 条件 SQL | 无 owner 可查 | 所有读路径带 owner 条件 | NOT STARTED |
| 9 | 幂等 principal+key | 全局 unique（`app/models.py:94`） | 复合唯一、迁移、冲突语义 | FAIL |
| 10 | Artifact owner 继承 | Artifact 无 owner | 联表任务 owner 校验下载 | FAIL |
| 11 | Muse 领取授权 | 无 Muse 外部身份 | 领取 API 与租约授权 | NOT STARTED |
| 12 | 租约字段基础 | lease/fencing 字段存在（`app/models.py:97-99`） | 字段存在不等于外部协议完成 | PARTIAL |
| 13 | 越权统一 404 | 无多主体语义 | 统一不可见响应 | NOT STARTED |
| 14 | 任务转交流程 | 无 | ADMIN 转交与审计 | NOT STARTED |
| 15 | Gateway 无 ADMIN 权限 | Gateway 未建立 | 设计已定，实现未开始 | NOT STARTED |
| 16 | Redis/Shell 不暴露 | 内部机制未对外成合同 | Gateway 工具白名单持续禁止 | PARTIAL |
| 17 | 全局审计隔离 | 无多主体隔离 | principal 维度审计与查询隔离 | NOT STARTED |
| 18 | ChatGPT 平台 MCP 验证 | 未验证 | 需真实工作空间验证 | BLOCKED |

差距结论：当前不满足双向接入身份前提；三主体与 owner 绑定落地前不得把 ADMIN Token 交给任一外部主体；租约字段存在只记 `PARTIAL`；设计完成不等于功能实现。

## 12. 验收要点（权限相关）
1. ChatGPT 创建任务 owner 为其 principal，伪造 `requester` 不改变 owner。
2. ChatGPT 读自己任务成功，读他人任务统一 `404`。
3. 两 ChatGPT 身份同幂等键建两独立任务；同身份重复提交返回同一任务。
4. ChatGPT 下载自己 Artifact 成功，下载他人统一 `404`。
5. Muse 无租约读任务统一 `404`；有效租约内可续租、进度、回传、上传。
6. Muse 租约过期后回传被拒，新执行者结果不被覆盖。
7. ChatGPT 调用领取、回传、ADMIN 接口均被拒；Muse 调用 ADMIN、改 Registry、管 Provider 均被拒。
8. 撤销身份后凭据立即 `401`；错误 audience `401`、错误 scope `403`。
9. Gateway 工具清单无 Shell、Redis、任意 HTTP、ADMIN 代理工具。
10. 允许与拒绝均有审计且不含 Token。

## 13. 决策记录与未决事项
| 决策 | 结论 | 理由 |
|---|---|---|
| 身份数量 | 三主体独立 | 防 ADMIN 权限外溢 |
| Muse 创建任务 | V1 拒绝 | 保持 owner 语义单一 |
| ADMIN 与 Shell/Redis | 分离 | 业务全权不等于主机全权 |
| 越权响应 | 统一 `404` | 防存在性泄露 |
| 幂等范围 | principal + key | 防跨身份碰撞与泄露 |
| Artifact 授权 | 继承任务 owner | 避免双份 owner 不一致 |
| 转交 | 仅 ADMIN 服务端流程 | 防私下转移与审计断裂 |
| owner 写入 | 仅服务端认证上下文 | 防请求体伪造 |

未决：ChatGPT 工作空间自定义 MCP 与写入工具支持为 `BLOCKED` 待真实验证；凭据形态（不透明 Token/JWT/OAuth）在主规格定版，本文只约束权限语义；ADMIN 代创建目标 owner 指定方式、签名 URL 有效期、审计失败是否回滚业务写入，均须实现前写死。未决事项不改变矩阵结论，实现不得以未决为由放宽权限。
