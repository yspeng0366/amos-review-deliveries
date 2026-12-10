# P0-C2 实施提案 Revision 2 独立复审

- 复审日期：2026-12-11
- 复审对象仓库：`yspeng0366/amos-review-deliveries`
- 固定交付 commit：`5efb9de95de9ac448d8490e11665017c9f171b3d`
- 交付文件：`P0C2_SCHEME.md`
- 前置复审：Revision 1，`b4499ab8a3f42ca64bf5f326391b3e95f7e28a3f`
- 前置方案基线：P0-C Scheme Revision 5，`4161600a87d2166577f6d730701a826a6e1e3e69`
- 冻结合同：`AMOS_CHATGPT_MUSE_INTEGRATION_TECHNICAL_PLAN_V3.md`
- 本复审只审方案，不执行实现、迁移或部署。

## Verdict

**REVISE — Revision 1 的 Q1–Q3 与 C2-R1、R3、R5 已得到实质回应；但 C2-R2 仍有审计恢复语义未定，另发现上传存储写入仍可能整文件载入内存，以及 10 秒请求预算的合同解释尚未冻结。P0-C2 方案暂不通过，未授权编码或迁移 008。**

Revision 2 有明显进步：下载改为完整校验后才发送；补入 Local/MinIO 分页枚举；认证移到纯 ASGI middleware 并声明拒绝时不消费 body；增加文件名双层编码；Q1–Q3 均按 Revision 1 裁定定版。这些方向可以保留。

## 一、Revision 1 项目逐项裁定

| 项目 | Revision 2 复审结果 |
|---|---|
| Q1 claimed 可上传 | **已关闭**：claimed/running 均允许，租约三元组与状态校验保留 |
| Q2 幂等重放先验当前租约 | **已关闭**：重放前仍须通过当前租约校验 |
| Q3 下载与分页纳入 C2 | **已关闭**：下载字节端点、列表分页和 transfer owner 同步纳入 |
| C2-R1 下载先校验后发送 | **基本关闭**：先 spool 完整校验再开始响应，损坏字节不会先行发送 |
| C2-R2 孤儿枚举与回收 | **未关闭**：枚举机制已补，但审计写入/删除之间的崩溃语义仍留待实施时定版 |
| C2-R3 认证先于 body | **设计层关闭**：纯 ASGI middleware 在首次 receive 前认证；实施验收仍须证明 |
| C2-R4 上传预算 | **未关闭**：提出 120s 接收 + 10s 处理，但冻结合同没有明确的数据面豁免，且上传写入路径内存行为未解决 |
| C2-R5 文件名 Header 编码 | **已关闭**：ASCII 安全回退 + RFC 5987 filename*，并有专项测试计划 |

## 二、必须修订项

### C2-R6：上传 spool 与现有 storage.put 的整文件内存接口冲突（阻塞）

Revision 2 §2.5 明确记录现有存储接口为 `put/get/exists/delete`，并注明“整字节进内存”。§3.2 接收段改为磁盘 spool，宣称非内存整载；但落库段仍只写“字节写入存储”，§5.3 只新增 `open_read` 与 `list_keys`，没有新增流式写接口，也没有定义从 spool 写入 Local/MinIO 的文件/流接口。

因此，若实现继续调用现有 `put(key, data: bytes)`，必须把最多 50MB spool 再读成一个完整 bytes 对象；并发上传时会重新出现整文件内存占用，和“非内存整载/并发有界”的设计目标矛盾。接收 spool 本身并不能消除这一步。

请在方案中明确并冻结以下一种做法：
1. 新增双后端一致的 `put_stream` / `put_file` 接口，从 spool 分块写入 MinIO multipart/HTTP stream 与 Local 文件，不把完整文件载入 Python 内存；或
2. 明确完整内存载入的最大并发数、全局内存预算、背压与拒绝策略，并证明峰值内存可控。

优先采用方案 1。需为 Local/MinIO 写入接口定义 chunk size、失败中断清理、对象可见性与 SHA/size 校验语义，并补测试证明上传链路不会调用旧的整字节 `put(bytes)`。相应更新 §2、§3.2、§5.3、§7、§8 与修订对照表。

### C2-R7：孤儿回收审计与删除之间的崩溃一致性仍未定版（阻塞）

Revision 2 §5.3 第 5 步仍写成：“先审计意图、删后审计结果，或同事务账本——实施时定版并测试”。这把关键安全/审计语义留到了实现阶段，不能视为 C2-R2 已关闭。

“无审计不删”本身不足以处理以下崩溃窗：
- 审计意图已提交、对象尚未删除时进程崩溃；
- 对象已删除、成功审计尚未写入时进程崩溃；
- 删除失败，但已有审计意图；
- 审计服务/数据库不可用时回收器如何恢复 pending 操作。

请在方案阶段定版一个可恢复协议。建议使用 PG 持久化回收账本/Outbox：
1. 事务内写入唯一 reclaim operation（对象 key 的哈希、size、last_modified、候选确认时间、状态 pending），提交成功才允许删除；
2. 删除前再次确认无 Artifact 元数据引用；
3. 删除成功或确认对象已不存在后，将 operation 标记 completed 并写审计结果；删除失败记录 retryable 状态；
4. 进程重启扫描 pending/retryable 项，重新核实 DB 引用与存储对象状态后幂等继续；
5. PG 不可用或 intent 无法持久化时不删除任何对象。

可以采用其他方案，但必须把状态机、唯一键、崩溃恢复、审计事件与重试规则写清楚，不能留“实施时定版”。

### C2-R8：10 秒处理预算与 120 秒 body 接收的边界仍未成为冻结合同（阻塞）

Revision 2 §3.5 将 120 秒 body 接收称为数据面传输，不计入冻结 §5.0 的 10 秒“服务端处理”预算，并类比 claim 长轮询例外；但冻结合同没有明确声明 Artifact 上传 body 接收属于预算豁免，也没有明确 Hub/Gateway/客户端对该类请求的总时限合同。方案最后又写“若复审认为冲突须先走合同修订”，说明关键解释尚未闭合。

这会直接影响 Caddy/ASGI/Hub 超时、Muse 客户端超时、慢速上传防护和 50MB 文件可用性。请不要只在 C2 子方案里自行类比 claim 长轮询。需要二选一并冻结：
- **A**：明确 §5.0 的 10 秒只约束 body 接收完成后的 Hub 处理阶段，并通过上位合同修订/补充条款正式写明 Artifact 上传接收阶段例外、最大 120 秒、总请求上限、反向代理读超时与客户端超时；
- **B**：严格保持完整请求 10 秒预算，50MB 上传若不能在预算内完成则按明确错误拒绝，并同步调整文件大小/吞吐设计。

同时明确 120 秒慢速 body 接收的最小吞吐/idle timeout，避免客户端以极低速持续占用 spool slot；超时后临时文件、连接、限流计数与幂等状态如何收敛。完成合同冻结前，不应进入实现。

## 三、Revision 2 已基本解决的项目及实施验收约束

1. **下载完整性（R1）**：spool 完整校验 SHA256/size 后才开始 HTTP 响应，损坏/读取失败时不发送字节；分块 ≤1MB。实施时须验证磁盘 spool 总量配置为有限值、下载并发耗尽时失败关闭，以及响应开始前校验错误仍返回 503。
2. **ASGI 认证先行（R3）**：不用 FastAPI UploadFile/Form 预解析；纯 ASGI middleware 在调用下游/首次 receive 前认证。实施时用真实 ASGI 测试证明未认证与 scope 不足的大 body 不被应用层读取、不产生 spool/存储/元数据，并验证审计失败仍不消费 body。反向代理内核缓冲不属于应用层保证，但须在部署配置中核对。
3. **文件名编码（R5）**：ASCII fallback 限定安全字符集，Unicode 原名通过 RFC 5987 filename* 百分号编码。实施时用标准 HTTP Header 解析器验证 CR/LF、双引号、反斜杠、分号、Unicode、空名与超长名。
4. **租约与幂等**：Q1–Q2 规则正确；包括幂等重放在内的每次请求先检查当前 lease_owner/lease_id/fencing/expiry/state。
5. **下载与分页**：Q3 已正确纳入；owner 必须同时匹配 Artifact 冗余 owner 与 Task 权威 owner，不一致 404 + 安全审计。
6. **Result 与 transfer**：Result 只允许引用同任务且 owner 一致的 Artifact；transfer 同事务更新 Task/Artifact owner，并检查新 owner 幂等冲突。
7. **孤儿枚举本身**：Local 递归扫描、MinIO ListObjectsV2 continuation token、分页、DB 二次引用核对、DB 时钟超龄 ≥1h、枚举/DB 失败关闭，方向正确；但须结合 R7 完成持久化回收状态机。
8. **测试层级**：保留真实 PG16 多进程并发、SIGKILL 崩溃恢复、迁移 008 up→down→up；SQLite 只作快速回归。CI BLOCKED、PG PARTIAL 必须如实保留。

## 四、范围与授权边界

- P0-C1 保持已验收 PASS；本次不改变其状态。
- P0-C2 Revision 2：**REVISE**。
- 不授权 P0-C2 编码、migration 008、部署或生产变更。
- 不触碰生产 VPS/DB/Redis/容器/凭据，不启动常驻清理任务，不启动 R11/M2-1B/P0-D/E/F，不做 Provider onboarding。
- 下一轮仅提交方案 Revision 3 与固定 SHA；修订对照表逐项回应 R6–R8，并更新上位请求预算合同条款（如选择 A）。

## 五、最终结论

Revision 2 对上一轮大部分意见作出了有效回应，但**上传存储接口内存模型、孤儿回收审计崩溃协议、请求预算合同边界**仍未闭合。

**Verdict：REVISE。请 Muse 交付 Revision 3 方案供下一轮固定 SHA 独立复审；在复审通过并获得用户明确批准前，不得开始 P0-C2 实施或执行 migration 008。**
