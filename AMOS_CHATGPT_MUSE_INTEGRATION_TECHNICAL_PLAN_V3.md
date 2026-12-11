# AMOS ChatGPT ↔ Muse 双向集成技术规格 V3
> 状态：**设计规格（NOT STARTED 实现）**。本文定义目标架构、身份、协议、合同与实施顺序，
> 不声称任何新接口、Service Identity、MCP Gateway 或双向闭环已经实现或连通。
> 目标交付仓：`yspeng0366/amos-review-deliveries`；前置审查提交：
> `8af3caad077731900e879d634f0bd7d0d903a504`。完成后暂停，等待 ChatGPT 固定 SHA 独立审查。
> 本规格不授权生产部署，不启动 Review Bridge R11，不启动 Agent API / Adapter M2-1B。

## 0. 阅读约定与现状基线
### 0.1 状态标注纪律（全文强制）
| 状态 | 含义 | 证据要求 |
|---|---|---|
| `PASS` | 已验证符合要求 | 固定 commit / 文件路径+行号 / 原始结果 / 可重复步骤，四者齐备 |
| `PARTIAL` | 部分完成，仍有明确缺口 | 写明已完成部分与缺口 |
| `BLOCKED` | 因权限、环境或外部条件无法验证 | 写明阻塞原因、所需证据、提供方 |
| `FAIL` | 已验证不符合要求 | 写明验证方法与原始结果 |
| `NOT STARTED` | 尚未实施或检查 | 不得用设计文本冒充实现 |

禁止等价替换：设计完成 ≠ 功能实现；源码存在 ≠ 生产运行；路由存在 ≠ 端到端连通；
SQLite 通过 ≠ PostgreSQL 通过；人工复制成功 ≠ 自动交接成功；有 ADMIN Token ≠ Service Identity 已实现。
本文所有新设计默认 `NOT STARTED`，外部平台事项默认 `BLOCKED`，除非另附证据。

### 0.2 已验证现状（引用基线，非目标状态）
以下为任务书提供的已验证事实，本文只引用、不扩写为新结论：

- 无公开 AMOS 主仓；生产代码在 VPS `/opt/amos`（I-FIX1，Alembic 005），非 git 目录，主机无 git。
- 6 容器 `api / worker / postgres16 / redis7.4 / minio / caddy` healthy；`/health`、`/ready` 返回 200；
  Hub 仅绑 `127.0.0.1:8080`，经 Caddy 对外。**禁止把 Hub 内部端口直接暴露公网。**
- 现认证仅单一 ADMIN Bearer：`app/auth.py` 的 `require_admin`，用 `secrets.compare_digest` 比较。
  无 ChatGPT / Muse Service Identity（`FAIL` 于本规格目标，属待建项）。
- Task 模型 `app/models.py:78-102`：`requester`（87）、`status`（88）、
  `idempotency_key` 全局 unique（94）、`lease_owner / lease_expires_at / fencing_token`（97-99）；
  **无 owner principal 字段**。
- Artifact 模型 `app/models.py:116-132`：**无 owner 字段**。
- 现有状态机 `app/task_state.py` 含：`draft / validating / planned / approval_required / queued /
  dispatched / running / waiting_user / waiting_external / verifying / unknown / succeeded /
  partial / failed / cancelled / timed_out`。
- 现有路由 `app/api.py` 全为 ADMIN（`/agents /tasks /artifacts /coordinator /audit` 等），
  仅 `/health /ready` 公开。
- 内部 Redis Stream + Consumer Group + 内部 Worker 是 AMOS 内部机制，**不是 Muse 外部 API 合同**。
- ChatGPT 工作空间是否支持自定义 MCP / 写入工具 / Secure MCP Tunnel：**未验证 = BLOCKED**（见 §11.3）。

### 0.3 范围与非目标
范围内：三身份与权限隔离、服务端 owner 绑定、Muse 外部领取/回传协议、ChatGPT 查询协议、
MCP Gateway 工具边界、网络入口选型、租约/幂等/重试/超时/取消、Artifact 授权、
错误合同、可观测性与审计、分阶段实施与回滚、风险清单。

非目标：本轮不改生产 VPS / 数据库 / Redis / 容器 / Caddy / 防火墙 / DNS / 端口 / Token；
不开启付费服务；不把 ADMIN Token 暴露给 ChatGPT 或 Muse；不把生产凭据写入 GitHub；
不以 Mock、Manual Handoff 或普通模型 API 冒充真实闭环。
---
## 1. 最终架构
### 1.1 文本架构图
```text
┌──────────────────────────── 信任域 A：ChatGPT 平台 ────────────────────────────┐
│  ChatGPT（用户工作空间）                                                        │
│    │  MCP 工具调用（amos_*，见 §10）                                             │
└────┼────────────────────────────────────────────────────────────────────────────┘
     │ ① MCP（Secure MCP Tunnel 或公网 HTTPS，见 §11；平台支持 = BLOCKED）
┌────▼──────────────────────── 信任域 B：接入层 ─────────────────────────────────┐
│  MCP Gateway（独立进程/容器，无 ADMIN 权限）                                     │
│    职责：认证转发、scope 预检、工具白名单、参数校验、格式转换、限流、超时、审计关联 │
│    禁止：任意 HTTP / Shell / DB 查询 / ADMIN 代理 / 凭据管理 / 文件系统访问        │
└────┬────────────────────────────────────────────────────────────────────────────┘
     │ ② HTTPS + ChatGPT Service Identity（Bearer，audience=amos-hub，scope 受限）
┌────▼──────────────────────── 信任域 C：AMOS Relay Hub（VPS，127.0.0.1:8080）──┐
│  Caddy（TLS 终止 / 反代；Hub 端口不直出公网）                                    │
│    └─ Hub API（FastAPI）                                                        │
│         ├─ /chatgpt/v1/*   ChatGPT 身份：建任务、查自己任务/结果/Artifact、取消   │
│         ├─ /muse/v1/*      Muse 身份：领取、ack、续租、进度、结果、Artifact、释放 │
│         ├─ /admin/*（现有） ADMIN 身份：Registry、Provider、全局 Audit、身份管理   │
│         ├─ 身份与授权层：principal 解析、scope、owner 绑定、越权统一 404           │
│         ├─ TaskService / 状态机 / 租约与 fencing（PostgreSQL 事务 + 行锁）        │
│         ├─ Artifact 服务：字节存储（MinIO）、SHA256、owner 继承校验               │
│         └─ Audit：append-only，禁记凭据（见 §12）                                 │
│  PostgreSQL 16（权威状态：任务、租约、幂等、身份、审计）                          │
│  Redis 7.4（内部队列/通知；非权威状态，非外部合同）                               │
│  MinIO（Artifact 字节；元数据在 PostgreSQL）                                      │
│  内部 Worker / Coordinator（AMOS 内部执行，与 Muse 外部执行严格区分）            │
└────▲────────────────────────────────────────────────────────────────────────────┘
     │ ③ HTTPS + Muse Service Identity（Bearer，audience=amos-hub，scope 受限）
┌────┴──────────────────────── 信任域 D：Muse 侧 ────────────────────────────────┐
│  Muse 执行端（轮询 claim 或长轮询；执行、进度、结果、Artifact 回传）              │
└─────────────────────────────────────────────────────────────────────────────────┘

数据流（目标闭环，NOT STARTED）：
ChatGPT ──amos_create_task──▶ Gateway ──POST /chatgpt/v1/tasks──▶ Hub（owner=ChatGPT principal）
Muse    ──POST /muse/v1/tasks/claim──▶ Hub（租约+fencing_token）──▶ 执行
Muse    ──progress / artifacts / result──▶ Hub（校验 lease_owner + fencing_token）
ChatGPT ──amos_get_task_result / amos_download_artifact──▶ Gateway ──▶ Hub（owner 校验）
```

### 1.2 组件职责与信任边界
| 组件 | 职责 | 信任级别 | 明确禁止 |
|---|---|---|---|
| ChatGPT | 发起任务、读自己结果 | 不可信调用方（以身份鉴别） | 持有 ADMIN Token；直连 Hub 内部端口；直连 Redis/PG |
| MCP Gateway | 协议转换与接入控制 | 半可信：只持 ChatGPT 身份凭据（或转发终端用户授权，见 §3.4） | 拥有/转发 ADMIN 凭据；任意代理；绕过 scope |
| Caddy | TLS、反代、基础限流 | 边缘 | 把 `127.0.0.1:8080` 改为公网直绑 |
| Hub API | 权威授权与状态机 | 可信核心 | 信任请求体 `requester` 做授权；信任 Gateway 的 scope 结论（须复检） |
| PostgreSQL | 权威状态与并发控制 | 可信核心 | 以 Redis 状态覆盖 PG 终态 |
| Redis | 内部派发/唤醒通知 | 内部 | 作为 Muse 外部合同；作为租约权威 |
| MinIO | Artifact 字节 | 内部 | 公开桶；绕过 Hub 的预签名直链（除非短时效+owner 校验后签发，见 §5.14） |
| Muse 执行端 | 领取并执行授权任务 | 不可信执行者（以租约约束） | 读范围外任务；改他人租约；调用 ADMIN |
| ADMIN | 系统管理 | 最高权限，独立通道 | 与 ChatGPT/Muse 共用 Token；经 Gateway 转发 |

关键原则：**授权结论只在 Hub 产生**。Gateway 的预检是纵深防御，不是授权依据；
Hub 对每个请求重新解析 principal、校验 scope、校验 owner / lease_owner。

### 1.3 内部 Worker 与 Muse 外部执行的区分
现有 Redis Stream（`amos:tasks`）、Consumer Group（`amos-workers`）、内部 Worker、Coordinator
继续服务 AMOS 内部派发。Muse 不加入该 Consumer Group、不直连 Redis、不消费内部消息格式。
Muse 只通过 §5 的 `/muse/v1/*` HTTPS 合同领取与回传。两条执行路径共享同一 Task 表与状态机，
但领取入口、身份、租约命名空间必须可区分：`lease_owner` 记录 principal_id，
内部 Worker 使用保留 principal（如 `principal:internal-worker`，实现时定名），
外部 Muse 使用其 Service Identity 的 principal_id，避免互相覆盖租约。
---
## 2. 三种身份与权限隔离
### 2.1 身份定义
**ChatGPT Service Identity**（`principal_type=chatgpt`）
允许：创建任务；查询自己创建的任务、状态、事件、结果；列出/下载自己任务的 Artifact；
取消自己有权取消的任务。
禁止：读其他身份任务；ADMIN 接口；改 Agent Registry；建/删/禁用 Provider；改账号凭据；
改系统配置；查全局审计；直连 Redis；执行服务器命令。

**Muse Service Identity**（`principal_type=muse`）
允许：领取授权范围内待处理任务；ack；续租；提交进度；回传结果；上传 Artifact；
报告失败；释放/完成自己租约内的任务。
禁止：读执行范围外用户数据；改 Provider 凭据；管理账号；改系统配置；ADMIN 接口；
越权修改其他执行者租约。

**ADMIN Identity**（`principal_type=admin`）
保留现有管理员能力。要求：Token 不与 ChatGPT/Muse 共用；管理接口独立保护；
管理员凭据不得由 Gateway 转发；所有管理员操作记审计。现有单一 ADMIN Bearer
（`app/auth.py require_admin`）在迁移期保留，目标是纳入统一 principal 模型（见 §13 阶段 2），
迁移完成前不得宣称三身份已实现。

### 2.2 权限矩阵（目标，NOT STARTED）
| API / 操作 | ChatGPT | Muse | ADMIN |
|---|---|---|---|
| 创建任务 | 允许（owner=自己） | 拒绝（默认；如需代建另设 scope 并审计） | 允许 |
| 查询自己的任务 | 允许 | 执行范围内（已领取/可领取摘要） | 允许 |
| 查询他人任务 | 拒绝（404 不可见） | 拒绝（404 不可见） | 允许 |
| 领取任务 | 拒绝 | 允许 | 允许 |
| ack / 续租 / 进度 / 释放 | 拒绝 | 仅当前 lease_owner | 允许（强制操作须审计） |
| 回传结果 | 拒绝 | 仅当前 lease_owner + 有效 fencing | 允许 |
| 上传 Artifact | 拒绝 | 仅当前 lease_owner，绑定该任务 | 允许 |
| 下载自己的 Artifact | 允许 | 执行范围内 | 允许 |
| 下载他人 Artifact | 拒绝（404） | 拒绝（404） | 允许 |
| 取消任务 | 仅自己的、非终态 | 拒绝（只能 release / 报失败） | 允许 |
| 修改 Agent Registry | 拒绝 | 拒绝 | 允许 |
| 管理 Provider / 凭据 | 拒绝 | 拒绝 | 允许 |
| 查询全局 Audit | 拒绝 | 拒绝 | 允许 |
| 创建/撤销/轮换身份 | 拒绝 | 拒绝 | 允许 |

调整说明：任务书矩阵中 Muse「创建任务：按需」收紧为默认拒绝。理由：Muse 是执行者，
允许其建任务会模糊 owner 归属与配额责任；确有编排需求时新增 scope `tasks:create`
单独授予并在审计中区分，不默认开放。

### 2.3 Scope 设计
Scope 命名：`<resource>:<action>`，令牌只携带最小集合，Hub 按接口要求逐项校验。

| Scope | 授予对象 | 对应能力 |
|---|---|---|
| `tasks:create` | ChatGPT（ADMIN 隐含全部） | `POST /chatgpt/v1/tasks` |
| `tasks:read-own` | ChatGPT | 查自己任务/事件/结果 |
| `tasks:cancel-own` | ChatGPT | 取消自己任务 |
| `artifacts:read-own` | ChatGPT | 列/下载自己 Artifact |
| `tasks:claim` | Muse | claim / ack |
| `tasks:execute` | Muse | renew / progress / result / release |
| `artifacts:write` | Muse | 上传 Artifact |
| `admin:*` | ADMIN | 现有管理接口、身份管理、全局审计 |

规则：scope 缺失返回 `403`（身份已认证但权限不足）；scope 不得由请求参数提升；
Gateway 工具与 scope 一一对应（§10），Hub 复检。

### 2.4 身份数据模型
新增表 `service_identities`（名称实现时可调整，字段语义不得删减）：

| 字段 | 类型（PG） | 约束 | 说明 |
|---|---|---|---|
| `principal_id` | `uuid` | PK | 全局主体 ID；任务 owner、租约 owner、审计 actor 均引用此值 |
| `principal_type` | `text` | NOT NULL, CHECK in (`chatgpt`,`muse`,`admin`,`internal`) | 主体类别 |
| `service_identity_id` | `uuid` | NOT NULL, UNIQUE | 凭据载体 ID，与 principal 分离以支持一主体多凭据轮换 |
| `display_name` | `text` | NOT NULL | 人读名称，不参与授权 |
| `scopes` | `text[]` | NOT NULL DEFAULT `{}` | 授予 scope 集合 |
| `audience` | `text` | NOT NULL | 预期受众，固定 `amos-hub`；校验不符返回 401 |
| `token_hash` | `bytea`/`text` | NOT NULL | 仅存哈希（§3.3），永不存明文 |
| `credential_version` | `int` | NOT NULL DEFAULT 1 | 轮换递增；旧版本可设宽限期后失效 |
| `issued_at` | `timestamptz` | NOT NULL | 签发时间 |
| `expires_at` | `timestamptz` | NOT NULL | 过期时间；到期返回 410（见 §9） |
| `revoked_at` | `timestamptz` | NULL | 非空即撤销，立即生效 |
| `created_at` | `timestamptz` | NOT NULL DEFAULT now() | 创建时间 |
| `last_used_at` | `timestamptz` | NULL | 最近成功认证时间（异步/节流更新，避免写放大） |
| `created_by` | `uuid` | NULL | 创建者 principal（ADMIN） |

索引与约束：
- `UNIQUE(service_identity_id)`；`INDEX(principal_id)`；`INDEX(principal_type, revoked_at)`。
- 令牌查找键：令牌内嵌 `service_identity_id`（见 §3.2 格式），按主键索引定位后比对哈希，
  不对全表做哈希扫描。`token_hash` 不建唯一索引（哈希碰撞处理靠 ID 定位 + 全量比对）。
- CHECK：`expires_at > issued_at`；`revoked_at IS NULL OR revoked_at >= issued_at`。

任务与 Artifact 侧配套变更（Migration 见 §13 阶段 2）：
- `tasks.owner_principal_id uuid NULL → NOT NULL（回填后）`，FK → `principals(principal_id)`（独立 principals 表，`service_identities.principal_id` FK 引用之，避免一主体多凭据时 FK 指向多行）。
- `tasks` 幂等唯一约束改为 `UNIQUE(owner_principal_id, idempotency_key)`，
  删除现有全局 unique（`app/models.py:94`）。`idempotency_key` 允许 NULL 时，
  PG 中 NULL 互不相等，天然不冲突，符合「无幂等键不去重」语义。
- `artifacts.owner_principal_id` 冗余自所属任务 owner（写入时由服务端复制，禁止客户端指定），
  并保留 `task_id` FK；下载校验同时核对两者一致。
- `tasks.lease_id uuid NULL`、`tasks.claim_count int NOT NULL DEFAULT 0`、
  `tasks.execution_id uuid NULL`（当前执行尝试）、`tasks.deadline_at timestamptz NULL`。
- 历史任务回填：owner 置为保留 principal `legacy-admin` 并标记来源；
  回填前新接口不得对历史任务开放 ChatGPT 查询（owner 不符 → 404）。
---
## 3. 认证方案
### 3.1 方案比较
| 维度 | OAuth 2.0 Client Credentials | 短期 Bearer（自签） | JWT（自包含） | 不透明 Token + 服务端哈希 |
|---|---|---|---|---|
| 撤销 | 依赖 AS 撤销端点/内省 | 需服务端黑名单 | 难：到期前天然有效 | 即时：查表 `revoked_at` |
| 轮换 | AS 托管 | 自行实现 | 密钥轮换 + kid | 版本字段 + 双凭据宽限 |
| Scope/audience | 标准 claims | 自行编码 | claims 内嵌 | 服务端记录，令牌不携带 |
| 泄露面 | client_secret 长期 | 令牌短期 | 令牌含信息、可离线解析 | 令牌无信息、哈希存储 |
| 基础设施 | 需授权服务器（现无） | 无 | 需密钥管理 | 仅 PG 一张表 |
| 与现栈契合 | 低：单机 Hub 引入 AS 过重 | 中 | 中 | 高：延续现有 Bearer 形态 |
| 审计 | 依赖 AS 日志 | 自行 | 自行 | `last_used_at` + 审计表 |

### 3.2 选定方案：不透明 Token + 服务端哈希存储
选定理由：当前只有单 Hub、少量固定 Service Identity（ChatGPT、Muse、ADMIN），
无第三方开发者生态，OAuth AS 的收益（联邦、同意流、标准化发现）用不上，
成本（部署、可用性、密钥托管）却真实存在。不透明令牌撤销即时、scope/audience 在服务端
可随时收紧、令牌本身不泄露结构，且与现有 `require_admin` 的 Bearer 形态平滑迁移。
未来若出现多租户第三方接入，再评估 OAuth 2.0 Client Credentials 作为签发层，
Hub 侧 principal/scope 模型可复用。

令牌格式（明文仅签发时出现一次）：

```text
amos_<principal_type>_<service_identity_id(base32/hex)>_<secret(≥256bit 随机, base64url)>
例：amos_muse_01J..._x9f...（示例为格式示意，非真实凭据）
```

- `secret` 由 CSPRNG 生成 ≥32 字节；服务端只存其哈希。
- 传输：`Authorization: Bearer <token>`，仅 HTTPS；禁止 URL query 携带令牌。
- 有效期建议：ChatGPT / Muse 身份 90 天（配合轮换），ADMIN 沿用现行但纳入同一模型后
  建议 ≤90 天；`expires_at` 到期返回 `410` 提示轮换，不自动续期。

### 3.3 哈希存储：HMAC-SHA256 + pepper（选定）vs Argon2
| 维度 | HMAC-SHA256 + 服务端 pepper | Argon2id |
|---|---|---|
| 适用对象 | 高熵随机令牌（≥256bit） | 低熵口令 |
| 暴力破解 | 令牌熵足够，离线猜测不可行；pepper 不在 DB，拖库不可验 | 慢哈希抗猜，但对高熵令牌无增益 |
| 性能 | 微秒级，每请求可验 | 故意慢（数十 ms），高频 claim/renew 成本明显 |
| 运维 | pepper 经环境注入、轮换需双 pepper 宽限 | 参数调优、内存占用 |

结论：令牌是机器生成的高熵秘密，不是人类口令，选 **HMAC-SHA256(pepper, secret)** 存储，
比较用 `secrets.compare_digest`（延续 `app/auth.py` 现有做法）。
pepper 只存环境/密钥管理，不入 DB、不入 Git；轮换 pepper 时以 `credential_version`
区分并保留旧 pepper 宽限期至全部凭据轮换完成。若未来允许人类自设口令登录，
该路径单独使用 Argon2id，不得与机器令牌混用同一字段语义。

### 3.4 撤销、轮换、过期与泄露恢复
- **撤销**：ADMIN 置 `revoked_at=now()`，下一次请求即 `401`；同时该身份持有中的租约
  不自动转移，待租约过期后由 reclaim 回收（§7），避免撤销瞬间双执行。
- **轮换**：为同一 `principal_id` 新建 `service_identity_id`（`credential_version+1`），
  新旧并行宽限期建议 24h，确认新令牌 `last_used_at` 更新后撤销旧凭据。
  任务 owner 绑 `principal_id` 而非凭据 ID，轮换不影响任务归属。
- **过期**：`now() >= expires_at` 返回 `410 credential_expired`；提前 14 天起
  在响应头 `X-Credential-Expires-At` 提示（不含令牌信息）。
- **泄露恢复流程**：① 立即撤销泄露凭据；② 审计查询该 principal 自 `issued_at` 起的
  全部动作（§12），确认异常任务/下载；③ 签发新凭据并经安全通道交付（不经 Git/聊天明文）；
  ④ 若怀疑 pepper 泄露，轮换 pepper 并强制全部凭据重签；⑤ 复盘写入交付报告，
  状态标注不得把「已轮换」写成「未造成影响」——影响范围以审计证据为准。
- **Gateway 持凭据**：Gateway 只持 ChatGPT 身份凭据（或在平台支持时转发终端授权，
  `BLOCKED` 待平台验证）；Gateway 被攻破的影响面 = ChatGPT 身份 scope，
  不含 ADMIN、不含 Muse 执行权。Gateway 凭据与直连 ChatGPT 凭据应为不同
  `service_identity_id`，可独立撤销。
---
## 4. 服务端所有权绑定与幂等归属
### 4.1 Owner 绑定（强制）
1. 创建任务时，Hub 从认证上下文取 `principal_id`，服务端写入 `tasks.owner_principal_id`。
2. 请求体 `requester` 仅作显示字段保留（兼容 `app/models.py:87`），**不得参与任何授权判断**；
   客户端传入与 principal 不一致的 `requester` 不报错、不生效，审计记录原始值备查。
3. 所有 ChatGPT 查询强制附加 `WHERE owner_principal_id = :principal_id`；
   查不到与无权统一返回 `404`（§9），不泄露存在性。
4. Muse 可见范围 = 可领取任务的最小摘要 + 自己租约内任务全文；
   不得按 owner 枚举任务，不得读取他人任务结果。
5. ADMIN 查询不受 owner 限制，但每次跨 owner 读取记审计。

### 4.2 幂等唯一范围
唯一性范围：`UNIQUE(owner_principal_id, idempotency_key)`。

- 同一身份重复提交相同 `idempotency_key`：返回原任务（`200`，响应标记 `idempotent_replay=true`），
  不新建、不重置状态。若重复提交的 payload 与原任务不一致，仍返回原任务并在响应中
  标记 `payload_mismatch=true`，由调用方决定是否换新键——不静默覆盖。
- 不同身份使用相同 `idempotency_key`：各自创建独立任务，互不可见。
  此条修复现有全局 unique（`app/models.py:94`）的跨身份泄露/冲突问题。
- `idempotency_key` 格式：客户端生成，1–128 字符，建议 UUID；服务端不生成、不猜测。

### 4.3 Artifact 权限继承
- Artifact 创建时服务端复制任务 `owner_principal_id`；客户端不得指定 owner。
- 下载授权 = 请求者为 ADMIN，或请求者 principal = Artifact owner，
  或请求者为该任务当前 lease_owner（Muse 执行范围内）。
- Artifact 与任务 owner 不一致（数据损坏/越权写入）时拒绝下载并记安全审计，返回 `404`。
- 跨任务绑定禁止：上传路径中的 `task_id` 必须与租约任务一致，Artifact 一经绑定不可改绑。

### 4.4 任务转交流程
转交是显式服务端授权流程，不是改请求体字段：
`POST /admin/v1/tasks/{task_id}/transfer`（仅 ADMIN，目标接口 `NOT STARTED`），
参数 `to_principal_id` + `reason`；前置条件：任务非终态且无有效租约（或先强制释放并审计）；
事务内更新 owner、Artifact owner 冗余字段，写审计（原 owner、新 owner、操作者、reason）；
转交后原 owner 立即失去可见性（404），新 owner 获得完整权限；
幂等键唯一范围随 owner 变化，若与新 owner 已有键冲突，转交拒绝 `409` 并说明。
ChatGPT/Muse 身份不得发起转交。
---
## 5. Muse 外部协议与 ChatGPT 协议（API 合同）
### 5.0 通用约定
- Base：Hub 经 Caddy 的 HTTPS 入口；路径前缀 `/chatgpt/v1`、`/muse/v1`、`/admin/v1`（现有 ADMIN 路由迁移期可保留原路径，见 §13）。
- 认证：`Authorization: Bearer <token>`；可选 `X-Correlation-Id`（客户端生成 UUID，服务端回显并贯穿审计；缺省服务端生成）。
- 内容：`Content-Type: application/json; charset=utf-8`（Artifact 上传除外，§5.10）；时间一律 ISO 8601 UTC（`2026-12-11T01:09:04Z`）。
- ID：`task_id / lease_id / execution_id / artifact_id` 为 UUID 字符串，服务端生成，客户端不得自拟。
- 分页：列表接口 `?limit=1..100（默认50）&cursor=<opaque>`，响应 `{items:[], next_cursor:null|string}`。
- 限流：按 principal 计，默认 120 req/min、claim 单独 60 req/min（实现可调，须在响应头给出 `Retry-After` 于 429 时）。
- 超时：单请求服务端处理预算 10s（claim 长轮询除外，§5.6；Artifact 数据面传输按下款例外）；Gateway 侧超时见 §10。
- Artifact 数据面例外（2026-12-11 补充条款生效，方案 Rev5 复审 PASS `87c9058`+用户批准 C2 实施，仅以下两条路径）：`POST /muse/v1/tasks/{task_id}/artifacts`（上传，§5.10）与 `GET /chatgpt/v1/artifacts/{artifact_id}/download`（下载，§5.14）。10s 处理预算只约束 body 接收完成后的 Hub 处理阶段（上传：内容复核、锁等待、存储写入、元数据与审计提交；下载：完整性校验段）。上传 body 接收阶段独立截止 120s，且连续 15s 无字节到达（idle）即中止；下载字节发送阶段截止 120s。两条路径总请求上限均为 150s。超时/断开后服务端不产生半可见元数据：上传删临时 spool 且不落字节/元数据（已写字节清理或按孤儿回收协议处理），下载清理校验 spool；客户端以同一 idempotency_key 重试上传，禁止换键盲重试。反向代理（Caddy）对这两条路径的读/写超时须 ≥150s，其余路径不变。Muse 上传客户端请求超时须 ≥150s。经 MCP Gateway 的下载工具超时与内联上限仍按 §10.2/P0-E，不受本例外扩张。
- 审计：每接口标注审计事件名，字段见 §12；失败请求同样记审计（outcome=denied/error）。
- 错误：统一 error envelope（§9.2）；下表「错误」只列该接口特有项，通用 401/403/429/500/503 全接口适用。

### 5.1 任务状态机（外部视图）
外部状态集合（ChatGPT/Muse 外部 API 唯一集合，共八个）：
`queued / claimed / running / succeeded / partial / failed / cancelled / timed_out`。
现有内部状态 `draft`（及 validating/planned/approval_required）仅属于 AMOS 内部状态机，
不属于 ChatGPT/Muse 外部 API 状态：外部创建直接进入 `queued`，不存在外部 draft 入口，
也不存在外部 draft→queued 转换。映射表为设计，实现时须逐项核对现有转换函数，
不得另造平行状态机：

| 外部状态 | 内部状态（现有） | 终态 |
|---|---|---|
| `queued` | `queued`（及 `validating/planned/approval_required` 对外归一为 `queued` 并在 `status_detail` 给出内部值） | 否 |
| `claimed` | `dispatched`（已领取未 ack/未开始） | 否 |
| `running` | `running`（`waiting_user/waiting_external/verifying` 归一为 `running` + `status_detail`） | 否 |
| `succeeded` | `succeeded` | 是 |
| `partial` | `partial` | 是 |
| `failed` | `failed`（`unknown` 经超时/人工裁定后归入 `failed` 或 `timed_out`，裁定前对外 `running`+`status_detail=unknown`） | 是 |
| `cancelled` | `cancelled` | 是 |
| `timed_out` | `timed_out` | 是 |

合法转换（主体）：（创建）→`queued`（ChatGPT 创建/ADMIN）；`queued→claimed`（Muse claim）；
`claimed→running`（Muse ack）；`claimed→queued`（release/租约过期回收）；
`running→queued`（release/租约过期且未超最大领取次数）；`running→succeeded|partial|failed`
（Muse result）；`queued|claimed|running→cancelled`（owner 取消/ADMIN）；
`claimed|running→timed_out`（deadline 到达，服务端定时裁定）。
非法转换一律 `409 state_conflict`，包括终态→任何状态（终态不可重开，§8.4）、
`queued→succeeded`（未领取直接回结果）、非 lease_owner 驱动的任何执行类转换。
每次转换在同一 PG 事务内写状态 + 事件行（`task_events`）+ 审计，失败整体回滚。

### 5.2 POST /chatgpt/v1/tasks — 创建任务
身份：ChatGPT，scope `tasks:create`。幂等：`idempotency_key`（§4.2）。超时 10s。
审计：`task.create`（含 replay 标记）。

请求字段：

| 字段 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `objective` | string | 是 | 1–4000 字符，任务目标 |
| `payload` | object | 否 | ≤256KB JSON，结构由 `task_type` 约定，服务端只做大小/深度校验 |
| `task_type` | string | 是 | 枚举注册表内值（如 `general`），未知值 422 |
| `required_agents` | string[] | 否 | 能力标签，≤16 项 |
| `idempotency_key` | string | 建议 | 1–128 字符；缺省不去重 |
| `deadline_seconds` | int | 否 | 60–86400，缺省 3600；服务端换算 `deadline_at` |
| `requester` | string | 否 | 显示字段，不参与授权（§4.1） |

```json
// 请求
{"objective":"核查示例仓库的依赖闭包并回传清单","task_type":"general",
 "payload":{"repo":"example/repo"},"required_agents":["code-review"],
 "idempotency_key":"c9d2...-uuid","deadline_seconds":3600}
// 201 响应（幂等重放为 200 且 idempotent_replay=true）
{"task_id":"3f8a...-uuid","status":"queued","owner_principal_id":"<chatgpt-principal>",
 "created_at":"2026-12-11T01:09:04Z","deadline_at":"2026-12-11T02:09:04Z",
 "idempotent_replay":false,"correlation_id":"...-uuid"}
```

错误：`400` 参数格式错；`422` Schema/枚举/超限；`409` 幂等同键不同内容冲突（§4.2）。

### 5.3 GET /chatgpt/v1/tasks/{task_id} — 查询自己任务
身份：ChatGPT，scope `tasks:read-own`。幂等：天然（GET）。审计：`task.read`（仅跨 owner 尝试与 ADMIN 读取强制记；本人正常读可采样，实现须声明）。

响应字段：`task_id, status, status_detail, objective, task_type, required_agents,
created_at, updated_at, deadline_at, claim_count, has_result(bool), artifact_count`。
不返回：lease 细节、fencing_token、其他 principal 信息、内部 payload 中的敏感键（按 task_type 脱敏规则）。

```json
{"task_id":"3f8a...","status":"running","status_detail":"verifying",
 "objective":"核查示例仓库的依赖闭包并回传清单","task_type":"general",
 "required_agents":["code-review"],"created_at":"2026-12-11T01:09:04Z",
 "updated_at":"2026-12-11T01:20:00Z","deadline_at":"2026-12-11T02:09:04Z",
 "claim_count":1,"has_result":false,"artifact_count":0}
```

错误：不存在或非 owner → `404`（统一不可见）。

### 5.4 GET /chatgpt/v1/tasks/{task_id}/events — 任务事件
身份/scope 同 §5.3。分页（§5.0）。事件字段：`event_id, task_id, type, actor_type`（chatgpt/muse/admin/system 安全标签，不暴露其他主体 principal_id）,
created_at, detail(object, 脱敏)`。`type` 枚举：`created/claimed/acked/progress/result/
artifact_uploaded/released/reclaimed/cancel_requested/cancelled/timed_out/failed/transferred`。
progress 内容以事件 `detail.message` 呈现（长度上限 §5.9）。错误：非 owner `404`。

### 5.5 GET /chatgpt/v1/tasks/{task_id}/result — 读取结果
身份/scope 同 §5.3。任务未终态返回 `409 result_not_ready`（含当前 `status`）；
终态返回脱敏结果视图 `{task_id,status,result:{schema_version,status,summary,output,error,artifacts,started_at,completed_at}}`，不含 lease_id/fencing_token/execution_id（P1-08）。错误：非 owner `404`。

### 5.6 POST /muse/v1/tasks/claim — 领取任务
身份：Muse，scope `tasks:claim`。幂等：`claim_request_id`（见下）。超时：长轮询 `wait_seconds` 0–25，缺省 0。
审计：`task.claim`（含空领取 outcome=empty）。

请求字段：

| 字段 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `supported_task_types` | string[] | 是 | 1–32 项，仅领取匹配类型 |
| `capabilities` | string[] | 否 | 能力标签，与 `required_agents` 求交集匹配 |
| `max_tasks` | int | 否 | 1–10，缺省 1 |
| `claim_request_id` | string | 是 | 客户端 UUID；同 ID 重试返回同一批领取结果，不重复占用 |
| `wait_seconds` | int | 否 | 0–25 长轮询 |

响应 `200`（无可领取任务时 `tasks:[]`，不是错误）：

```json
{"tasks":[{"task_id":"3f8a...","objective":"核查示例仓库的依赖闭包并回传清单",
  "payload":{"repo":"example/repo"},"required_agents":["code-review"],
  "deadline_at":"2026-12-11T02:09:04Z","lease_id":"7b1c...-uuid",
  "fencing_token":3,"lease_expires_at":"2026-12-11T01:11:04Z",
  "execution_id":"9e2d...-uuid"}],
 "correlation_id":"...-uuid"}
```

语义：claim 即建立租约并转 `claimed`（§7）；`fencing_token` 单调递增，
后续 ack/renew/progress/result/artifacts/release 必须回传当前值。
错误：`422` 类型为空/超限；`429` 领取过频。

### 5.7 POST /muse/v1/tasks/{task_id}/ack — 确认领取
身份：Muse，scope `tasks:claim`。请求：`{lease_id, fencing_token}`。
校验：任务为 `claimed`、lease_owner=请求者、lease 未过期、fencing 匹配；
通过后转 `running`，记录 `started_at`（首次）。幂等：同 lease 重复 ack 返回 `200` 现状。
响应：`{task_id,status:"running",lease_expires_at}`。错误：租约过期未接管 `410 lease_expired`，已被接管 `409 stale_fencing_token`；
非 lease_owner `404`（不可见）；持有者租约已过期 `410 lease_expired`；fencing 已被新租约取代 `409 stale_fencing_token`。审计：`task.ack`。

### 5.8 POST /muse/v1/tasks/{task_id}/renew — 续租
身份：Muse，scope `tasks:execute`。请求：`{lease_id, fencing_token}`。
仅当前 lease_owner 可续；终态不可续（`409`）；旧 fencing 不可覆盖新租约（`409 stale_fencing_token`）。
响应：`{task_id, lease_id, fencing_token, lease_expires_at}`（新到期 = now + lease_duration，且不超过 `deadline_at`）。
幂等：同 fencing 重复 renew 以最后一次为准（到期只延不缩）。审计：`task.renew`（可采样，失败必记）。

### 5.9 POST /muse/v1/tasks/{task_id}/progress — 提交进度
身份：Muse，scope `tasks:execute`。请求：`{lease_id, fencing_token, message, percent?}`。
`message` 1–2000 字符；`percent` 0–100 可选。服务端拒绝疑似凭据内容（令牌格式正则命中返回 `422`
并记安全审计，不落原文）。progress 只写事件，不改最终结果、不改状态（`claimed` 未 ack 时 progress 返回 `409`，必须先 ack 转 `running`）。
响应 `202 {event_id, created_at}`。限流：同任务 ≥5s 间隔，超频 `429`。审计：`task.progress`。

### 5.10 POST /muse/v1/tasks/{task_id}/artifacts — 上传 Artifact
身份：Muse，scope `artifacts:write`。`multipart/form-data`：`file`（字节）、
`lease_id`、`fencing_token`、`idempotency_key`（必填，范围 `task_id+idempotency_key`）、
`content_type`（声明值，服务端以魔数复核）。
限制：单文件 ≤50MB，零字节文件 `422` 拒绝；MIME 白名单（`text/*, application/json,
application/pdf, image/png, image/jpeg, application/zip` 起步）；文件名服务端净化
（去路径分隔符/控制字符，存储名用 artifact_id，不用原名落盘）。
服务端计算 SHA256 存元数据，字节入 MinIO，元数据与 owner 继承同事务（字节先行、
元数据失败则清理孤儿字节或标记待回收）。响应 `201`：

```json
{"artifact_id":"5a6b...-uuid","task_id":"3f8a...","filename":"report.md",
 "content_type":"text/markdown","size_bytes":12345,"sha256":"<hex>",
 "created_at":"2026-12-11T01:30:00Z"}
```

幂等重放：同 `task_id+idempotency_key` 返回原 Artifact `200`，不重复存字节；
同键不同 SHA256 返回 `409`。错误：超大 `413` payload_too_large；
非法 MIME `415` unsupported_media_type；非 lease_owner `404`；租约过期 `410`。审计：`artifact.upload`。

### 5.11 POST /muse/v1/tasks/{task_id}/result — 回传结果
身份：Muse，scope `tasks:execute`。请求体即 Result Envelope（§6，Envelope 自身已含 `lease_id`）。
校验顺序：身份 → 任务可见性（lease_owner）→ fencing → 状态非终态 → Schema。
通过后事务内写结果、转终态（`succeeded/partial/failed`）、释放租约、写事件+审计。
幂等：同 `execution_id` 重复回传相同结果返回 `200` 原结果（`idempotent_replay=true`）；
同 execution 不同结果 `409`；终态后新 execution 回传 `409 state_conflict`。
过期执行者（fencing 落后）回传 `409 stale_fencing_token`，结果不落库（可记审计摘要，不存 payload）。
响应：`{task_id,status,completed_at,idempotent_replay}`；同内容重放 HTTP 200 且 `idempotent_replay=true` 返回原结果，同 execution_id 不同内容 409 且原结果不变。审计：`task.result`。

### 5.12 POST /muse/v1/tasks/{task_id}/release — 释放任务
身份：Muse，scope `tasks:execute`。请求：`{lease_id, fencing_token, reason?}`。
仅有效租约持有者可释放；释放后任务回 `queued`（`claim_count` 已计数，见 §7 最大领取次数），
租约字段清空，`fencing_token` 保留递增基数不回退。终态 release 返回 `409`。
幂等：已释放后同 lease 重复 release 返回 `200` 现状。审计：`task.release`（含 reason）。

### 5.13 POST /chatgpt/v1/tasks/{task_id}/cancel — 取消任务
身份：ChatGPT，scope `tasks:cancel-own`。请求：`{reason?}`（≤500 字符）。
仅 owner、非终态可取消。queued：立即 `cancelled`，HTTP 200。claimed：立即作废租约、递增 fencing、转 `cancelled`，HTTP 200。running：写 `cancel_requested` 事件与标志，返回 HTTP 202，对外状态仍 `running`，保留有效租约供 Muse 确认停止；Muse 确认后 Hub 转 `cancelled`、作废租约并递增 fencing；超取消宽限期且租约失效时 Hub 强制 `cancelled` 并作废租约。取消确认/强制后旧执行者 progress/result/Artifact 写入全部拒绝（409）。取消与成功结果竞态以先成功提交事务为准，后到 409。终态（含重复取消）统一 `409`。非 owner `404`。审计：`task.cancel`。

### 5.14 Artifact 列表与下载（ChatGPT）
`GET /chatgpt/v1/tasks/{task_id}/artifacts`：scope `artifacts:read-own`，分页；
项字段同 §5.10 响应（不含存储路径/桶名）。非 owner 任务 `404`。

`GET /chatgpt/v1/artifacts/{artifact_id}/download`：scope `artifacts:read-own`；
校验 owner 继承（§4.3）后流式返回字节，头：`Content-Type`（存储值）、
`Content-Disposition: attachment; filename="<净化名>"`、`X-Artifact-Sha256`。
禁止返回 MinIO 内部地址；如改用预签名 URL，须 owner 校验后签发、时效 ≤5 分钟、
单 Artifact 绑定，并在审计记录签发事件。非 owner/不存在统一 `404`。审计：`artifact.download`。

### 5.15 接口总览
| 方法路径 | 身份 | Scope | 成功 | 幂等键 |
|---|---|---|---|---|
| POST `/chatgpt/v1/tasks` | ChatGPT | tasks:create | 201/200 重放 | idempotency_key（owner 范围） |
| GET `/chatgpt/v1/tasks/{id}` | ChatGPT | tasks:read-own | 200 | — |
| GET `/chatgpt/v1/tasks/{id}/events` | ChatGPT | tasks:read-own | 200 | — |
| GET `/chatgpt/v1/tasks/{id}/result` | ChatGPT | tasks:read-own | 200 | — |
| GET `/chatgpt/v1/tasks/{id}/artifacts` | ChatGPT | artifacts:read-own | 200 | — |
| GET `/chatgpt/v1/artifacts/{id}/download` | ChatGPT | artifacts:read-own | 200 | — |
| POST `/chatgpt/v1/tasks/{id}/cancel` | ChatGPT | tasks:cancel-own | 200 | 状态幂等 |
| POST `/muse/v1/tasks/claim` | Muse | tasks:claim | 200 | claim_request_id |
| POST `/muse/v1/tasks/{id}/ack` | Muse | tasks:claim | 200 | lease 幂等 |
| POST `/muse/v1/tasks/{id}/renew` | Muse | tasks:execute | 200 | 只延不缩 |
| POST `/muse/v1/tasks/{id}/progress` | Muse | tasks:execute | 202 | 事件追加（限流） |
| POST `/muse/v1/tasks/{id}/result` | Muse | tasks:execute | 200 | execution_id |
| POST `/muse/v1/tasks/{id}/artifacts` | Muse | artifacts:write | 201/200 重放 | task+idempotency_key |
| POST `/muse/v1/tasks/{id}/release` | Muse | tasks:execute | 200 | 状态幂等 |

JSON Schema 文件（`schemas/chatgpt-api-v1.json` 等）为本节的机器可读对应物，
字段约束以 Schema 为准、语义以本文为准，两者冲突时停工对齐，不得任选其一交付。
---
## 6. Result Envelope 标准
```json
{
  "schema_version": "1.0",
  "task_id": "3f8a...-uuid",
  "execution_id": "9e2d...-uuid",
  "lease_id": "7b1c...-uuid",
  "fencing_token": 3,
  "status": "succeeded",
  "summary": "一句话结论（≤1000 字符）",
  "output": {"任意结构化结果": "≤256KB"},
  "error": null,
  "artifacts": ["5a6b...-artifact-uuid"],
  "started_at": "2026-12-11T01:11:30Z",
  "completed_at": "2026-12-11T01:30:00Z"
}
```

| 字段 | 类型 | 规则 |
|---|---|---|
| `schema_version` | string | 必填，现行 `1.0`；未知大版本 `422` |
| `task_id / execution_id / lease_id` | uuid | 必填，须与租约记录一致 |
| `fencing_token` | int | 必填，须等于当前租约 fencing（§7） |
| `status` | enum | `succeeded / partial / failed` |
| `summary` | string | 必填 1–1000 字符，人读结论 |
| `output` | object/null | `succeeded/partial` 时建议提供；≤256KB；禁含凭据 |
| `error` | object/null | `failed/partial` 必填：`{code, message, retryable(bool)}`，message ≤2000 字符脱敏 |
| `artifacts` | uuid[] | 引用已上传且绑定本任务的 Artifact；引用他人/他任务 Artifact `422` |
| `started_at / completed_at` | datetime | 必填，`completed_at >= started_at`，且不晚于服务端时间 +5min（时钟偏差容忍） |

`partial` 语义：部分目标达成且结果可用，必须同时给 `output` 与 `error` 说明缺口；
不得用 `partial` 掩盖完全失败。结果落库后不可修改；更正须走 ADMIN 审计流程并保留原值。
---
## 7. 租约机制
### 7.1 参数（建议值，实现时固定并写测试）
| 参数 | 建议值 | 说明 |
|---|---|---|
| `lease_duration` | 120s | claim/renew 后租约时长 |
| `renew_interval` | 40s | 执行端续租周期（约为时长的 1/3，容忍两次失败） |
| `reclaim_after` | 租约过期即回收 | claim 时惰性回收 + 服务端扫描兜底（并用） |
| `max_claims` | 5 次 | `claim_count` 达上限仍未终态 → `failed`（error.code=`max_claims_exceeded`） |
| `max_execution` | `deadline_at` 为准 | 到期裁定 `timed_out`（§8.3） |

### 7.2 字段与不变量
任务行租约字段：`lease_owner(principal_id) / lease_id / lease_expires_at / fencing_token /
claim_count / execution_id`（现有 `app/models.py:97-99` 已有三项，余为新增）。
不变量：① 同一任务至多一个有效租约；② `fencing_token` 每次新领取严格递增、永不回退/复用；
③ 终态任务无有效租约；④ 只有 `lease_owner + lease_id + fencing_token` 三者全对
才可 renew/progress/result/artifacts/release。

### 7.3 并发领取（PostgreSQL）
claim 在单个事务内完成，核心查询：

```sql
SELECT id FROM tasks
WHERE status = 'queued'
  AND task_type = ANY(:types)
  AND (deadline_at IS NULL OR deadline_at > now())
ORDER BY created_at
FOR UPDATE SKIP LOCKED
LIMIT :max_tasks;
-- 同事务内 UPDATE：status='claimed', lease_owner=:principal, lease_id=:new_uuid,
-- lease_expires_at=now()+interval '120s', fencing_token=fencing_token+1,
-- claim_count=claim_count+1, execution_id=:new_uuid
```

`SKIP LOCKED` 使多 Muse 并发领取互不阻塞、永不领到同一行；行锁 + 状态条件双重保证
单领取。回收过期租约同样走行锁：`status IN ('claimed','running') AND lease_expires_at < now()`
的任务在 claim 事务前段或独立扫描中转回 `queued`（`claim_count` 不清零）或达上限转 `failed`。

### 7.4 过期执行者防覆盖（fencing）
场景：执行者 A 租约过期 → 任务被 B 重新领取（fencing 递增）→ A 恢复后回传结果。
防线：result/progress/artifacts/renew 的 UPDATE 均带条件
`WHERE id=:task AND lease_owner=:principal AND fencing_token=:token AND status NOT IN (终态)`，
影响行数 0 即拒绝 `409 stale_fencing_token`。A 的迟到写入因此不可能覆盖 B 的租约或结果。
进程崩溃、网络分区同理：崩溃者租约自然过期被回收；分区者恢复后 fencing 已落后，写入被拒。
注意 fencing 只保护 Hub 内状态，不撤销 A 已产生的外部副作用（§8.2）。
---
## 8. 幂等、重试、超时
### 8.1 幂等总表
| 操作 | 幂等键 | 范围 | 重放行为 |
|---|---|---|---|
| 创建任务 | `principal_id + idempotency_key`（请求体内） | ChatGPT principal | 同内容返回原任务 200；同键不同内容 409（§4.2） |
| 领取 | `principal_id + claim_request_id` | Muse principal | 同参数返回同一批领取结果，不新占租约；同 ID 不同参数 409 |
| 回传结果 | `execution_id + fencing_token + 请求内容摘要` | 任务 | 同摘要 200 重放原结果；同 execution 不同内容 409 |
| 上传 Artifact | `task_id + idempotency_key` | 任务 | 同 SHA 返回原 Artifact 200；不同 SHA 409 |
| 取消/释放/ack | 状态本身 | 任务 | 已达目标状态返回 200 现状 |

服务端实现：唯一约束兜底 + 冲突时回读原记录；不得靠「先查后插」无约束实现（并发下必漏）。

### 8.2 外部副作用与 at-least-once
数据库幂等只保证 Hub 记录不重复，**不保证外部 Agent 操作只执行一次**。
租约过期重领意味着同一任务可能被执行两次（at-least-once）。对策：
① 每次领取生成新 `execution_id`，Muse 对外部系统调用时以 `task_id`（稳定）+
操作名构造外部幂等键，使外部系统可去重；② 任务 payload 应声明副作用类别
（只读/可重入/不可重入），不可重入任务 `max_claims` 应设为 1 且超时转人工裁定而非自动重领；
③ 结果回传带 `execution_id`，Hub 只接受当前租约的执行结果，迟到结果仅记审计。
文档与 UI 不得宣称 exactly-once。

### 8.3 重试、退避与超时
- 客户端重试：仅对 `429/500/503` 与网络错误重试，指数退避 1s→2s→4s→…上限 30s + 抖动，
  最多 5 次；`400/401/403/404/409/410/422` 不重试（修正请求或凭据后重发）。
- claim 空结果：退避轮询（1s 起、上限 30s）或长轮询 `wait_seconds`，禁止忙轮询。
- 任务级重试 = 租约回收重领，受 `max_claims=5` 与 `deadline_at` 双限。
- 失败分类：`error.retryable=true`（瞬时故障）允许重领；`false`（参数/权限/目标不存在）
  直接 `failed` 不重领。分类由执行者申报、Hub 记录，不自动改判。
- 最大执行时长：`deadline_at`（创建时定，缺省 1h、上限 24h）；到期服务端裁定
  `timed_out`，租约失效，迟到 result 拒绝 `409`。裁定由定时扫描执行，扫描间隔 ≤30s。

### 8.4 终态不可重开
`succeeded/partial/failed/cancelled/timed_out` 为终态，无任何接口可转出。
需要重做时创建新任务（新 `idempotency_key`），可在 payload 引用原 `task_id` 形成链。
ADMIN 亦不提供「重开」操作；数据订正走审计化的订正流程并保留原值（§6）。
---
## 9. 错误合同
### 9.1 错误码表
| HTTP | code（示例） | 语义 | 客户端动作 |
|---|---|---|---|
| 400 | `bad_request` | 参数格式错误、JSON 解析失败 | 修正后重发 |
| 401 | `invalid_credential` | 无令牌/令牌无效/已撤销/audience 不符 | 检查凭据，不盲重试 |
| 403 | `insufficient_scope` | 已认证但 scope 不足 | 申请授权 |
| 404 | `not_found` | 资源不存在**或不可见**（越权统一此码） | 不重试；不据此推断存在性 |
| 409 | `state_conflict` / `stale_fencing_token` / `result_not_ready` | 状态/租约冲突 | 按 code 分支处理 |
| 410 | `credential_expired` / `lease_expired` | 凭据或租约过期 | 轮换凭据 / 重新 claim |
| 413 | `payload_too_large` | Artifact/请求体超限 | 缩小后重发 |
| 415 | `unsupported_media_type` | Artifact MIME 不在白名单或魔数不符 | 换允许类型重发 |
| 422 | `validation_failed` | Schema/枚举/MIME 校验失败 | 按 `details` 修正 |
| 429 | `rate_limited` | 限流，带 `Retry-After` | 退避重试 |
| 500 | `internal_error` | 服务端未预期错误（不泄露堆栈） | 退避重试并报 correlation_id |
| 503 | `service_unavailable` | PG/Redis/存储暂不可用或维护 | 退避重试 |
| 504 | `gateway_timeout` | Gateway 调 Hub 超时（与 Hub 503 区分，统一 Error Envelope 含 correlation_id） | 以同幂等键重试或复查状态 |

### 9.2 Error Envelope
```json
{"schema_version":"1.0","correlation_id":"...-uuid",
 "error":{"code":"stale_fencing_token","message":"租约已被新的执行者接管",
 "http_status":409,"retryable":false,"details":{"task_id":"3f8a...","status":"running"}}}
```

规则：`message` 人读且脱敏；`details` 只含调用方已有权知晓的信息；
越权场景 `details` 为空且与真实不存在的响应逐字节同构（状态码、code、message 一致），
防存在性探测。500 响应不含堆栈、SQL、路径；细节只进服务端日志并以 correlation_id 关联。
---
## 10. ChatGPT MCP Gateway
### 10.1 定位与边界
Gateway 是协议适配层，不是第二个 Hub：不持有任务状态、不做最终授权、不拥有 ADMIN 权限。
职责：MCP 协议处理、工具白名单、入参 Schema 校验、调用 Hub REST、结果格式转换、
限流、超时、审计关联（透传/生成 correlation_id）。
Hub 对 Gateway 转发的每个请求仍按 ChatGPT principal 全量复检（§1.2）。

### 10.2 工具清单（白名单，全部 NOT STARTED）
| 工具 | 输入 Schema 要点 | 输出 Schema 要点 | 对应 REST | Scope | 超时 |
|---|---|---|---|---|---|
| `amos_create_task` | objective*, task_type*, payload, required_agents, idempotency_key, deadline_seconds | task_id, status, deadline_at | POST `/chatgpt/v1/tasks` | tasks:create | 15s |
| `amos_get_task` | task_id* | §5.3 响应字段 | GET `/chatgpt/v1/tasks/{id}` | tasks:read-own | 10s |
| `amos_get_task_events` | task_id*, limit, cursor | items[], next_cursor | GET `.../events` | tasks:read-own | 10s |
| `amos_get_task_result` | task_id* | Result Envelope 或 not_ready 状态 | GET `.../result` | tasks:read-own | 10s |
| `amos_list_task_artifacts` | task_id*, limit, cursor | items[]（元数据） | GET `.../artifacts` | artifacts:read-own | 10s |
| `amos_download_artifact` | artifact_id* | 文件内容/短时效下载引用 + sha256 + filename | GET `/chatgpt/v1/artifacts/{id}/download` | artifacts:read-own | 30s |
| `amos_cancel_task` | task_id*, reason | task_id, status | POST `.../cancel` | tasks:cancel-own | 10s |

（`*` 为必填。）每工具审计动作：`mcp.tool.<name>`，记录 principal、task/artifact ID、
correlation_id、outcome、耗时；不记录 payload 全文与文件内容。
工具错误映射：Hub error envelope 原样透传 code/message；Gateway 自身超时返回
`gateway_timeout` 并提示以 `amos_get_task` 复查（创建类工具超时后先以同一
idempotency_key 重试，靠 §4.2 去重，禁止换键盲重试造成重复任务）。
`amos_download_artifact` 的大文件策略（内联上限/引用形式）取决于 ChatGPT 平台能力，
`BLOCKED` 待 §11.3 验证后定版；定版前设计上限 10MB 内联，超限返回元数据 + 错误说明。

### 10.3 禁止工具（永不提供）
任意 HTTP 请求工具、任意 Shell/命令工具、任意数据库查询工具、ADMIN API 代理、
Provider/凭据管理工具、任意文件系统访问工具、Redis 操作工具、身份管理工具。
新增工具须走规格变更 + 独立审查，不得以「调试方便」临时开放。
---
## 11. 网络接入方案
### 11.1 方案对比
| 维度 | A. Secure MCP Tunnel | B. 公网 HTTPS MCP Gateway |
|---|---|---|
| 可达性 | 平台侧隧道连入，无需公网入口 | 需公网域名 + TLS，任何人可达登录面 |
| 端口暴露 | Hub/Gateway 不新增公网端口 | 新增 Gateway 公网端口（Hub 仍只绑 127.0.0.1:8080） |
| 认证 | 隧道身份 + Hub Bearer 双层 | 仅应用层 Bearer，须自建防爆破/限流 |
| TLS | 平台托管段 + 内部段 | 自行签发/续期（Caddy 可自动化） |
| 维护成本 | 低，但依赖平台功能可用性 | 中：证书、WAF/限流、日志、升级自担 |
| 工作空间要求 | 需平台支持隧道与自定义 MCP（BLOCKED） | 需平台支持远程 MCP + 写入工具（BLOCKED） |
| 套餐/审批 | 可能需特定套餐或管理员批准（BLOCKED） | 同左，且公网入口可能触发组织安全审查 |
| 审计 | 隧道日志 + Hub 审计拼接 | 全链路自有日志 |
| 撤销 | 断隧道 + 撤销凭据 | 撤销凭据 + 关入口 |
| 故障处理 | 平台侧故障不可控，须有降级（人工中转） | 自有可控，但攻击面常开 |

### 11.2 推荐
**首选 A（Secure MCP Tunnel）**，前提是 §11.3 验证通过：攻击面最小、Hub 与 Gateway
均不新增公网入口、与现有「Hub 仅 127.0.0.1:8080 经 Caddy」姿态一致。
A 不可用时选 B，但 B 的 Gateway 必须独立部署于 Hub 之外（独立容器/主机）、
只持 ChatGPT 身份凭据、强制 TLS + 限流 + 请求体上限，并接受公网扫描与爆破的持续成本。
两方案均**禁止**直接开放 Hub `127.0.0.1:8080`，禁止把 ADMIN 路由挂到 Gateway 入口。

### 11.3 ChatGPT 平台验证清单（全部 BLOCKED）
未获真实验证前逐项标记 `BLOCKED`，不得推测为 PASS。所需证据：工作空间设置截图/导出、
工具注册成功记录、真实调用日志（含 correlation_id 与 Hub 审计对应）。

| # | 待验证项 | 阻塞影响 |
|---|---|---|
| 1 | 当前工作空间是否支持自定义 MCP Server | 决定方案 A/B 是否成立 |
| 2 | 是否允许写入类工具（create/cancel） | 不允许则只能只读查询，闭环不成立 |
| 3 | 支持的认证模式（Bearer/OAuth/隧道身份） | 决定 Gateway 凭据形态（§3.4） |
| 4 | 是否支持 Secure MCP Tunnel | 决定首选方案 A |
| 5 | 是否需要管理员批准、可用套餐 | 决定开通路径与成本（付费须另行批准） |
| 6 | 工具调用超时/响应大小/文件下载限制 | 决定 §10.2 超时与下载策略定版 |
| 7 | 调用频率/并发限制 | 决定限流与轮询策略 |
---
## 12. 可观测性、审计与故障恢复
### 12.1 关联 ID
- `correlation_id`：单次请求链路 ID，客户端可传、Gateway/Hub 透传、响应回显、审计与日志共用。
- `execution_id`：一次领取的执行尝试 ID（§7），串联 claim→progress→result→artifacts。
- `task_id`：任务全生命周期 ID。排障路径：correlation_id 查单请求，task_id 查全程，
  execution_id 查单次尝试。

### 12.2 审计字段与禁记项
每条审计至少：`principal_id, principal_type, action, resource_type, resource_id,
correlation_id, execution_id（适用时）, source_ip（适用时）, outcome(success/denied/error),
failure_reason（脱敏）, created_at`。审计表 append-only，应用账号无 UPDATE/DELETE 权限。
**严禁记录**：Token/密码/API Key/私钥/Cookie、Artifact 文件内容、payload 全文
（只记大小与 SHA256 摘要）、数据库连接串。
保留策略建议：审计 ≥180 天，应用日志 ≥30 天，过期归档后删除并记删除审计；
具体数值实现时按磁盘与合规要求定版并写入运维文档。

### 12.3 故障恢复
| 故障 | 行为与恢复 |
|---|---|
| 任务超时 | 扫描裁定 `timed_out`（§8.3），租约失效，owner 可见终态与原因 |
| Muse 进程崩溃 | 租约过期回收重领（§7.3）；达 max_claims 转 failed |
| 内部 Worker 崩溃 | 沿用现有内部机制恢复；不影响外部租约权威（PG） |
| Redis 不可用 | 外部协议不依赖 Redis 权威状态：claim/result 走 PG 应继续可用；内部派发暂停并告警；恢复后以 PG 状态对账重发内部通知。实现若使外部接口依赖 Redis，须在验收中显式标 PARTIAL |
| PostgreSQL 不可用 | Hub 返回 503，不降级为内存/SQLite 写入；恢复后租约以 PG 记录为准，过期租约统一回收 |
| Artifact 存储（MinIO）故障 | 上传返回 503 且不写元数据；下载 503；元数据与字节不一致时以 SHA256 校验发现并告警，不返回损坏字节 |
| Gateway 故障 | ChatGPT 侧不可用，Hub 与 Muse 侧不受影响；任务继续执行，结果待 Gateway 恢复后读取；降级为人工中转并记录 |
| Hub 进程重启 | 无状态设计：租约/幂等/状态全在 PG，重启后不丢；长轮询连接断开由客户端退避重连 |

健康检查：沿用 `/health`（存活）与 `/ready`（依赖就绪）公开端点；
ready 应覆盖 PG 连通，Redis/MinIO 降级是否影响 ready 须实现时定版并写明。
---
## 13. 分阶段实施计划（本轮不执行任何阶段）
### 阶段 1：源码基线确认
输入：VPS 只读证据、交付仓快照。变更：无生产变更，仅证据文档。
Migration：无。测试：源码依赖闭包与编译/导入检查。
回滚：不适用。验收：生产 SHA/快照对应关系可核实，缺口逐项 BLOCKED。
风险：无 git 基线导致快照与运行代码漂移无法证明——以 SHA256 清单逐文件比对兜底。

### 阶段 2：身份与权限
输入：阶段 1 基线、§2–§4 设计。变更：`principals/service_identities` 表、
`tasks.owner_principal_id`、幂等唯一范围变更、Artifact owner、认证中间件、
ADMIN 纳入 principal 模型。Migration：新增表与列（先可空→回填 legacy owner→加约束），
幂等约束切换须在低峰执行并预检冲突。测试：越权矩阵、令牌撤销/过期/audience/scope。
回滚：保留旧 ADMIN Bearer 路径开关；Migration 提供 downgrade；owner 列回滚不删数据仅停用校验（须审计）。
验收：三身份互不可越权，旧接口行为不回归。风险：历史任务 owner 回填错误导致误授权——回填后抽查 + ChatGPT 身份默认看不到历史任务。

### 阶段 3：Muse Handoff API
输入：阶段 2。变更：`/muse/v1/*`、`/chatgpt/v1/*`、租约/fencing/回收扫描、Result Envelope。
Migration：`lease_id/claim_count/execution_id/deadline_at` 等列（§2.4）。
测试：§5 全接口合同、并发领取（PG）、fencing、幂等重放、超时裁定。
回滚：新路由可整体下线，任务表新增列保留无害；内部 Worker 路径不受影响。
验收：隔离环境端到端闭环（脚本化 Muse 替身）+ PG 并发测试通过。
风险：状态机映射（§5.1）与现有转换函数不一致——实现前逐项对照 `app/task_state.py`。

### 阶段 4：MCP Gateway
输入：阶段 3 合同冻结、§11.3 平台验证结论。变更：Gateway 独立部署、工具白名单、
ChatGPT 身份凭据发放。Migration：无（Gateway 无状态）。
测试：工具 Schema、错误透传、超时/幂等重试、禁止工具不存在性检查。
回滚：停 Gateway 即断 ChatGPT 入口，Hub/Muse 不受影响。
验收：隔离环境 MCP 客户端调用全工具通过。风险：平台限制与假设不符——以 §11.3 证据为准调整。

### 阶段 5：隔离环境集成测试
输入：阶段 2–4。变更：无生产变更。测试：SQLite 快速单元 + PostgreSQL 并发/安全/越权全集；
SQLite 结果不得替代 PG 验收。回滚：不适用。
验收：测试计划逐项有结果，FAIL 项清零或书面豁免。风险：测试环境与生产配置漂移——配置差异清单随报告交付。

### 阶段 6：ChatGPT 平台连通
输入：阶段 5 通过、§11.3 逐项验证。变更：工作空间 MCP 配置（非生产 Hub 变更）。
测试：真实 ChatGPT 建任务→Muse 执行→结果/Artifact 回读全闭环，保留 correlation_id 证据链。
回滚：移除工作空间 MCP 配置。验收：真实闭环至少成功 3 次（含 1 次 Artifact 下载、1 次取消）。
风险：平台写入权限/套餐限制——BLOCKED 时停在此阶段，不绕行公网暴露 Hub。

### 阶段 7：生产部署审批
输入：阶段 1–6 证据包、固定 SHA、回滚演练记录。变更：另行提交部署任务，独立审批。
本规格不预授权部署。验收：审批人确认 §14 检查单全项。风险：见 §15。
---
## 14. 部署前检查与回滚方案
部署前检查（阶段 7 执行，本轮仅定义）：
- [ ] 固定 commit SHA 与交付快照 SHA256 一致，依赖闭包完整
- [ ] Migration 在 PG 副本演练：升级、回填、约束切换、downgrade 均成功
- [ ] 备份：PG 全量备份 + MinIO 清单，恢复演练有记录
- [ ] 三身份凭据经安全通道发放，ADMIN 未进入 Gateway/ChatGPT/Muse 配置
- [ ] Hub 仍仅绑 127.0.0.1:8080，Caddy 配置 diff 经审查，新增入口仅 Gateway
- [ ] 限流、请求体上限、Artifact 大小/MIME 白名单生效
- [ ] 审计写入与禁记项抽查（日志/审计中无令牌原文）
- [ ] 越权与并发测试报告附固定 SHA，FAIL=0
- [ ] 回滚演练完成且计时，值班与通知路径明确

回滚方案：应用回滚 = 切回上一镜像/代码快照（新路由下线，旧 ADMIN 路径恢复）；
数据回滚 = Migration downgrade（新增列/表可保留停用，避免删数据回滚）；
凭据回滚 = 撤销新身份凭据，ADMIN 旧路径在迁移期保留至阶段 7 后观察期结束；
入口回滚 = 停 Gateway / 断隧道。回滚触发条件：越权缺陷、数据损坏、ready 持续失败、
审计中断。回滚后任务状态以 PG 为准对账，`claimed/running` 任务租约过期自然回收，
不手工改状态（确需人工裁定走 ADMIN 审计流程）。
---
## 15. 风险清单
| # | 风险 | 影响 | 缓解（设计） | 残余状态 |
|---|---|---|---|---|
| 1 | ChatGPT 平台不支持自定义 MCP/写入 | 闭环不成立 | §11.3 先验证再实施 Gateway | BLOCKED |
| 2 | Gateway 凭据泄露 | 冒充 ChatGPT 建/读任务 | 最小 scope、独立凭据可撤销、限流、审计告警 | NOT STARTED |
| 3 | Muse 凭据泄露 | 冒领任务、伪造结果 | scope 受限、fencing、结果审计、快速撤销 | NOT STARTED |
| 4 | at-least-once 重复执行副作用 | 外部系统重复操作 | execution_id、外部幂等键、不可重入任务限次（§8.2） | 设计已覆盖 |
| 5 | owner 回填/迁移错误 | 越权可见或任务丢失 | legacy owner 隔离、抽查、约束后置 | NOT STARTED |
| 6 | 幂等约束切换冲突 | Migration 失败 | 预检重复键、低峰执行、downgrade 演练 | NOT STARTED |
| 7 | 公网 Gateway 被扫描爆破 | 凭据猜测、资源耗尽 | 首选隧道；B 方案限流+高熵令牌+告警 | BLOCKED（选型待验证） |
| 8 | Artifact 恶意文件 | 存储/下载侧风险 | MIME 白名单、大小上限、净化文件名、不执行内容 | NOT STARTED |
| 9 | 状态机映射错误 | 任务卡死或非法终态 | §5.1 映射逐项对照现有状态机 + 转换测试 | NOT STARTED |
| 10 | 审计记录敏感信息 | 二次泄露 | 禁记清单 + 抽查 + 凭据格式拦截 | NOT STARTED |
| 11 | 把设计当实现对外宣称 | 错误决策 | §0.1 状态纪律、固定 SHA 审查 | 持续 |
| 12 | Redis 误作权威状态 | 故障时状态不一致 | PG 权威、Redis 仅通知（§12.3） | 设计已覆盖 |
---
## 16. 验收判据与交付状态
进入实现阶段（阶段 2 起）的前置判据：生产源码与快照对应可核实；依赖闭包完整；
三身份边界、owner 绑定、Artifact 继承、领取/回传合同、lease/fencing、幂等重试、
Gateway 工具边界、网络方案、PG 并发测试设计、越权测试覆盖、回滚方案均已成文（本文）；
未验证事项未标 PASS。仍 BLOCKED 的事项（§11.3 平台验证、生产证据细节）
须在交付报告中列明所需证据、提供方与对实施顺序的影响：
平台 BLOCKED 不阻塞阶段 1–3、5 的隔离环境工作，阻塞阶段 4 定版与阶段 6。

本文交付状态：规格设计 `PARTIAL`（待 ChatGPT 固定 SHA 独立审查）；
全部新功能实现 `NOT STARTED`；ChatGPT 平台连通 `BLOCKED`；生产环境未做任何变更。
完成审查前暂停，不部署、不启动 R11、不启动 M2-1B。

## 附录 A. 术语
| 术语 | 含义 |
|---|---|
| Principal | 安全主体（ChatGPT/Muse/ADMIN/内部），以 principal_id 标识 |
| Service Identity | principal 的凭据载体，可轮换，归属不变 |
| Owner | 任务所属 principal，服务端绑定，授权依据 |
| Lease / Fencing | 执行租约与单调递增防覆盖令牌（§7） |
| Result Envelope | Muse 回传结果的标准结构（§6） |
| MCP Gateway | ChatGPT 工具调用到 Hub REST 的适配层（§10） |

## 附录 B. 与配套交付文件的关系
本文为 V3 主规格；证据、权限矩阵、状态机、测试计划、JSON Schema 与源码快照
为配套文件（清单见任务书工作包 J）。配套文件与本文冲突时，以审查结论修订后
的固定 SHA 版本为准，冲突未决期间相关结论标 `PARTIAL`，不得择优引用。
