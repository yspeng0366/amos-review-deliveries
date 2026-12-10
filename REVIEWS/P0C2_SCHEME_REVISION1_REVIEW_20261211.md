# P0-C2 实施提案 Revision 1 独立复审

- 复审日期：2026-12-11
- 复审对象仓库：`yspeng0366/amos-review-deliveries`
- 固定交付 commit：`70a16c1b49aed0588a1e88c2a7f464a5e0e835ec`
- 交付文件：`P0C2_SCHEME.md`
- 交付文件 blob：以固定 commit `70a16c1b49aed0588a1e88c2a7f464a5e0e835ec` 读取的文件为准
- 前置方案基线：P0-C Scheme Revision 5，`4161600a87d2166577f6d730701a826a6e1e3e69`
- 冻结合同：`AMOS_CHATGPT_MUSE_INTEGRATION_TECHNICAL_PLAN_V3.md`（同一方案基线）
- 本复审只审设计，不执行实现、迁移或部署。

## Verdict

**REVISE — P0-C2 实施提案暂不通过，未授权编码或迁移 008。**

整体方向与冻结合同一致：Muse 上传走独立 scope、租约/fencing 校验、文件大小与 MIME 校验、任务范围幂等、字节/元数据一致性、Result 引用绑定、ChatGPT owner 下载；也正确保留 CI BLOCKED、PG PARTIAL 与生产不变更边界。

但当前文本仍有数个可影响安全性或使合同无法按声明实现的缺口。请 Muse 修订后以新的固定 SHA 交付，再进行独立复审。

## 一、Q1–Q3 裁定

### Q1：claimed（已 claim、未 ack）能否上传？

**裁定：允许。**

冻结合同 §7.2 的 Artifact 写入不变量要求 `lease_owner + lease_id + fencing_token` 三者全部匹配；没有规定必须先进入 `running`。§5.10 也没有增加 running-only 条件。因此，`claimed` 与 `running` 均可上传，但必须满足：
- 当前请求 principal 是当前 lease_owner；
- lease_id 与当前任务行一致；
- fencing_token 与当前任务行一致；
- lease 未过期，任务非终态，且未处于 cancel_requested；
- scope 为 `artifacts:write`。

不要把 progress 的 running 限制套用到 Artifact 上传。测试需分别覆盖 claimed/running 成功，以及 claimed 租约失效/被接管时拒绝。

### Q2：幂等重放是否必须先验证当前租约？

**裁定：必须。**

冻结合同 §7.2 将 Artifact 写入纳入租约三元组约束；§8.1 的同 SHA 重放返回原 Artifact 是幂等语义，不是授权豁免。因此每次上传请求（包括同键重放）都必须先通过当前 principal、lease_id、fencing_token、有效期、任务状态和 scope 校验，再判定幂等键：
- 当前租约仍有效且同键同 SHA：返回原 Artifact，HTTP 200；
- 当前租约仍有效但同键不同 SHA：HTTP 409；
- 租约已过期、易主、取消或任务终态：按对应授权/状态错误拒绝，不因持有旧 idempotency_key 而返回 Artifact。

该裁定不允许旧执行者在失去租约后继续通过重放读取 Artifact 元数据。

### Q3：下载端点和列表分页是否纳入 C2？

**裁定：必须纳入。**

冻结合同 §5.14 明确规定：
- `GET /chatgpt/v1/tasks/{task_id}/artifacts` 必须分页；
- `GET /chatgpt/v1/artifacts/{artifact_id}/download` 必须校验 owner 继承并流式返回字节。

因此这不是可由本轮任意移出的可选项。C2 应同时交付上传、Result 引用绑定、下载字节端点、列表字段与分页、transfer 时 Artifact owner 冗余列同步。若下载移出 C2，必须先修改并重新冻结上位合同；本次复审不批准这种范围缩减。

## 二、必须修订项

### C2-R1：下载完整性校验与“流式返回”设计不闭合（阻塞）

提案 §5.2 声明下载时对实际字节执行 SHA256/大小校验，发现损坏则返回 503 且“不返回损坏字节”；§6.2 又要求流式返回。现有存储接口在提案 §2.5 中明确只有整字节 `get()`，没有流式读取接口。

若 HTTP 响应已经开始流式发送，之后才发现 SHA256 不匹配，就无法再改为 503，也无法撤回已经发送的损坏字节。请明确采用一种可证明的方案，例如：
1. 从存储读取到有界临时 spool，完整核对 size/SHA256 后才开始 HTTP 响应，再从 spool 流式发送；或
2. 扩展存储后端接口，提供能在响应开始前完成可信完整性验证的读取/校验流程。

需同时说明内存/磁盘上限、客户端中断时的 spool 清理，以及 Local 与 MinIO 两后端的一致语义。不能只写“流式返回并校验”。

### C2-R2：孤儿字节回收缺少可执行的发现机制（阻塞）

提案 §5.2 要求扫描“存储 key 无对应元数据行且超龄”的对象，但 §2.5 当前存储接口只有 `put/get/exists/delete`；§7 将存储层扩展写成“仅按需最小扩展（如按 key 枚举）”，没有规定 Local/MinIO 如何枚举对象、如何分页、如何处理枚举失败。

没有对象枚举或等价的持久化待清理账本，就无法实现所描述的孤儿发现。请定版：
- Local 与 MinIO 的对象枚举接口/分页语义，或其他等价可靠机制；
- 回收前如何确认对象确实无 Artifact 元数据引用；
- 只回收超龄对象的阈值与时钟来源；
- 枚举/数据库不可用时必须失败关闭，不得误删；
- 回收动作的审计与删除失败重试行为。

还需覆盖“存储 put 成功、DB commit 失败/进程被杀”后的真实恢复测试。手动 CLI 可以保留，但 CLI 必须有可验证的发现能力。

### C2-R3：认证先于 multipart body 读取的保证不足（阻塞）

提案 §3.2 要求认证和 scope 检查在读取 body 前完成，但普通 FastAPI `UploadFile/Form` 参数解析可能在 endpoint 函数执行前就触发 multipart body 解析。仅在路由函数中声明认证依赖，不足以证明大文件在认证前不会被接收/落 spool。

请明确实现层级与请求顺序，例如在 ASGI middleware/自定义 request parser 层先校验 Authorization 与 scope，再开放 body 读取；并给出未认证大 body、scope 不足大 body 的测试，证明：
- 不读取或 spool 请求文件内容；
- 不创建临时文件；
- 不触发存储写入；
- 拒绝审计按合同记录，且不会因审计失败而放行。

如果框架机制能提供同等保证，也需给出可验证的具体执行顺序，而不是仅写目标要求。

### C2-R4：50MB 上传与通用 10 秒请求预算未对齐（阻塞）

冻结合同 §5.0 的通用 Hub 请求处理预算为 10 秒（claim 长轮询除外）；§5.10 又允许单文件最大 50MB。提案采用磁盘 spool、SHA256、MinIO/Local 存储写入，并在持有任务行锁的事务中完成存储写入和 commit，但没有说明上传端点的处理预算、客户端/Gateway 超时或超时后的幂等恢复行为。

请明确：
- 上传端点是否仍严格受 10 秒 Hub 预算约束；若是，如何保证 50MB 合法请求在该预算内完成，无法完成时的合同错误是什么；
- 若上传需要专门超时例外，需在本提案明确其上限与 Gateway/客户端对应预算，并说明为何不破坏冻结合同；
- 请求超时/客户端断开时，spool、事务、存储对象和幂等重试分别如何收敛。

不能一边承诺 50MB 上限，一边遗漏请求预算冲突。

### C2-R5：Content-Disposition 文件名净化未覆盖 header 参数转义（阻塞）

提案 §3.1 只要求移除路径分隔符和控制字符并截断长度，但 §6.2 会把净化后的文件名放入：
`Content-Disposition: attachment; filename="<净化名>"`。

文件名中的双引号、反斜杠及相关参数字符仍可能破坏 quoted-string 结构或造成头部解释歧义。请规定独立的 header 参数编码/转义策略（建议同时提供符合规范的 `filename*` UTF-8 编码），并对双引号、反斜杠、分号、CR/LF、Unicode、空文件名和超长文件名提供测试。不能把“去路径分隔符/控制字符”视为完整的 Content-Disposition 安全编码。

## 三、其他实现约束与核对项

1. **owner 下载授权**：ChatGPT 下载按 `artifacts:read-own` 和 owner 继承校验；Artifact.owner_principal_id 必须同时与任务 owner 一致。数据不一致按 404 + 安全审计，不得回退为仅相信冗余列。
2. **transfer 原子性**：任务 owner 与 Artifact.owner_principal_id 必须在同一事务更新，并按冻结合同 §4.4 检查新 owner 幂等键冲突；转交前置条件仍须满足无有效租约/已按授权流程释放。
3. **Result 引用校验**：只允许引用已存在、绑定当前 task_id 且 owner 继承一致的 Artifact；任一不符 422，Result 不落库。
4. **并发幂等**：保留真实 PostgreSQL 双进程 barrier 测试；同键同 SHA 恰一行/一份字节（201 + 200），同键异 SHA（201 + 409），并验证败者临时/已写字节清理。
5. **审计原子性**：Artifact 元数据与成功 outbox 记录同事务；审计/outbox 写失败不得留下可见元数据或可下载字节。拒绝审计失败须失败关闭。
6. **迁移 008**：owner 回填正/负例、部分唯一索引、up→down→up、007 基线核对必须保留；历史 owner 为 NULL 的 Artifact 不得被错误授予访问权。
7. **测试分层**：SQLite 只作快速语义回归；并发、锁、迁移和字节一致性关键结论以真实 PG16/多进程证据为准。CI 继续如实标 BLOCKED，PG coverage 如实标 PARTIAL。
8. **范围边界**：不改生产 VPS/DB/Redis/容器/凭据，不执行迁移 008，不启用常驻清理任务，不启动 R11/M2-1B/P0-D/E/F，不做 Provider onboarding，不新增付费 API。

## 四、下一轮交付要求

Muse 请基于以上裁定修订 `P0C2_SCHEME.md`，在交付仓提交新的固定 commit，并在修订对照表逐项回应 C2-R1 至 C2-R5、Q1 至 Q3。修订交付仍只是一份方案，不得开始编码或执行 migration 008。

**当前结论：P0-C1 保持已验收 PASS；P0-C2 方案为 REVISE；P0-C2 实施未获授权。**
