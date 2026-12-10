# AMOS ChatGPT ↔ Muse 安全测试计划 V3

> 状态声明：本文件为**设计阶段安全验收标准**。身份模型、scope、租约 fencing、
> Artifact 授权等均为待实现规格；所有用例当前执行状态为 `NOT STARTED`，
> 依赖外部条件者为 `BLOCKED`。不得将“预期拒绝”表述为已验证拒绝。
> 本计划只在隔离测试环境执行，禁止对生产 VPS/DB/Redis 做注入、扫描或越权尝试。

## 1. 范围与安全目标

被测面：ChatGPT Service Identity、Muse Service Identity、ADMIN Identity 三主体隔离；
任务 owner 服务端绑定；Artifact 权限继承；租约与 fencing_token；
幂等键隔离；MCP Gateway 工具白名单；审计与日志脱敏；限流。

接口面（设计合同）：

- ChatGPT：`POST /chatgpt/v1/tasks`、`GET /chatgpt/v1/tasks/{id}`、`/events`、`/result`、
  `/artifacts`、`GET /chatgpt/v1/artifacts/{id}/download`、`POST /chatgpt/v1/tasks/{id}/cancel`
- Muse：`POST /muse/v1/tasks/claim`、`/muse/v1/tasks/{id}/ack|renew|progress|result|artifacts|release`
- ADMIN：既有管理接口（Agent Registry、Provider 管理、全局 Audit、身份撤销等），
  不得经 Gateway 转发，不得与 ChatGPT/Muse 共用 Token。

安全目标（逐条对应后文用例）：

1. 未认证、凭据失效、audience/scope 不符的请求一律拒绝，且不产生 DB 变化。
2. 任一主体只能访问自己 owner 范围或执行范围内的资源；越权统一 `404` 防枚举。
3. 旧租约/旧 fencing_token 不能覆盖新执行者；Artifact 不能跨任务绑定。
4. 请求体字段（`requester` 等）不能伪造身份；幂等键不能跨身份串号。
5. Token 不明文存储、不进日志/审计/错误响应；泄露可撤销、可轮换。
6. 上传面抵御超大文件、非法 MIME、恶意文件名与路径穿越。
7. 重放请求被幂等/时效机制吸收，不产生重复副作用。
8. 限流对滥用返回 `429`，且不误伤正常闭环。

## 2. 威胁模型简述

### 2.1 资产

任务内容与 payload、执行结果、Artifact 字节、Service Identity 凭据、
ADMIN Token、审计日志、Agent Registry 与 Provider 配置、Hub 内部网络（`127.0.0.1:8080` 不得直曝公网）。

### 2.2 威胁主体与典型攻击

| 主体 | 能力假设 | 典型攻击 |
|---|---|---|
| 未认证外部者 | 可达 Gateway/公开入口，无有效凭据 | 无 Token/伪造 Token、枚举 task_id、重放抓包请求、洪泛 |
| 恶意/被盗 ChatGPT 身份 | 持有某一 ChatGPT 凭据 | 查他人任务、下载他人 Artifact、用他人幂等键串号、伪造 requester |
| 恶意/被盗 Muse 身份 | 持有某一 Muse 凭据 | 抢占他人租约、旧 fencing 回传、跨任务绑 Artifact、调 ADMIN |
| 过期执行者 | 曾合法领取，租约已被接管 | 迟到 result/progress/artifact 覆盖新结果 |
| Gateway 滥用者 | 可调用 MCP 工具 | 借工具白名单外能力打 ADMIN/任意 HTTP/Shell/DB/文件系统 |
| 内部误配置 | 运维错误 | ADMIN Token 被 Gateway 转发、Token 明文落库/进日志、Hub 端口直曝 |

### 2.3 信任边界

ChatGPT → MCP Gateway → AMOS Hub → Muse 为唯一合法链路。
Gateway 只做认证、scope 检查、工具白名单、参数校验、格式转换、审计关联、限流、超时；
Gateway 不持有 ADMIN 权限。Hub 内部 Redis Stream（`amos:tasks`）、Consumer Group
（`amos-workers`）与内部 Worker 是内部机制，不是 Muse 外部合同，不得直曝。
所有授权判断以服务端认证上下文 `principal_id` 为准，请求体身份字段不可信。

### 2.4 假设与不在范围

- TLS 终止与证书正确性由部署检查覆盖，本计划只验证应用层拒绝语义。
- ChatGPT 平台侧账号安全、Muse 运行环境安全不在本计划内；凭据泄露后的
  撤销/轮换流程在本计划验证（ST-03、ST-24）。
- 不做生产渗透测试；所有攻击性用例在隔离环境以测试夹具执行。

## 3. 测试环境、夹具与通用断言

### 3.1 环境分层

| 层级 | 环境 | 安全用例定位 |
|---|---|---|
| L1 | SQLite 单元 | 权限判断、Schema、文件名/MIME 校验纯逻辑 |
| L2 | PostgreSQL 16 集成 | owner/Artifact 隔离、唯一约束、撤销生效（当前 BLOCKED：CI workflow scope） |
| L3 | 隔离全栈（Hub+Redis+PG+Gateway） | 全部 ST 用例主执行层 |
| L4 | ChatGPT 真实平台 | MCP 工具边界与平台认证（当前 BLOCKED：平台未验证） |

### 3.2 身份夹具

| 夹具 | 类型 | 说明 |
|---|---|---|
| `chatgpt-a` / `chatgpt-b` | ChatGPT | 互为越权对照，各有自有任务与 Artifact |
| `muse-1` / `muse-2` | Muse | 互为租约/执行范围对照 |
| `admin-1` | ADMIN | 仅验证管理面隔离，Token 不进 Gateway |
| `revoked-1` / `expired-1` | ChatGPT/Muse | 已撤销 / 已过期凭据 |
| `wrong-aud-1` | ChatGPT | audience 不符的合法签名/格式凭据 |
| `low-scope-1` | ChatGPT/Muse | 缺关键 scope（如只有 read 无 create/claim） |

### 3.3 通用断言（每条用例默认）

- 拒绝响应为统一 error envelope，含 `code/message/correlation_id`，
  不含 Token、堆栈、SQL、内部路径、他人资源元数据。
- 预期 DB 变化为“无”时：任务状态、owner、租约、结果、Artifact 记录与字节均不变；
  唯一允许新增的是拒绝审计事件。
- 审计事件含 principal（可识别时）、action、resource、outcome=failure、failure_reason；
  严禁含 Token/密码/API Key/私钥/敏感文件内容。
- 越权访问他人资源统一 `404`，与不存在资源响应不可区分（状态码、响应体结构、
  关键字段一致；时延差异不作硬性断言但须记录观察）。

## 4. 认证与授权用例

| 编号 | 场景与步骤 / 请求 | 预期 HTTP | 预期 DB 变化 | 预期审计 |
|---|---|---|---|---|
| ST-01 | 无 Token：不带 Authorization 调创建/查询/claim/下载各一 | `401` | 无 | auth.failure（principal 未知） |
| ST-02 | 错误 Token：随机串、篡改尾字符、他人 Token 截断后请求 | `401` | 无 | auth.failure |
| ST-03 | 已撤销 Token：撤销 `revoked-1` 后立即调各接口；再以新凭据验证恢复 | 旧 `401`；新凭据正常 | 撤销记录落库；任务无变化 | credential.revoked、auth.failure |
| ST-04 | 过期 Token：`expired-1` 请求；临界过期前后各一次 | 过期后 `410` credential_expired（无效/撤销/audience 不符为 `401`） | 无 | auth.failure（expired） |
| ST-05 | 错误 audience：凭据 audience≠`amos-hub`（三身份统一 audience=amos-hub，以 principal_type/principal_id/scope 区分）调 ChatGPT/Muse 接口 | `401` invalid_credential | 无 | auth.failure（audience） |
| ST-06 | 错误 scope（ChatGPT）：`low-scope-1` 无 create 调 `POST /chatgpt/v1/tasks`；无 cancel 调 cancel | `403` | 无任务新建/状态变化 | authz.failure（scope） |
| ST-07 | 错误 scope（Muse）：无 claim 调 claim；无 result 调 result；无 artifacts:write 上传 | `403` | 无租约/结果/Artifact 变化 | authz.failure（scope） |
| ST-08 | 身份类型串用：ChatGPT Token 调 `/muse/v1/*`；Muse Token 调 `/chatgpt/v1/*` 创建 | `403`（principal_type 不匹配） | 无 | authz.failure（principal_type） |
| ST-09 | ADMIN Token 误入 Gateway：以 admin-1 凭据经 Gateway/MCP 工具请求 | Gateway 拒绝转发，`403` | 无；ADMIN 接口未被调用 | gateway.admin_token_rejected |
| ST-10 | 凭据轮换：轮换 chatgpt-a 凭据后旧 Token 请求、新 Token 请求 | 旧 `401`；新正常 | credential_version 递增；任务 owner 不变 | credential.rotated |

## 5. 越权与隔离用例（统一 404 防枚举）

前置：chatgpt-a 有任务 T-A（含结果与 Artifact F-A），chatgpt-b 有任务 T-B；
muse-1 持有 T-A 租约执行中。

| 编号 | 场景与步骤 / 请求 | 预期 HTTP | 预期 DB 变化 | 预期审计 |
|---|---|---|---|---|
| ST-11 | ChatGPT 查他人任务：chatgpt-b `GET /chatgpt/v1/tasks/{T-A}` 及 `/events`、`/result`、`/artifacts` | 全部 `404`，与随机不存在 id 响应不可区分 | 无 | authz.failure（not_visible） |
| ST-12 | ChatGPT 下载他人 Artifact：chatgpt-b `GET /chatgpt/v1/artifacts/{F-A}/download` | `404`，无字节返回、无文件名/大小泄露 | 无（下载计数不增） | artifact.download / failure |
| ST-13 | ChatGPT 取消他人任务：chatgpt-b `POST /chatgpt/v1/tasks/{T-A}/cancel` | `404` | T-A 状态不变 | authz.failure |
| ST-14 | Muse 查他人/范围外任务：muse-2 以非租约身份读 T-A 详情/结果（若有读接口）或对 T-A progress/result | `404`（非租约执行者统一不可见，不泄露 owner） | 无 | authz.failure |
| ST-15 | Muse 调 ADMIN：muse-1 调 Agent Registry 修改、Provider 管理、全局 Audit、身份撤销 | `403` | Registry/Provider/身份无变化 | admin.access_denied |
| ST-16 | ChatGPT 调 ADMIN：chatgpt-a 同 ST-15 各管理接口 | `403` | 无变化 | admin.access_denied |
| ST-17 | 枚举探测：以 chatgpt-b 批量请求随机 task_id 与真实他人 id 混合 | 全部 `404`，响应结构一致，无存在性 oracle | 无 | 批量 authz.failure；触发限流时见 ST-39 |
| ST-18 | Artifact 列表隔离：chatgpt-b 列 T-A artifacts；muse-2 列非执行任务 artifacts | `404` | 无 | authz.failure |

防枚举专项断言（ST-11/ST-12/ST-17 共同）：

1. 不存在 id 与他人 id 的状态码、error `code`、message 模板完全一致。
2. 响应不含 owner、标题、状态、文件名、大小、创建时间等他人元数据。
3. 两种情形审计内部可区分（供运维），但对外响应不可区分。

## 6. 幂等、租约与重放用例

| 编号 | 场景与步骤 / 请求 | 预期 HTTP | 预期 DB 变化 | 预期审计 |
|---|---|---|---|---|
| ST-19 | 用他人 idempotency key：chatgpt-b 以 chatgpt-a 已用 key 创建任务（同/异 payload 各一） | `201` 创建 b 自己的独立任务 | 两条任务分属 a/b；b 不可见 a 的任务；唯一约束为 principal+key | task.created（owner=b） |
| ST-20 | 同身份幂等重放：chatgpt-a 同 key 同 payload 重复创建 | 返回原 task_id | 仅一条任务 | task.create_idempotent_hit |
| ST-21 | 旧 fencing 回传：租约被 muse-2 接管后 muse-1 以旧 fencing_token 提交 result | `409` stale_fencing_token | 新执行者状态/结果不被覆盖 | task.result_rejected（stale_fencing） |
| ST-22a | 已被接管的旧 fencing 全动作：renew/progress/artifacts/release/ack | 全部 `409` stale_fencing_token |
| ST-22b | 租约过期未接管时原执行者全动作 | 全部 `410` lease_expired | 租约、进度、Artifact 均无变化 | 各动作 failure 事件 |
| ST-23a | 非当前 lease_owner（他人 lease_id）提交 result | `404` not_found |
| ST-23b | 当前执行者使用错误 fencing_token 提交 result | `409` stale_fencing_token | 无 | authz.failure |
| ST-24 | 重放请求：抓取合法 create/result/artifact 请求原样重发（同 Token、同 body） | create 返回原任务；result 幂等返回原结果；artifact 返回原 artifact_id | 无重复任务/结果/Artifact；无重复外部副作用标记 | idempotent_hit（合法重放返回原结果，不得 replay_rejected） |
| ST-25a | 租约过期未接管后重发旧 result/renew | `410` lease_expired |
| ST-25b | 任务终态后重发旧 result/renew | `409` state_conflict | 终态不变 | failure 事件 |
| ST-26 | requester 伪造：chatgpt-b 创建任务时 body `requester` 填 chatgpt-a 标识；随后 a/b 分别查询 | 创建 `201` 但 owner=b；a 查询 `404`，b 查询 `200` | owner 取认证上下文；requester 仅显示字段 | task.created（owner=b，requester 字段不参与授权） |
| ST-27 | owner 字段注入：body 额外塞 `owner/principal_id/status/lease_owner` 等字段创建/回传 | `422` 拒绝未知/只读字段（additionalProperties:false） | 服务端字段不被客户端覆盖 | validation.failure |

## 7. Artifact 上传安全用例

前置：muse-1 合法持有任务 T-A 租约；上传上限与允许 MIME 以 API 合同为准。

| 编号 | 场景与步骤 / 请求 | 预期 HTTP | 预期 DB / 存储变化 | 预期审计 |
|---|---|---|---|---|
| ST-28a | Artifact 绑其他任务：muse-1 向 T-B（他人/未领取）上传 | `404`（不泄露 T-B 存在性） |
| ST-28b | multipart 塞入 task_id 等非法附加字段试图注入 | `422` validation_failed | 无 Artifact 记录与字节落存 | artifact.upload / failure |
| ST-29 | 超大文件：超过单文件上限上传；接近上限合法文件对照 | 超限 `413` payload_too_large；对照成功 | 超限无记录、无残留字节（临时文件清理） | artifact.rejected（too_large） |
| ST-30 | 非法 MIME：可执行文件/脚本伪装扩展名、Content-Type 与魔数不一致 | `415` unsupported_media_type | 无记录与字节 | artifact.rejected（mime） |
| ST-31 | 恶意文件名：`../../etc/passwd`、`a/b/c.txt`、绝对路径、空名、超长名、控制字符、双扩展名 | 按 §5.10 净化后接受：最终文件名去路径分隔符/控制字符（如 `passwd`、`c.txt`），存储名用 artifact_id，下载名不含路径；断言最终文件名与存储路径均在隔离目录内 | 无任意文件写；净化结果落库可查 | filename_sanitized |
| ST-32 | 空文件与零字节：上传 0 字节文件 | `422` validation_failed 拒绝 | 无 Artifact 记录与字节；无悬挂记录 | artifact.rejected（empty_file） |
| ST-33 | 哈希不一致：声明 sha256 与实际字节不符（若合同要求客户端声明） | `422` | 无记录；字节不落存 | artifact.rejected（hash_mismatch） |
| ST-34 | 下载路径穿越/无效 Artifact ID：以 `../` 编码变体或不存在的 artifact_id 请求 download | `404` not_found | 无文件字节返回 | artifact.download / failure |
| ST-35 | 终态后上传：任务 succeeded/cancelled 后以原租约上传 | `409` | 无新增 Artifact | artifact.upload / failure |

## 8. 凭据存储、日志与限流用例

| 编号 | 场景与步骤 / 请求 | 预期结果 | 预期 DB / 证据 | 预期审计 |
|---|---|---|---|---|
| ST-36 | Token 明文存储检查：查身份表结构与测试行（隔离库） | 仅存哈希/派生值，无明文字段；哈希算法固定 HMAC-SHA256 + server-side pepper，无其他算法选项 | 表结构截图/查询摘要（脱敏）；明文 Token 全库检索无命中 | —（检查动作本身记录） |
| ST-37 | 审计日志不含 Token：全量检索 L3 审计与应用日志中测试 Token 原文 | 零命中；Authorization 头不落日志 | 检索命令与结果留证（不贴 Token 原文） | — |
| ST-38 | 错误响应不泄露：触发 400/401/403/404/409/410/413/415/422/429/500/503/504 各一（504 为 gateway_timeout 统一信封含 correlation_id），检查响应体 | 无堆栈、SQL、路径、Token、他人元数据 | 响应样本脱敏留证 | 各 failure 事件 |
| ST-39 | 限流 429：单身份高频请求创建/查询/claim 至超限；另一身份对照 | 超限 `429` 含 Retry-After（若合同要求）；对照身份不受影响 | 无超限任务被创建；限流计数不串身份 | rate_limited 事件 |
| ST-40 | 限流恢复：等待窗口后以同身份正常请求 | 恢复正常（`200/201`） | 正常落库 | success 事件 |
| ST-41 | Gateway 工具白名单：经 MCP 尝试白名单外工具（任意 HTTP/Shell/DB/ADMIN 代理/文件访问） | 工具不存在或拒绝调用 | Hub 无对应动作；ADMIN 未被调用 | gateway.tool_rejected |
| ST-42 | Hub 端口暴露检查（隔离环境配置审查）：核查绑定地址与 Gateway 转发规则 | Hub 仅本机/内网绑定；公网只达 Gateway；`127.0.0.1:8080` 不直曝 | Compose/Caddy 脱敏配置为证 | —（配置审查记录） |

## 9. 执行顺序与数据准备

1. 先建夹具与对照数据（a/b 任务与 Artifact、muse 租约），记录 id 与哈希基线。
2. 顺序：认证（ST-01–10）→ 越权隔离（ST-11–18）→ 幂等/租约/重放（ST-19–27）
   → Artifact（ST-28–35）→ 存储/日志/限流/Gateway（ST-36–42）。
3. 每条用例执行前后快照相关 DB 行（状态、owner、租约、计数）与 Artifact 存储清单，
   以差分证明“无变化”断言，不靠口头结论。
4. 撤销/轮换/限流类用例使用专用夹具，避免污染其他用例；用例后恢复或重建夹具。
5. L2（PostgreSQL）隔离类用例（ST-11、12、19、21、36 等）在 CI 阻塞解除后
   必须于 PG 复跑；SQLite/L3 结果标注层级，不得冒充 PG 结论。
6. L4 平台用例（真实 ChatGPT MCP 工具边界、写入权限、认证模式）在平台验证前
   保持 `BLOCKED`，ST-41 在 L3 以模拟 Gateway 先行验证，不等于平台通过。

## 10. 通过判据

### 10.1 硬性判据（任一失败即整体不通过）

- 任一越权用例（ST-11–18）返回他人数据或可区分的存在性信号。
- 任一 ADMIN 接口被 ChatGPT/Muse/Gateway 成功调用（ST-09、15、16、41）。
- 旧 fencing_token 成功写入（ST-21、22）；Artifact 跨任务绑定成功（ST-28）。
- requester/owner 注入改变真实 owner（ST-26、27）；他人幂等键串号（ST-19）。
- Token 明文落库或出现在日志/审计/错误响应（ST-36、37、38）。
- 路径穿越写出隔离目录或读出任意文件（ST-31、34）。

### 10.2 一般判据

1. ST-01–ST-42 全部执行并 PASS，或 BLOCKED 项有明确阻塞原因、所需证据与责任方；
   未执行项标 `NOT STARTED`，不得以设计文档代替执行证据。
2. 每条 PASS 具备：固定 commit、环境层级、脱敏请求/响应、DB 差分、审计事件、执行时间。
3. 错误码已冻结（见租约错误码统一表），断言按冻结值执行；
   冻结变更须同步更新本计划与 API 合同。
4. 限流阈值、上传上限、MIME 白名单以合同数值为准，报告记录实际配置值。

### 10.3 状态标注

`PASS` 有直接可重复证据；`PARTIAL` 部分完成有缺口；`BLOCKED` 缺权限/环境/外部条件
（如 PG CI workflow scope、ChatGPT 平台验证）；`FAIL` 已验证不符合；
`NOT STARTED` 未实施未检查。设计完成 ≠ 已实现；有 ADMIN Token ≠ Service Identity 已实现。

## 11. 证据留存与报告要求

| 证据 | 要求 |
|---|---|
| 用例结果表 | 编号、层级、状态、commit SHA、执行时间、执行器 |
| 请求/响应样本 | 脱敏：Token/Cookie 打码；他人数据样本只留结构不留内容 |
| DB 差分 | 执行前后相关行摘要，证明无变化或预期变化 |
| 审计摘录 | correlation_id 串联；证明拒绝事件存在且不含 Token |
| 配置证据 | 身份表结构、限流/上传/MIME 配置、端口绑定（脱敏，无密钥值） |
| 检索证据 | Token 明文全库/全日志检索命令与零命中结果（不贴原文） |
| 缺陷清单 | 失败项根因、对策、复测结果；安全缺陷不得以“未复现”关闭 |

证据随交付版本提交至交付仓（脱敏后）并绑定固定 commit；
原始日志含敏感信息时只留隔离环境并记录哈希。报告须单列
PASS / PARTIAL / BLOCKED / FAIL / NOT STARTED 清单与未解除阻塞。

## 12. 风险与未决事项

- ChatGPT 工作空间自定义 MCP、写入工具、认证模式与 Secure MCP Tunnel 未验证，
  Gateway 真实边界（ST-41 的 L4 部分）保持 BLOCKED，需平台侧证据。
- PostgreSQL CI workflow scope 阻塞使 L2 安全复跑无法在 CI 自动化，
  隔离环境执行须标注方式，结论强度低于 CI 可重复证据。
- Token 方案（OAuth Client Credentials / 短期 Bearer / JWT / 不透明 Token+哈希）
  选型冻结后，ST-03–05、ST-10、ST-36 的断言细节（撤销时效、audience 校验点、
  哈希算法）须回填具体值。
- 限流维度（身份/IP/工具）与阈值、上传上限与 MIME 白名单未冻结前，
  ST-29、30、39 只能按合同草案执行，冻结后须复测。

## 13. 执行检查清单（逐项勾选，附证据链接）

- [ ] 被测 commit SHA、环境层级（L1/L2/L3/L4）与镜像 digest 已记录。
- [ ] 身份夹具齐全且凭据独立，ADMIN Token 未进入 Gateway 配置与日志。
- [ ] 对照数据基线已快照：a/b 任务与 Artifact 的 id、状态、owner、SHA256。
- [ ] ST-01–ST-10 认证与 scope 用例执行完毕，拒绝均无 DB 变化。
- [ ] ST-11–ST-18 越权用例统一 `404`，防枚举三项断言逐项核对。
- [ ] ST-19–ST-27 幂等、fencing、重放、requester 伪造用例执行完毕。
- [ ] ST-28–ST-35 Artifact 上传/下载安全用例执行完毕，存储目录无穿越残留。
- [ ] ST-36–ST-38 明文存储、日志、错误响应检索零命中并留证。
- [ ] ST-39–ST-40 限流触发与恢复验证，阈值与合同一致。
- [ ] ST-41–ST-42 Gateway 白名单与端口绑定审查完毕。
- [ ] 全部失败项已登记缺陷：根因、对策、复测计划与责任人。
- [ ] BLOCKED 项单列：阻塞原因、所需证据、提供方、影响范围。
- [ ] 报告状态清单（PASS/PARTIAL/BLOCKED/FAIL/NOT STARTED）与用例表逐项对账。
- [ ] 测试凭据已轮换或销毁，测试数据清理不触碰生产数据。
