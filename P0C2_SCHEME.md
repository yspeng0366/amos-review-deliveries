# AMOS P0-C2 实施提案（Artifact 上传，仅方案，待复审+用户批准后实施）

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
5. 存储层 `app/storage.py`：Local（路径逃逸防护）/MinIO（SigV4）同接口 `put/get/exists/delete`，整字节进内存；无流式接口。50MB 上限下整字节内存可接受（见 §3.2 取舍），但并发上传内存占用须有界。

## 3. 上传端点设计（冻结 §5.10）

### 3.1 线格式与响应

- `POST /muse/v1/tasks/{task_id}/artifacts`，身份 Muse，scope `artifacts:write`；ChatGPT/ADMIN 调用 `403`（ADMIN 走既有旧路由，不经此端点）。
- `multipart/form-data` 字段：`file`（字节，必填）、`lease_id`（必填）、`fencing_token`（必填，整数）、`idempotency_key`（必填，1–128 字符）、`content_type`（必填，声明值）。`task_id` 只在 path，表单内出现 `task_id`/`owner_principal_id`/`execution_id` 等合同外字段一律 `422`（与 C1 `extra=forbid` 同规，不静默忽略）。
- 成功 `201`：`{artifact_id, task_id, filename, content_type, size_bytes, sha256, created_at}`（冻结 §5.10 形状，不含存储路径/桶名/owner/lease 字段）；幂等重放 `200` 同形状原 Artifact。
- 文件名服务端净化（去路径分隔符/控制字符、截断 300 字符、空名回退 `file`）；存储 key 用 `artifact_id` 派生，不用原名落盘（沿现有 `_safe_key` 规则收紧）。

### 3.2 处理流水线与校验顺序

multipart 字段顺序不可靠（`file` 可能先于 `lease_id` 到达），故分两段，**租约的最终判定在落库事务行锁内**，不做无锁先查后写：

1. **认证段**（读 body 前）：principal 认证（无效/撤销 `401`、过期 `410 credential_expired`）+ scope `artifacts:write`（不足 `403`）。拒绝写审计（匿名指纹沿 P0-B）。
2. **接收段**：流式读入临时 spool（磁盘临时文件，非内存整载），边读边计字节与 SHA256；超 50MB 立即中止读入、删 spool、回 `413 payload_too_large`（不落字节/元数据）；零字节 `422`。并发上传内存/磁盘有界：spool 总量配置上限，超限 `503` 可重试（不静默截断）。客户端断开即删 spool、不落任何记录。
3. **内容校验段**（spool 完整后）：声明 `content_type` 规范化（小写、去参数）须在白名单内，且与魔数/结构复核一致，否则 `415 unsupported_media_type`，删 spool、无记录（§3.3）。
4. **授权+落库段**（单事务）：`SELECT task FOR UPDATE` → 七元组校验（§3.4）→ 幂等判定（§5）→ 字节写入存储（key=`{artifact_id}/...`）→ 写元数据（owner 复制任务 `owner_principal_id`、`execution_id` 服务端绑定当前行、上传者 principal）+ `artifact.upload` 审计 outbox → commit。任一步失败回滚并清理已写字节（§5.2 崩溃窗）。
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

说明：`claimed`（未 ack）允许上传依冻结 §7.2 字面（非终态+租约三者全对即可 artifacts；progress 的 running 限制是 §5.9 明示、上传无此明示）。此点列为待复审确认项 Q1（§9），若复审要求 running-only，按裁定收紧并补测试。

拒绝一律写审计 `artifact.upload`（outcome=denied + 脱敏 reason；不记文件内容/文件名原文以外的敏感物，沿 §12.2 禁记项）；审计写失败 `503` 且不落字节/元数据（失败关闭，沿 P0-B/C1）。

### 3.5 限流

沿冻结 §5.0：principal 通用 120 req/min（C1 已有跨进程限流表复用，上传计入）；不新增合同外配额。单文件 50MB 硬上限 + spool 总量上限（§3.2）构成资源界；超频 `429` 带 `Retry-After`。

## 4. 迁移 008（仅非生产库，实施获批后执行）

1. `artifacts` 加列（均可空起步）：`owner_principal_id`（FK principals，ON DELETE SET NULL）、`idempotency_key`（String(128)）、`execution_id`（String(64)）、`uploaded_by_principal_id`（FK principals，SET NULL）。
2. 确定性回填：`owner_principal_id` 自所属任务复制（任务 owner 为 NULL 的历史行留 NULL、不臆造，与 006 纪律一致；此类行不经 ChatGPT 路径暴露）。`idempotency_key/execution_id/uploaded_by` 历史行留 NULL。
3. 唯一约束：部分唯一索引 `(task_id, idempotency_key) WHERE idempotency_key IS NOT NULL`（历史/ADMIN 行不参与）；索引 `(task_id, created_at)` 支撑列表分页。
4. 前向 `alembic upgrade head` 于一次性非生产 PG16 库；回滚 `alembic downgrade -1` 删列/索引（仅测试数据）；验收含 **up→down→up** 实测 + 回填正/负例（有 owner 任务回填、无 owner 留 NULL、重复键插入被拒）。已知遗留同 C1：全链 sqlite migration 在既有 005 失败（非 008 引入），008 的 sqlite 可逆性以 007 基线库为起点验证并如实标注。
5. 实施前以实测核对 007 基线 schema，差异写入交付报告；不触碰既有迁移 001–007。

## 5. 幂等与字节-元数据一致性

### 5.1 幂等（冻结 §8.1：范围 `task_id+idempotency_key`）

- 同键同 SHA256：重放返回原 Artifact `200`，不重复存字节、不新建行（审计记 replay）。
- 同键不同 SHA256：`409`（`idempotency_conflict`），原记录不变、新字节不落。
- 同键但任务已终态/租约已易主时重放：仍须先过七元组校验才可重放——幂等不绕过授权；校验不过按 §3.4 拒绝（不凭旧键换得假 200，与 C1 release 凭据纪律一致）。此点列为待复审确认项 Q2（§9）。
- 并发同键（双进程 barrier）：落库段任务行锁串行化 + 部分唯一索引兜底，恰一胜者 `201`、败者回读胜者行按同/异 SHA 返回 `200`/`409`；败者已写字节（若有）必须清理，存储中恰一份字节。不得靠无约束先查后插。

### 5.2 崩溃窗与孤儿清理

字节存储与 PG 事务无法原子提交，逐窗定版（不宣称恰好一次存储）：

| 崩溃点 | 结果与恢复 |
|---|---|
| 接收段/spool 中 | 无记录、无存储字节；spool 临时文件靠启动清理+TTL 回收 |
| 存储 put 后、元数据 commit 前 | 孤儿字节（无元数据行）：同请求重试以新 artifact_id 重走全程，旧孤儿由清理任务按「存储 key 无对应元数据行且超龄（如 1h）」回收并审计；清理只删无行引用者，绝不删有行字节 |
| commit 后、响应前 | 元数据+字节一致已落；客户端以同幂等键重试得 `200` 原 Artifact |
| 元数据在、字节丢失/损坏（存储侧故障） | 下载时 SHA256/大小校验发现 → `503` + 安全审计告警，不返回损坏字节（冻结 §12.3）；不自动删元数据 |

清理任务本批只交付可手动运行的回收函数/CLI + 测试证据；常驻定时部署不在授权内（与 scanner 同规）。

## 6. 关联补齐（最小范围）

1. **Result `artifacts[]` 校验**（`app/p0c_api.py` result 路径，行锁内）：每个引用须存在、绑定本 `task_id`、且 owner 与任务 owner 一致；任一不符 `422` 且结果不落库。空列表合法。先上传后引用（冻结顺序）；result 后补传因终态 `409` 不可能。
2. **ChatGPT 下载对齐 §5.14**：新增 `GET /chatgpt/v1/artifacts/{artifact_id}/download`（scope `artifacts:read-own`）：owner 校验 = 请求者 principal == Artifact `owner_principal_id` **且**与所属任务 owner 一致（不一致视为数据损坏 → `404` + 安全审计，§4.3）；流式返回字节，头 `Content-Type`（存储值）、`Content-Disposition: attachment; filename="<净化名>"`、`X-Artifact-Sha256`；非 owner/不存在统一 `404`；审计 `artifact.download`。既有 P0-B 列表/元数据路径保留兼容，列表项字段补齐 §5.10 形状（加 `task_id/content_type/created_at`，仍不含存储路径/桶名）；分页 `limit/cursor` 沿 §5.0（如本批不做分页须在交付报告明示偏差——建议本批做，成本低）。
3. ADMIN 旧路由与 Muse 租约只读列表行为不变；transfer 时 Artifact owner 冗余列随任务 owner 同事务更新（§4.4，P0-B transfer 路径补一行，含测试）。

## 7. 文件范围（实施时，全部在私有实现仓）

| 文件 | 变更 |
|---|---|
| `app/p0c_artifacts.py`（新增） | 上传端点、spool 接收、魔数复核、七元组+幂等落库、孤儿回收函数；下载端点或并入 `app/p0b_api.py`（实施时定，交付报告明示） |
| `app/models.py` | Artifact 加四列（§4） |
| `migrations/versions/008_p0c2_artifacts.py`（新增） | §4，可逆 down |
| `app/p0c_api.py` | result `artifacts[]` 绑定校验（§6.1） |
| `app/p0b_api.py` | 下载字节端点、列表字段/分页、transfer 同步 owner 列（§6.2/6.3） |
| `app/artifacts.py` / `app/storage.py` | 仅按需最小扩展（如按 key 枚举供孤儿回收）；不改后端选型、不改 ADMIN 旧路径语义 |
| `tests/test_p0c2_artifacts.py`（新增）+ `tests/pg_p0c_scenarios.py` 扩展 | §8 矩阵 |
| 交付仓 | 交付报告 + 脱敏源码快照 + evidence + manifest（沿 C1 固定 SHA 模式） |

不触碰：生产任何文件、`source_snapshot/`、既有迁移 001–007、CI workflow（仍 BLOCKED，不以本地结果冒充）。

## 8. 测试计划（实施获批后，原始输出入 evidence）

SQLite 层（`tests/test_p0c2_artifacts.py`）：

1. 基本流：running 上传 `201` 形状逐字段、字节回读 SHA 一致、owner/execution/上传者落盘；claimed 上传（Q1 裁定后定版）；result 引用已上传 Artifact 成功。
2. 七元组矩阵：错 owner→404、错 lease_id→409、旧 fencing→409、过期未接管→410、终态→409、cancel_requested→409、scope 不足/ChatGPT/ADMIN→403、合同外字段（含自拟 execution_id/owner/task_id）→422、缺字段→422。
3. 内容校验：零字节 422；50MB 边界（恰 50MB 成功、50MB+1 → 413 且无残留 spool/字节/行）；魔数矩阵正/负例（png/jpeg/pdf/zip/json/text 各一，声明与实测不符 415、可执行魔数伪装 text 415、非法 UTF-8 text 415、坏 JSON 415）；文件名路径穿越净化。
4. 幂等顺序：同键同 SHA 重放 200 同 artifact_id 且存储恰一份；同键异 SHA 409；不同任务同键互不干扰；终态/易主后重放按 Q2 裁定断言。
5. Result 引用：引用他任务/他人/不存在 Artifact → 422 结果不落；引用本任务成功。
6. 下载：owner 下载字节+三头断言；非 owner/不存在 404；owner 列与任务 owner 不一致（构造损坏行）404+审计；列表字段形状与分页。
7. 故障注入：存储 put 失败 → 503 无元数据行；元数据 commit 失败注入 → 字节被清理；孤儿回收函数删无行超龄字节、不删有行字节；审计写失败 503 且不落字节。
8. transfer 后 Artifact owner 列同步、新 owner 可下载、原 owner 404。

PostgreSQL 层（真实 PG16 临时库，`pg_guard.py` 隔离，场景编号续 PG-26 起）：

9. 并发同键同 SHA 双进程 barrier：恰一 201、一 200 同 artifact_id，元数据恰一行、存储恰一份字节。
10. 并发同键异 SHA：恰一 201、一 409，胜者字节与元数据 SHA 一致。
11. 上传与 cancel 竞态：cancel 先提交 → 上传 409 cancel_requested 无字节；上传先提交 → Artifact 落盘、随后 cancel 202 流程不受影响、result 竞态仍先提交者胜（C1 不变量不回退）。
12. 上传与租约回收竞态：A 上传接收中租约过期被 B 重领 → A 落库段被拒（409/410 按时序）无字节落盘，B 上传成功；A 迟到字节不覆盖。
13. 迁移 008 up→down→up + 回填正/负例 + 部分唯一索引负例（同 task 同键第二行被拒、NULL 键多行可共存）。
14. 大文件真实 HTTP 上传（50MB 边界经 HTTP 层，非直调函数）+ 客户端中途断开无残留。

CI 仍 BLOCKED、PG 覆盖如实标注范围；新增场景通过 ≠ 全覆盖 PASS。失败/未跑标 BLOCKED/PARTIAL，不以总 PASS 掩盖。

## 9. 待复审确认项（无其他新增决策点）

- **Q1**：`claimed` 未 ack 是否可上传（本提案按冻结 §7.2 字面允许；收紧为 running-only 亦可，裁定后测试定版）。
- **Q2**：幂等重放是否须先过现行七元组校验（本提案：须过，幂等不绕授权；若复审要求终态后同键同 SHA 仍可重放取回原 Artifact，按裁定改并明示授权含义）。
- **Q3**：下载字节端点+列表分页是否纳入本批（本提案纳入，§6.2；若复审要求 C2 只做上传，则下载对齐另批，P0-C 完成判定随之顺延——请明示）。

## 10. 安全、排除项与验收标准

- 安全：新增攻击面为 Muse 上传端点；全部经 P0-B principal 认证；越权统一 404；响应/列表不泄露存储路径、桶名、owner、lease 字段；审计成功与拒绝均记（`artifact.upload`/`artifact.download`，拒绝含匿名指纹）；禁记文件内容与凭据（§12.2）；下载强制 attachment 防内联渲染；无新秘密、无新付费 API、测试用独立测试凭据与临时存储目录。
- 排除项：§1 不包含清单；C2 实施本身（本提案复审+用户批准前不编码/不迁移/不部署）。
- 验收（实施获批后）：§8 全矩阵原始证据（SQLite 全套 + PG-26 起新场景）；API 与冻结 §5.10/§5.14/§5.15 逐行对账、偏差逐条列明；迁移 008 up→down→up 记录；交付仓固定 SHA + 脱敏快照 + manifest 后暂停等独立复审；CI BLOCKED、PG PARTIAL 如实标注；C1 已验收行为不回退（全套回归同跑）。
- 本提案通过后请明确批准 P0-C2 实施范围（或指出仍须修订项/Q1–Q3 裁定）；批准前仓库与环境保持不变。
