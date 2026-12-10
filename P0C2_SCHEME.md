# AMOS P0-C2 实施提案 Revision 3（Artifact 上传，仅方案，待复审+用户批准后实施）

- Revision 3（2026-12-11）：按 Revision 2 复审 `7f8b3d84c326c96a1b858f13cfd1619e069e1664`（`REVIEWS/P0C2_SCHEME_REVISION2_REVIEW_20261211.md`，REVISE）修订：C2-R6 流式写接口 `put_stream`（§2.5/§3.2/§5.3）、C2-R7 孤儿回收持久化账本状态机定版（§4/§5.3）、C2-R8 选 A 并附上位合同补充条款全文（§3.5、`CONTRACT_ADDENDUM_ARTIFACT_TIMEOUT_V3.1.md`，复审通过+用户批准后生效）。Q1–Q3、C2-R1/R3/R5 维持关闭。仍只改方案，未编码、未执行迁移 008。
- Revision 2（2026-12-11）：按 Revision 1 复审 `b4499ab` 修订，Q1–Q3 定版、C2-R1–R5 落实。

- 日期：2026-12-11
- 前置：P0-C1 实现验收 **PASS**（复审 `37c50c4d5fbbd881c4be5547fd9bbe196e724b97`，交付 `e472b0618a79ecb7a9167f3f623496f071a91c90`，实现 `ba141325dd3e646ad62088c752f4cc3543156ffa`）。PostgreSQL 覆盖仍 PARTIAL、CI 仍 BLOCKED，本提案不改变标注。
- 合同依据：V3.1 冻结合同 `AMOS_CHATGPT_MUSE_INTEGRATION_TECHNICAL_PLAN_V3.md` §4.3（owner 继承）、§5.10（上传）、§5.14（列表/下载）、§5.15（接口总览）、§6（Result `artifacts[]` 引用）、§7.2/§7.4（租约不变量/fencing）、§8.1（幂等总表）、§9（错误合同）、§12.3（存储故障）；P0-C 方案 Rev5（`4161600`，方案 PASS）§1/§2/§5.6/§6 C2 测试行/§10——C2 细节按方案约定另行送审，即本件。
- **授权边界：本件只是提案。P0-C2 编码、迁移 008、任何数据库升级、生产部署/迁移、R11、M2-1B、P0-D/E/F、Provider 接入均未授权**，须本提案复审通过并经用户另行明确批准后才可开工。不改生产 VPS/DB/Redis/容器/凭据、原始证据、`source_snapshot/`；不新增付费 API；不提交任何秘密。

## 1. 目标与范围

补齐 Muse 执行端 Artifact 上传，使「claim → 执行 → 上传 Artifact → result 引用 → ChatGPT owner 下载」在非生产环境闭环。P0-C 完成仍以 C1（已 PASS）+ C2 各自独立固定 SHA 复审 PASS 为准。

**本批包含**：

1. `POST /muse/v1/tasks/{task_id}/artifacts`（multipart，scope `artifacts:write`）七元组授权、内容校验、幂等、字节-元数据一致性（§3–§5）。
2. 迁移 008：`artifacts` 增 owner 继承列与上传幂等列（§4）。
3. Result Envelope `artifacts[]` 引用绑定校验（§6，C1 未做、属本批闭环必需的最小补齐）。
4. ChatGPT 下载字节端点对齐冻结 §5.14（§6；现有只读路径只回元数据，见 §2 缺口 3）。

**本批不包含**：MinIO/字节存储选型变更（沿用现有 `app/storage.py` Local/MinIO 双后端）；Artifact 删除/配额计费/病毒扫描（P0-D 安全专项）；预签名 URL（§5.14 允许但不启用，字节经 Hub 流式返回）；MCP Gateway（P0-E）；E2E 十步（P0-F）；生产 scanner/上传服务常驻部署。

## 2. 现状与缺口（实现仓 `ba14132` 实读）

1. `artifacts` 表（`app/models.py` Artifact）：有 `artifact_id/task_id/agent_id/filename/media_type/sha256/size_bytes/storage_backend/storage_key/verification_status/source/created_at`；**无 `owner_principal_id`、无 `idempotency_key`、无 `execution_id`/上传者列**——owner 继承（§4.3）与 `task_id+idempotency_key` 唯一约束（§8.1）无处落地。
2. 现有上传仅 ADMIN 旧路由 `POST /artifacts`（`app/api.py`，`admin:artifacts:write`），`ArtifactService.register_bytes` 先 `storage.put` 后写元数据并自行 commit，**无租约校验、无大小/MIME 校验、无幂等、元数据失败不清理孤儿字节**；Muse 身份上传端点不存在。
3. ChatGPT 只读路径（P0-B）：`GET /chatgpt/v1/tasks/{id}/artifacts` 列表 + `GET /chatgpt/v1/tasks/{id}/artifacts/{artifact_id}` **只回元数据不回字节**，且路径与冻结 §5.14 的 `GET /chatgpt/v1/artifacts/{artifact_id}/download` 不一致；owner 靠 Task 联表（权威），无冗余列比对。Muse 租约绑定只读列表已存在（`tasks:execute`）。
4. Result 提交（C1 `app/p0c_api.py`）未校验 `artifacts[]` 引用是否绑定本任务——冻结 §6 要求引用他人/他任务 Artifact `422`，目前可写入任意 UUID 列表。
5. 存储层 `app/storage.py`：Local（路径逃逸防护）/MinIO（SigV4）同接口 `put/get/exists/delete`，整字节进内存；**无流式读取、无对象枚举**。C2 须扩展接口（§5.3）：流式写入 `put_stream`（spool 分块落存储，上传链路禁用整字节 `put(bytes)`，C2-R6）、分块读取 `open_read`（下载先校验后发送，C2-R1）与分页枚举 `list_keys`（孤儿发现，C2-R2）；两后端同语义、同测试。旧 `put/get` 仅保留给 ADMIN 旧路径，Muse 上传/ChatGPT 下载路径不得调用（测试以替身断言零调用，§8.7）。

## 3. 上传端点设计（冻结 §5.10）

### 3.1 线格式与响应

- `POST /muse/v1/tasks/{task_id}/artifacts`，身份 Muse，scope `artifacts:write`；ChatGPT/ADMIN 调用 `403`（ADMIN 走既有旧路由，不经此端点）。
- `multipart/form-data` 字段：`file`（字节，必填）、`lease_id`（必填）、`fencing_token`（必填，整数）、`idempotency_key`（必填，1–128 字符）、`content_type`（必填，声明值）。`task_id` 只在 path，表单内出现 `task_id`/`owner_principal_id`/`execution_id` 等合同外字段一律 `422`（与 C1 `extra=forbid` 同规，不静默忽略）。
- 成功 `201`：`{artifact_id, task_id, filename, content_type, size_bytes, sha256, created_at}`（冻结 §5.10 形状，不含存储路径/桶名/owner/lease 字段）；幂等重放 `200` 同形状原 Artifact。
- 文件名两层处理（C2-R5，路径净化≠Header 安全）：①存储/展示名净化：去路径分隔符与控制字符（含 CR/LF）、截断至 300 字节（按 UTF-8 字节截断不切坏多字节字符）、空名回退 `file`；存储 key 用 `artifact_id` 派生，不用原名落盘。②下载 `Content-Disposition` 独立编码（§6.2）：同时给 ASCII 回退 `filename="..."`（仅保留 `[A-Za-z0-9._-]`，其余字符一律替换 `_`，故双引号/反斜杠/分号不可能进入 quoted-string）与 RFC 5987 `filename*=UTF-8''<percent-encoded>`（attr-char 集外全部百分号编码，Unicode 原名由此无损传递）。两层均有专项测试（§8.3/8.6）。

### 3.2 处理流水线与校验顺序

multipart 字段顺序不可靠（`file` 可能先于 `lease_id` 到达），故分两段，**租约的最终判定在落库事务行锁内**，不做无锁先查后写：

1. **认证段**（读 body 前，C2-R3）：不用普通 FastAPI `UploadFile/Form` 参数解析（其在 endpoint 执行前即触发 multipart 解析，无法证明认证先于 body）。实现为**纯 ASGI middleware**（非 `BaseHTTPMiddleware`，后者会预读 body）：仅拦截 `POST /muse/v1/tasks/{task_id}/artifacts`，在调用下游 app、即首次 `receive()` 读 body 之前，先以 `Authorization` 头完成 principal 认证（无效/撤销 `401`、过期 `410 credential_expired`）+ scope `artifacts:write`（不足/身份类型不符 `403`）+ 限流计数；认证通过后把 principal 注入 ASGI scope 供 endpoint 复检（纵深防御，endpoint 不信任 middleware 结论之外的任何东西）。拒绝时**不调用下游、不消费 body 通道**，直接回错误信封并写拒绝审计（匿名指纹沿 P0-B）；审计写失败回 `503` 且仍不读 body（失败关闭）。附带 `Content-Length` 预检：声明长度超 50MB+multipart 开销上限（+1MB）时认证后、读 body 前直接 `413`（无 Content-Length 的分块传输靠接收段边读边限）。可验证性：§8 新增未认证/scope 不足大 body 测试，断言 spool 目录无文件、存储 `put` 未被调用、无元数据行、拒绝审计落盘。注：反向代理/TCP 层可能已缓冲字节入内核，合同保证的是应用层不读取、不 spool、不落盘。
2. **接收段**：流式读入临时 spool（磁盘临时文件，非内存整载），边读边计字节与 SHA256；超 50MB 立即中止读入、删 spool、回 `413 payload_too_large`（不落字节/元数据）；零字节 `422`。并发上传内存/磁盘有界：spool 总量配置上限 + 全局并发上传槽（默认 4）+ 单 principal 并发 ≤2，超限 `503` 可重试（不静默截断）；内存峰值界见 §5.3 `put_stream`。慢速接收防护（C2-R8）：接收总截止 120s 且 **idle 超时 15s**（连续 15s 无字节到达即中止），防极低速长期占用 spool 槽。客户端断开/超时即删 spool、不落任何记录、释放槽位与限流计数不回滚（已计入的请求计数保留，防重试放大）。
3. **内容校验段**（spool 完整后）：声明 `content_type` 规范化（小写、去参数）须在白名单内，且与魔数/结构复核一致，否则 `415 unsupported_media_type`，删 spool、无记录（§3.3）。
4. **授权+落库段**（单事务）：`SELECT task FOR UPDATE` → 七元组校验（§3.4）→ 幂等判定（§5）→ 字节经 `put_stream` 自 spool 分块写入存储（key=`{artifact_id}/...`，§5.3，禁止整文件读入内存）→ 写元数据（owner 复制任务 `owner_principal_id`、`execution_id` 服务端绑定当前行、上传者 principal）+ `artifact.upload` 审计 outbox → commit。任一步失败回滚并清理已写字节（§5.2 崩溃窗）。
   - 存储写入在事务内、commit 前：存储故障 → 回滚、`503`、不写元数据（冻结 §12.3）。持任务行锁写存储会拉长临界区（50MB 本地/MinIO 写入）；取舍：正确性优先（租约判定与落库原子），且同任务并发上传本就应串行化；跨任务互不阻塞。锁等待以 `lock_timeout=5s` 钳制，超时 `503` 可重试（与 C1 claim 败者路径同规）。
   - 接收段耗时内租约可能过期/被回收/被取消：以落库段行锁内复核为准，迟到上传按 §3.4 拒绝且不落字节——上传不续租、不延长租约。

### 3.3 MIME 白名单与魔数复核（冻结 §5.10 起步集，不扩张）

白名单：`text/*`、`application/json`、`application/pdf`、`image/png`、`image/jpeg`、`application/zip`。声明值与实测不一致一律 `415`：

| 声明类型 | 复核规则 |
|---|---|
| `image/png` | 魔数 `89 50 4E 47 0D 0A 1A 0A` |
| `image/jpeg` | 魔数 `FF D8 FF` |
| `application/pdf` | 头 `%PDF-` |
| `application/zip` | 魔数 `PK\x03\x04`（空 zip `PK\x05\x06` 亦接受）；不解压、不执行内含文件 |
| `application/json` | 全文 UTF-8 且 JSON 解析成功 |
| `text/*` | 全文 UTF-8 可解码、无 NUL 字节、且不命中上述二进制魔数（防可执行/脚本伪装，ST-30）；`text/html` 亦按此规（下载侧强制 attachment，见 §6，不内联渲染） |

扩展名不作依据；`content_type` 缺失/不在白名单 `415`；字段本身缺失/格式错 `422`。

### 3.4 七元组校验（方案 Rev5 §5.6，Artifact 列）

| 元组项 | 来源与判定 |
|---|---|
| principal_id == lease_owner | 认证 + 行锁内比对；非 lease_owner / 任务不存在统一 `404`（不可见，不泄露存在性） |
| lease_id | 表单回传比对行；不符 `409 stale_fencing_token`（与旧租约同类） |
| execution_id | **服务端绑定**：行锁内以当前行值为准写入元数据/审计，不声称客户端提供；表单出现该字段 `422` |
| fencing_token | 表单回传比对行；已被取代 `409 stale_fencing_token` |
| lease_expires_at 未过期 | 服务端时钟比对；过期未接管 `410 lease_expired` |
| 任务状态合法 | `claimed`/`running` 可上传；`cancel_requested=true` → `409 cancel_requested`（方案 §6 C2 测试行；应停止工作走 cancel-ack）；终态 `409 state_conflict`；`queued`（无租约）非 owner 路径 `404` |
| scope | 认证层 `artifacts:write` |

说明：`claimed`（未 ack）允许上传——Revision 1 复审 Q1 已裁定允许（§9），测试分别覆盖 claimed/running 成功与 claimed 租约失效/被接管拒绝；不把 progress 的 running 限制套到上传。

拒绝一律写审计 `artifact.upload`（outcome=denied + 脱敏 reason；不记文件内容/文件名原文以外的敏感物，沿 §12.2 禁记项）；审计写失败 `503` 且不落字节/元数据（失败关闭，沿 P0-B/C1）。

### 3.5 请求预算与超时对齐（C2-R4/C2-R8，选 A：上位合同补充条款）

冻结 §5.0 现文：「单请求服务端处理预算 10s（claim 长轮询除外，§5.6）」——未明示 Artifact 数据面。本提案**不自行类比** claim 例外，选复审方案 A：随本件提交上位合同补充条款全文 `CONTRACT_ADDENDUM_ARTIFACT_TIMEOUT_V3.1.md`（对 §5.0 超时条的补充），**经本方案复审通过并经用户批准后生效**，实施首个 commit 将其并入 V3 合同 §5.0 并更新基线记录；补充条款生效前不实施 C2。补充条款冻结数值如下，本节与之一致：

- **10s 处理预算**只约束 body 接收完成后的 Hub 处理阶段（魔数复核、行锁等待、存储写入、元数据+审计 commit），以处理段计时器钳制，`lock_timeout=5s` 计入；超限回滚+清理已写字节+`503` 可重试。
- **上传接收例外**：`POST /muse/v1/tasks/{task_id}/artifacts` 的 body 接收阶段（spool 流式读入+增量哈希）独立截止 **120s**，且 idle 超时 **15s**（§3.2）；**总请求上限 150s**（接收 120s+处理 10s+余量），超时中止删 spool、回 `408`/`503` 可重试、不落字节/元数据。
- **下载**：先校验后发送（§6.2）的 spool 校验段计入 10s 处理预算；字节发送阶段截止 **120s**、总请求上限 **150s**，慢客户端超时断开并清理 spool，不影响元数据。经 MCP Gateway 的 `amos_download_artifact` 工具超时冻结 30s（§10.2）、内联上限 10MB 待 P0-E 定版——Gateway 路径实际可下载大小由 P0-E 裁定，本批只保证 Hub REST 语义，不承诺 Gateway 内联 50MB。
- **反向代理**：Caddy 对上传/下载两条数据面路径的读/写超时须 ≥150s（其余路径维持现值）；部署配置核对列入实施验收（非生产环境以配置文本+真实慢速请求实测证明，生产 Caddy 变更仍须另行授权）。
- **客户端**：Muse 上传直连 REST（不经 MCP Gateway），客户端请求超时须 ≥150s，交付报告与客户端说明明示；超时/断开后以**同一 idempotency_key** 重试（§5.1），禁止换键盲重试。
- **超时收敛**：接收超时/断开→删 spool、无记录、释放并发槽；处理超时→事务回滚、已写存储字节清理（清理失败留孤儿由 §5.3 账本回收）；commit 后响应超时→同键重试得 `200` 原 Artifact。任何超时路径都不产生半可见元数据。

### 3.6 限流

沿冻结 §5.0：principal 通用 120 req/min（C1 已有跨进程限流表复用，上传计入）；不新增合同外配额。单文件 50MB 硬上限 + spool 总量上限（§3.2）构成资源界；超频 `429` 带 `Retry-After`。

## 4. 迁移 008（仅非生产库，实施获批后执行）

1. `artifacts` 加列（均可空起步）：`owner_principal_id`（FK principals，ON DELETE SET NULL）、`idempotency_key`（String(128)）、`execution_id`（String(64)）、`uploaded_by_principal_id`（FK principals，SET NULL）。
2. 确定性回填：`owner_principal_id` 自所属任务复制（任务 owner 为 NULL 的历史行留 NULL、不臆造，与 006 纪律一致；此类行不经 ChatGPT 路径暴露）。`idempotency_key/execution_id/uploaded_by` 历史行留 NULL。
3. 唯一约束：部分唯一索引 `(task_id, idempotency_key) WHERE idempotency_key IS NOT NULL`（历史/ADMIN 行不参与）；索引 `(task_id, created_at)` 支撑列表分页。
3b. 新增孤儿回收账本表 `artifact_reclaim_ops`（C2-R7，§5.3 状态机）：`op_id`(UUID PK)、`storage_key`、`key_sha256`、`size_bytes`、`last_modified`、`candidate_confirmed_at`、`status`（`pending`/`retryable`/`completed`/`cancelled_ref_found`）、`attempts`、`next_retry_at`、`last_error`（脱敏）、`claimed_by`、`claim_expires_at`、`created_at`/`updated_at`/`completed_at`。部分唯一索引 `storage_key WHERE status IN ('pending','retryable')`（同一对象同时至多一个未决回收操作；completed/cancelled 历史行保留审计追溯，同 key 再现孤儿可新建操作）。
4. 前向 `alembic upgrade head` 于一次性非生产 PG16 库；回滚 `alembic downgrade -1` 删列/索引并删 `artifact_reclaim_ops` 表（仅测试数据）；验收含 **up→down→up** 实测 + 回填正/负例（有 owner 任务回填、无 owner 留 NULL、重复键插入被拒）。已知遗留同 C1：全链 sqlite migration 在既有 005 失败（非 008 引入），008 的 sqlite 可逆性以 007 基线库为起点验证并如实标注。
5. 实施前以实测核对 007 基线 schema，差异写入交付报告；不触碰既有迁移 001–007。

## 5. 幂等与字节-元数据一致性

### 5.1 幂等（冻结 §8.1：范围 `task_id+idempotency_key`）

- 同键同 SHA256：重放返回原 Artifact `200`，不重复存字节、不新建行（审计记 replay）。
- 同键不同 SHA256：`409`（`idempotency_conflict`），原记录不变、新字节不落。
- 同键但任务已终态/租约已易主时重放：仍须先过七元组校验才可重放——幂等不绕过授权；校验不过按 §3.4 拒绝（不凭旧键换得假 200，与 C1 release 凭据纪律一致）。Revision 1 复审 Q2 已裁定必须先过当前租约校验（§9），旧执行者不得凭旧键读回 Artifact 元数据。
- 并发同键（双进程 barrier）：落库段任务行锁串行化 + 部分唯一索引兜底，恰一胜者 `201`、败者回读胜者行按同/异 SHA 返回 `200`/`409`；败者已写字节（若有）必须清理，存储中恰一份字节。不得靠无约束先查后插。

### 5.2 崩溃窗与孤儿清理

字节存储与 PG 事务无法原子提交，逐窗定版（不宣称恰好一次存储）：

| 崩溃点 | 结果与恢复 |
|---|---|
| 接收段/spool 中 | 无记录、无存储字节；spool 临时文件靠启动清理+TTL 回收 |
| 存储 put 后、元数据 commit 前（含进程被 SIGKILL） | 孤儿字节（无元数据行）：同请求以同幂等键重试重走全程（新 artifact_id）；旧孤儿由回收机制按 §5.3 枚举发现并回收。真实恢复测试覆盖「put 成功后杀进程→重启→回收恰删孤儿、不误删有行字节」（§8.7） |
| commit 后、响应前 | 元数据+字节一致已落；客户端以同幂等键重试得 `200` 原 Artifact |
| 元数据在、字节丢失/损坏（存储侧故障） | 下载时 SHA256/大小校验发现 → `503` + 安全审计告警，不返回损坏字节（冻结 §12.3）；不自动删元数据 |

清理本批只交付可手动运行的回收函数/CLI + 测试证据；常驻定时部署不在授权内（与 scanner 同规）。

### 5.3 存储接口扩展与孤儿回收账本协议（C2-R2/C2-R6/C2-R7）

`app/storage.py` 两后端同接口扩展（不改选型、不改 ADMIN 旧路径语义）：

- `put_stream(key, spool_path, size_bytes, sha256) -> None`（C2-R6）：自 spool 文件分块写入，**任何时刻不把完整文件载入 Python 内存**。读块 ≤1MB；Local：写同目录临时文件→`fsync`→原子 `rename` 到最终 key（rename 前最终 key 不可见，失败/崩溃只留临时文件由启动清理+TTL 回收）；MinIO：S3 multipart upload，part 大小 8MB（末 part 除外 ≥5MB 约束满足），全部 part 成功后 `complete` 才使对象可见，任一 part 失败 `abort` 并抛错（崩溃遗留的 incomplete multipart 由回收轮次 `list_multipart_uploads` 枚举、超龄 ≥1h 后 abort，计入回收报告）。写入后校验：Local 核对落盘大小、MinIO HEAD 核对 `Content-Length` 与声明 `size_bytes` 一致，不一致删对象并抛错（`503` 路径）；内容 SHA256 已在接收段增量算得并随元数据落盘，下载侧全量复核（§6.2）兜底存储侧损坏。内存峰值界：单上传 ≤1MB 读块+8MB part 缓冲（Local 无 part 缓冲），全局并发槽默认 4（§3.2）⇒ 上传链路峰值 ≤~36MB，与文件大小无关。旧整字节 `put(bytes)` 在 Muse 上传路径禁用。
- `open_read(key) -> Iterator[bytes]`：分块读取（块 ≤1MB）。Local 顺序读文件；MinIO GET 流式响应体分块。供下载 spool 校验（§6.2），整字节 `get()` 不再用于下载路径。
- `list_keys(prefix, cursor, limit) -> (items[{key,size_bytes,last_modified}], next_cursor)`：分页枚举。Local 在存储根下递归扫描、按 key 字典序稳定分页（cursor=末 key）；MinIO 用 ListObjectsV2 `continuation-token` 分页。枚举失败（IO/S3 错误）抛错，调用方失败关闭。

孤儿回收协议（C2-R7 定版，持久化账本+审计同事务；手动 CLI/函数，单次运行可重入）：

1. **发现**：分页枚举全部对象（prefix 为 Artifact key 命名空间）；任一页枚举失败→整轮中止、不删任何对象、审计记录失败。逐批（≤500 key）查 DB `artifacts.storage_key` 引用集合；DB 不可用→整轮中止、不删（失败关闭，绝不凭枚举单方证据删除）。候选=无元数据引用 **且** `last_modified` 距 DB `now()` 超龄 **≥1h**（覆盖最长上传处理+重试窗，防误删在途写入）。
2. **意图落账（删前，硬前置）**：每候选在一个 DB 事务内插入 `artifact_reclaim_ops` 行（status=`pending`，含 key 哈希/size/last_modified/确认时间）**并同事务写审计 outbox `artifact.orphan_reclaim.intent`**；部分唯一索引保证同 key 至多一个未决操作（冲突=已有操作在途，本轮跳过）。**事务提交成功才允许删除**；PG 不可用/intent 无法持久化/审计写失败→该对象本轮不删（无审计不删，无账本不删）。
3. **执行**：回收器以 `SELECT ... FOR UPDATE SKIP LOCKED` 领取 pending/retryable（且 `next_retry_at` 已到）操作并写 claim 租约（`claimed_by`/`claim_expires_at=now+60s`），多回收器并发不重复执行同一操作。删除前**再次单查**元数据引用：引用已出现→事务内标记 `cancelled_ref_found`+审计结果、不删；仍无引用→`delete(key)`（对象已不存在视为删除成功，幂等）。
4. **结果落账**：删除成功/对象已不存在→单事务标记 `completed`（`completed_at`、`attempts+1`）+同事务审计 `artifact.orphan_reclaim.completed`；删除失败→单事务标记 `retryable`（`attempts+1`、`last_error` 脱敏、`next_retry_at=now+min(2^attempts 分钟, 60 分钟)`）+审计 `artifact.orphan_reclaim.failed`。结果审计与状态迁移同事务，恰一胜者（行锁+状态前置条件），不重复记结果。
5. **崩溃恢复（逐窗）**：intent 已提交、删除前崩溃→操作留 `pending`，重启后重新领取、复核引用与对象状态后继续；删除已执行、结果未落账时崩溃→操作仍 `pending`，重启复核发现对象已不存在→按第 4 步标记 completed+审计（恰一条结果审计）；删除失败后崩溃→`retryable` 按退避重试；claim 租约过期（60s）的操作可被其他回收器重新领取。审计/DB 不可用期间回收器只发现不删除，恢复后自账本续跑，不依赖内存状态。
6. **报告**：输出枚举数/候选数/新建 intent/已删/失败待重试/取消（引用出现）/跳过未超龄/incomplete multipart abort 数，供交付证据核对；账本与审计可逐 op 对账。

## 6. 关联补齐（最小范围）

1. **Result `artifacts[]` 校验**（`app/p0c_api.py` result 路径，行锁内）：每个引用须存在、绑定本 `task_id`、且 owner 与任务 owner 一致；任一不符 `422` 且结果不落库。空列表合法。先上传后引用（冻结顺序）；result 后补传因终态 `409` 不可能。
2. **ChatGPT 下载对齐 §5.14（Q3 裁定：必须纳入本批，含分页）**：新增 `GET /chatgpt/v1/artifacts/{artifact_id}/download`（scope `artifacts:read-own`）：owner 校验 = 请求者 principal == Artifact `owner_principal_id` **且**与所属任务 owner 一致（不一致视为数据损坏 → `404` + 安全审计，§4.3；不回退为只信冗余列）；非 owner/不存在统一 `404`；审计 `artifact.download`。
   - **先校验后发送（C2-R1）**：不边发边验。经 `open_read` 分块把字节写入有界临时 spool（单文件 ≤50MB，下载 spool 总量配置上限、超限 `503` 可重试），边写边算 SHA256/大小；与元数据比对一致后**才开始 HTTP 响应**，再从 spool 分块流式发送；不一致/存储读失败→删 spool、回 `503` + 安全审计，响应未开始故不发出任何损坏字节。内存有界（分块 ≤1MB，不整载）；spool 在发送完成、客户端中断、发送超时（§3.5）任一情形下由 `finally`/后台清理删除，启动清理+TTL 兜底。Local/MinIO 经同一 `open_read` 接口语义一致、同测试矩阵。
   - 响应头：`Content-Type`（存储值）、`Content-Disposition: attachment; filename="<ASCII回退>"; filename*=UTF-8''<percent-encoded>`（编码规则 §3.1，C2-R5）、`X-Artifact-Sha256`、`Content-Length`。
   - 既有 P0-B 列表/元数据路径保留兼容；列表 `GET /chatgpt/v1/tasks/{task_id}/artifacts` 字段补齐 §5.10 形状（加 `task_id/content_type/created_at`，仍不含存储路径/桶名），分页 `limit=1..100（默认50）&cursor` 沿 §5.0，响应 `{items, next_cursor}`，排序 `(created_at, artifact_id)` 稳定游标。
3. ADMIN 旧路由与 Muse 租约只读列表行为不变；transfer 时任务 owner 与 Artifact owner 冗余列**同一事务**更新（§4.4），并按 §4.4 检查新 owner 幂等键冲突、前置条件无有效租约/已按授权流程释放（P0-B transfer 路径补齐，含测试 §8.8）。

## 7. 文件范围（实施时，全部在私有实现仓）

| 文件 | 变更 |
|---|---|
| `app/p0c_artifacts.py`（新增） | 上传端点、spool 接收、魔数复核、七元组+幂等落库、孤儿回收函数；下载端点或并入 `app/p0b_api.py`（实施时定，交付报告明示） |
| `app/models.py` | Artifact 加四列（§4） |
| `migrations/versions/008_p0c2_artifacts.py`（新增） | §4，可逆 down |
| `app/p0c_api.py` | result `artifacts[]` 绑定校验（§6.1） |
| `app/p0b_api.py` | 下载字节端点、列表字段/分页、transfer 同步 owner 列（§6.2/6.3） |
| `app/storage.py` | 扩展 `put_stream` 流式写 + `open_read` 分块读 + `list_keys` 分页枚举（Local/MinIO 同语义，§5.3）；不改后端选型、不改 ADMIN 旧路径语义 |
| `app/models.py`（账本）+ 迁移 008 | `artifact_reclaim_ops` 表与部分唯一索引（§4.3b、§5.3） |
| ASGI middleware（`app/main.py` 或新模块） | 上传路径认证先于 body 读取（§3.2 认证段，C2-R3） |
| `tests/test_p0c2_artifacts.py`（新增）+ `tests/pg_p0c_scenarios.py` 扩展 | §8 矩阵 |
| 交付仓 | 交付报告 + 脱敏源码快照 + evidence + manifest（沿 C1 固定 SHA 模式） |

不触碰：生产任何文件、`source_snapshot/`、既有迁移 001–007、CI workflow（仍 BLOCKED，不以本地结果冒充）。

## 8. 测试计划（实施获批后，原始输出入 evidence）

SQLite 层（`tests/test_p0c2_artifacts.py`）：

1. 基本流：running 与 claimed 上传均 `201`（Q1 裁定允许）形状逐字段、字节回读 SHA 一致、owner/execution/上传者落盘；claimed 租约失效/被接管后上传拒绝；result 引用已上传 Artifact 成功。
2. 七元组矩阵：错 owner→404、错 lease_id→409、旧 fencing→409、过期未接管→410、终态→409、cancel_requested→409、scope 不足/ChatGPT/ADMIN→403、合同外字段（含自拟 execution_id/owner/task_id）→422、缺字段→422。
3. 内容校验：零字节 422；50MB 边界（恰 50MB 成功、50MB+1 → 413 且无残留 spool/字节/行）；魔数矩阵正/负例（png/jpeg/pdf/zip/json/text 各一，声明与实测不符 415、可执行魔数伪装 text 415、非法 UTF-8 text 415、坏 JSON 415）；文件名路径穿越净化 + Header 编码矩阵（双引号/反斜杠/分号/CR/LF/Unicode/空名/超长名：断言 `filename` 回退串仅含安全集、`filename*` 可百分号解码还原、响应头可被标准解析器往返解析，C2-R5）。
4. 幂等顺序：同键同 SHA 重放 200 同 artifact_id 且存储恰一份；同键异 SHA 409；不同任务同键互不干扰；终态/易主/过期后重放按 Q2 裁定拒绝（不凭旧键返回元数据）。
5. Result 引用：引用他任务/他人/不存在 Artifact → 422 结果不落；引用本任务成功。
6. 下载：owner 下载字节+响应头断言（含 filename/filename*）；非 owner/不存在 404；owner 列与任务 owner 不一致（构造损坏行）404+审计；**字节损坏（改存储字节使 SHA 不符）→ 503 且响应体不含损坏字节、spool 已清理**（C2-R1）；客户端中途断开 spool 清理；列表字段形状与分页（limit/cursor 往返、稳定排序）。
7. 故障注入：存储 put 失败 → 503 无元数据行；元数据 commit 失败注入 → 字节被清理；审计写失败 503 且不落字节；**认证先于 body（C2-R3）：未认证与 scope 不足各发大 body（≥10MB）→ 401/403 且 spool 目录为空、存储 put 零调用、无元数据行、拒绝审计落盘；审计注入失败时仍不读 body 回 503**。
7b. 孤儿回收（C2-R2/C2-R7）：Local 与 MinIO（或其等价替身）枚举分页往返；回收删无行超龄对象、不删有行对象、不删未超龄无行对象；枚举失败/DB 不可用整轮中止零删除；删除失败→`retryable` 退避后重试成功；引用在 intent 后出现→`cancelled_ref_found` 不删；双回收器并发同候选恰一操作恰一删除；**真实崩溃恢复三窗**：①子进程 `put_stream` 成功后元数据 commit 前 SIGKILL→重启→回收恰删该孤儿、账本 completed、intent/completed 审计各恰一条；②intent 提交后、delete 前 SIGKILL 回收器→重启续跑恰删一次；③delete 执行后、结果落账前 SIGKILL→重启复核对象不存在→completed 且结果审计恰一条、不重复删。
7c. 流式写内存界（C2-R6）：50MB 上传全程替身断言旧 `put(bytes)`/`get()` 零调用；`tracemalloc` 峰值增量 <16MB（单上传）；Local 中途失败无最终 key 残留、MinIO part 失败 abort 且对象不可见；并发 4×50MB 峰值有界、超槽 `503`。
8. transfer 后 Artifact owner 列同步、新 owner 可下载、原 owner 404。

PostgreSQL 层（真实 PG16 临时库，`pg_guard.py` 隔离，场景编号续 PG-26 起）：

9. 并发同键同 SHA 双进程 barrier：恰一 201、一 200 同 artifact_id，元数据恰一行、存储恰一份字节。
10. 并发同键异 SHA：恰一 201、一 409，胜者字节与元数据 SHA 一致。
11. 上传与 cancel 竞态：cancel 先提交 → 上传 409 cancel_requested 无字节；上传先提交 → Artifact 落盘、随后 cancel 202 流程不受影响、result 竞态仍先提交者胜（C1 不变量不回退）。
12. 上传与租约回收竞态：A 上传接收中租约过期被 B 重领 → A 落库段被拒（409/410 按时序）无字节落盘，B 上传成功；A 迟到字节不覆盖。
13. 迁移 008 up→down→up + 回填正/负例 + 部分唯一索引负例（同 task 同键第二行被拒、NULL 键多行可共存）。
14. 大文件真实 HTTP 上传（50MB 边界经 HTTP 层，非直调函数）+ 客户端中途断开无残留；接收超时（慢速滴流超 120s 或测试缩短截止）与 idle 超时（停发 >15s 或测试缩短）中止删 spool 无记录、槽位释放；处理段超 10s 注入（慢存储替身）→ 503 回滚无半可见行、同键重试成功（C2-R4/C2-R8）；补充条款数值（120s/15s/150s/代理 ≥150s）与实现常量逐项对账。

CI 仍 BLOCKED、PG 覆盖如实标注范围；新增场景通过 ≠ 全覆盖 PASS。失败/未跑标 BLOCKED/PARTIAL，不以总 PASS 掩盖。

## 9. Q1–Q3 裁定定版（Revision 1 复审）

- **Q1 claimed 可否上传：允许。** claimed/running 均可，须 principal=lease_owner、lease_id/fencing 全对、未过期、非终态、未 cancel_requested、scope `artifacts:write`（§3.4、§8.1）。
- **Q2 幂等重放先验租约：必须。** 每次上传（含同键重放）先过当前租约校验再判幂等；租约失效/易主/取消/终态按对应错误拒绝，不凭旧键返回 Artifact（§5.1、§8.4）。
- **Q3 下载+分页纳入 C2：必须纳入。** 上传、Result 引用绑定、下载字节端点、列表字段与分页、transfer owner 同步同批交付（§1、§6）；移出须先改上位合同，本提案不缩减。

## 10. 安全、排除项与验收标准

- 安全：新增攻击面为 Muse 上传端点；全部经 P0-B principal 认证；越权统一 404；响应/列表不泄露存储路径、桶名、owner、lease 字段；审计成功与拒绝均记（`artifact.upload`/`artifact.download`，拒绝含匿名指纹）；禁记文件内容与凭据（§12.2）；下载强制 attachment 防内联渲染；无新秘密、无新付费 API、测试用独立测试凭据与临时存储目录。
- 排除项：§1 不包含清单；C2 实施本身（本提案复审+用户批准前不编码/不迁移/不部署）。
- 验收（实施获批后）：§8 全矩阵原始证据（SQLite 全套 + PG-26 起新场景）；API 与冻结 §5.10/§5.14/§5.15 逐行对账、偏差逐条列明；迁移 008 up→down→up 记录；交付仓固定 SHA + 脱敏快照 + manifest 后暂停等独立复审；CI BLOCKED、PG PARTIAL 如实标注；C1 已验收行为不回退（全套回归同跑）。
- 本提案通过后请明确批准 P0-C2 实施范围（或指出仍须修订项）；批准前仓库与环境保持不变。

## 11. Revision 3 修订对照表（对 Revision 2 复审 `7f8b3d8`）

| 项 | 要求 | 落实位置 |
|---|---|---|
| C2-R6 | 流式写接口，chunk/失败清理/可见性/SHA 校验，证明不调用旧 `put(bytes)` | §2.5、§3.2、§5.3 `put_stream`（Local 临时文件+rename、MinIO multipart 8MB part+complete/abort、内存峰值界）、§7、§8.7c |
| C2-R7 | 回收审计崩溃协议定版：账本状态机/唯一键/恢复/审计/重试，删「实施时定版」 | §4.3b 账本表、§5.3 第 1–6 步（intent+审计同事务→claim 租约→复核→结果+审计同事务→逐窗恢复）、§8.7b 三窗 SIGKILL |
| C2-R8 | 选 A/B 冻结预算边界、代理/客户端超时、慢速防护与收敛 | 选 A：§3.2 idle 15s、§3.5、补充条款 `CONTRACT_ADDENDUM_ARTIFACT_TIMEOUT_V3.1.md`（120s 接收/10s 处理/150s 总上限/代理 ≥150s/客户端 ≥150s，复审+用户批准后生效并并入 §5.0）、§8.14 |
| 维持关闭 | Q1–Q3、R1/R3/R5 及复审 §三实施验收约束 | §9、§6.2、§3.2 认证段、§3.1（不变） |

### Revision 2 对照（对 Revision 1 复审 `b4499ab`，保留备查）

| 项 | 裁定/要求 | 落实位置 |
|---|---|---|
| Q1 | claimed 允许上传 | §3.4、§8.1、§9 |
| Q2 | 重放必须先验当前租约 | §5.1、§8.4、§9 |
| Q3 | 下载+分页必须纳入 | §1、§6.2、§9 |
| C2-R1 | 下载先校验后发送，内存/磁盘界、断开清理、双后端一致 | §5.3 `open_read`、§6.2 spool 校验、§8.6 损坏字节 503 测试 |
| C2-R2 | 孤儿枚举/分页、引用复核、超龄阈值与时钟、失败关闭、审计与重试、真实崩溃恢复测试 | §5.2–§5.3、§8.7b |
| C2-R3 | ASGI 层认证先于 body，未认证/scope 不足大 body 证明不 spool/不落盘/审计失败关闭 | §3.2 认证段、§8.7 |
| C2-R4 | 50MB 与 10s 预算对齐、客户端/Gateway 预算、超时收敛 | §3.5、§8.14 |
| C2-R5 | filename ASCII 回退 + filename* UTF-8 编码及专项测试 | §3.1、§6.2、§8.3/8.6 |
| 其他约束 | owner 双一致 404+审计、transfer 同事务+幂等冲突检查、Result 引用 422、并发幂等 PG barrier、审计原子性、迁移 008、CI BLOCKED/PG PARTIAL、范围边界 | §6、§8.5/8.8/9/10/13、§10（与 Rev1 一致保留并按复审 §三措辞收紧） |
