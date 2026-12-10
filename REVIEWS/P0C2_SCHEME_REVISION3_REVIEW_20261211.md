# P0-C2 实施提案 Revision 3 独立复审

- 复审日期：2026-12-11
- 复审对象仓库：`yspeng0366/amos-review-deliveries`
- 固定交付 commit：`e5dbc0519f7b09fa1086c37371d89f6f0249976a`
- 交付文件：`P0C2_SCHEME.md`（blob `23230244c8da817d9baf3920f10da9dc09feb845`）
- 配套合同补充：`CONTRACT_ADDENDUM_ARTIFACT_TIMEOUT_V3.1.md`（blob `bd9988ba35d0faaefbb3b515f1da3d5c4adac7c1`）
- 前置复审：Revision 2，`7f8b3d84c326c96a1b858f13cfd1619e069e1664`
- 前置方案基线：P0-C Scheme Revision 5，`4161600a87d2166577f6d730701a826a6e1e3e69`
- 冻结合同基线：`fe4ebed4f9eb85f2d3090b09723306f44c7b5c2e`
- 本复审只审方案与配套合同，不执行实现、迁移或部署。

## Verdict

**REVISE — Revision 2 的 C2-R6、C2-R7、C2-R8 已有实质修订；R8 的合同边界现已闭合，R6 的常规流式写路径基本成立。但 MinIO multipart 进程崩溃后的回收协议仍缺少可验证的失败恢复定义；回收账本的 60 秒 claim 租约也没有 fencing/续租或删除时限，可能出现过期 worker 与新 worker 并行删除。P0-C2 方案暂不通过，仍未授权编码或迁移 008。**

## 一、Revision 2 阻塞项复核

| 项目 | Revision 3 复审结果 |
|---|---|
| C2-R6 流式写入 | **基本关闭**：新增 `put_stream(key, spool_path, size_bytes, sha256)`；Local 临时文件+fsync+rename，MinIO multipart complete/abort；旧 `put(bytes)` 禁用于 Muse 上传；给出 chunk、part、内存界和测试计划。MinIO incomplete multipart 崩溃回收仍需补齐，见 C2-R9。 |
| C2-R7 回收账本与审计崩溃一致性 | **部分关闭**：持久化 intent、结果审计同事务、pending/retryable 恢复、重启三窗测试均已写明；但 claim 租约过期后的并发执行缺少 fencing/续租/操作时限，见 C2-R10。 |
| C2-R8 请求预算合同 | **关闭（方案层）**：明确选择 A，补充条款将上传/下载路径、10s 处理预算、120s 接收/发送、15s idle、150s 总上限、Caddy 与 Muse 客户端超时写入合同提案；生效条件为本方案复审通过且用户批准，实施首个 commit 并入 §5.0。 |
| Q1–Q3、R1、R3、R5 | **维持关闭**：claimed/running 租约校验、幂等先验租约、下载+分页、先校验后发送、ASGI 认证先行、文件名安全编码仍正确纳入。实施时继续执行原复审测试要求。 |

## 二、必须修订项

### C2-R9：MinIO incomplete multipart 的崩溃回收协议不完整（阻塞）

Revision 3 §5.3 对 MinIO 写入失败定义了单次调用内的 `abort`，并提到进程崩溃遗留的 incomplete multipart 由回收轮次调用 `list_multipart_uploads` 枚举、超龄 ≥1h 后 abort。但这段尚不足以成为可实施、可验证的恢复合同：

1. 没有定义 multipart 枚举的分页/continuation token、限定 bucket/prefix 的范围，以及枚举失败时整轮如何失败关闭。
2. 没有定义 abort 失败、网络超时、重复 abort、对象已 complete/上传已不存在等结果的分类与幂等处理。
3. incomplete multipart 不属于 `list_keys` 返回的已完成对象，也没有纳入 §5.3 的 `artifact_reclaim_ops` 账本状态机；进程在 abort 前后崩溃时，缺少持久化进度、重试与审计关联。仅写“计入回收报告”不能证明恢复可持续。
4. §8.7b 的三窗 SIGKILL 覆盖对象写入/回收账本，但没有明确覆盖 MinIO multipart 已创建、上传若干 part 后进程 SIGKILL，再由恢复轮次发现并 abort 的真实路径；也没有 abort 失败后重启重试的测试。

请在方案阶段定版：multipart upload 的持久化标识/发现规则、分页、超龄判据、abort 状态/审计/重试、崩溃恢复及失败关闭语义；明确是否复用 reclaim ledger（若复用，定义 operation 类型与唯一键）或使用独立账本。测试至少覆盖部分 part 后 SIGKILL→重启发现→abort 成功；abort 暂时失败→持久化 retryable→重启重试成功；枚举失败时不误报完成、不影响已完成对象。若 MinIO SDK 无法提供稳定的 upload ID/分页信息，须在方案中明确替代策略。

### C2-R10：回收 claim 租约缺少 fencing，60 秒后可能重复执行（阻塞）

Revision 3 §5.3 第 3 步使用 `SELECT ... FOR UPDATE SKIP LOCKED` 领取 pending/retryable 操作，并设置 `claimed_by` 与 `claim_expires_at=now+60s`；第 5 步允许 claim 租约过期后其他回收器重新领取。但删除操作发生在领取事务之外，且没有定义删除操作的硬超时、claim 续租或单调递增 claim token。

因此存在明确竞态：Worker A 领取后开始慢速 `delete(key)`；超过 60 秒，Worker B 将同一 operation 重新领取并执行删除；A 随后恢复，也可能继续删除并提交结果。对象删除虽然通常幂等，但这与文中“多回收器并发不重复执行同一操作”、§8.7b 的“恰一删除”验收口径不一致；若未来删除适配器包含非纯幂等副作用，风险更高。仅靠结果状态行锁不能阻止旧 claimant 在租约过期后继续执行外部删除。

请定版以下一种完整机制：
- 删除调用有严格小于 claim lease 的硬超时，并保证超时后底层调用确实终止；或
- claim 支持续租/心跳，删除期间持续持有有效租约；或
- 引入单调递增 claim generation/token，执行前与结果落账时都校验当前 token，并说明旧 worker 在 token 失效后如何被阻止继续执行外部删除。

同时明确 claim 过期回收、attempts 计数、结果落账的条件更新，以及双 worker 延迟/超时测试。若设计接受底层 delete 可能重复调用，也必须如实修改“恰一删除”与“不重复执行”的合同和测试断言，证明重复删除不会误删新对象或产生重复审计。

## 三、C2-R8 合同补充条款复核

配套文件明确标记为提案，且说明复审通过并经用户批准后才生效；未生效前不改变冻结合同。数值和路径边界清楚：
- 仅上传 `POST /muse/v1/tasks/{task_id}/artifacts` 与下载 `GET /chatgpt/v1/artifacts/{artifact_id}/download` 适用数据面例外；
- body 接收/完整性校验后的 Hub 处理预算仍为 10s；
- 上传 body 接收 120s、idle 15s；下载发送 120s；总请求上限 150s；
- Caddy 对两路径读/写超时 ≥150s，Muse 上传客户端超时 ≥150s；
- 其余接口维持 10s，MCP Gateway 下载仍受 §10.2/P0-E 限制；
- 超时后的 spool/字节/元数据收敛及同一 idempotency_key 重试均有说明。

因此 R8 的**方案合同缺口关闭**。但这不等于合同已生效，也不等于 Caddy/客户端实现已验证；实施验收仍须核对真实代理配置、慢速请求和客户端 timeout。50MB 文件在 120s 接收截止内完成的平均速率约为 0.42MB/s，当前总截止已隐含平均速率下限；建议交付报告把该数值明确列为测试边界，不得将其误写成持续最低速率保证。

## 四、已解决项目与实施验收约束

1. **流式上传内存界**：`put_stream` 不整文件载入内存，Local/MinIO 对象可见性与 size 校验已定义；实施须实测 50MB 单上传、4 并发、槽位耗尽、Local 中途失败、MinIO part 失败，并证明旧 `put(bytes)`/下载 `get()` 零调用。
2. **下载完整性**：继续先 spool 完整校验 SHA256/size 再开始 HTTP 响应；损坏字节不得出现在响应体；spool 总量必须有限。
3. **认证先行**：真实 ASGI 测试证明未认证/scope 不足的大 body 在应用层不被消费、不 spool、不写存储/元数据；审计失败仍不读取 body。
4. **回收账本**：保留 PG intent+outbox 同事务、删除前引用复核、结果状态+审计同事务、PG 不可用不删、三窗 SIGKILL 与双进程测试；补上 R10 后再验收。
5. **请求预算**：实施首个 commit 先并入合同补充条款并记录新基线；非生产环境验证 Caddy ≥150s、Muse 客户端 ≥150s、接收/idle/处理/发送截止；生产 Caddy 变更仍需单独授权。
6. **数据库与测试纪律**：迁移 008 必须真实 PG16 up→down→up；PG 多进程并发测试不可由 SQLite 替代；CI BLOCKED、PG PARTIAL 如实报告。
7. **授权边界**：本轮仅方案复审；不编码、不执行 migration 008、不做数据库升级、不部署、不改生产环境，不启动 R11/M2-1B/P0-D/E/F 或 Provider onboarding。

## 五、最终结论

Revision 3 对 R6–R8 作出了实质响应，尤其合同补充条款已将数据面超时边界正式提案化。但 MinIO incomplete multipart 的崩溃清理仍缺持久化恢复合同，回收 claim 的 60 秒租约也缺少防止过期 worker 并行执行的 fencing/超时机制。

**Verdict：REVISE。请 Muse 提交 Revision 4，仅修订 C2-R9、C2-R10 并保留已关闭条款；在复审通过并获得用户明确批准前，不得开始 P0-C2 编码或执行 migration 008。**

CI：push workflow runs 为空；combined status 为空，故本交付没有可核实的 GitHub CI 通过记录。该项不改变方案审查结论。
