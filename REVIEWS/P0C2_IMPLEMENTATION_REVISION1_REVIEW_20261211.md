# P0-C2 实施 Revision 1 独立复审

- 复审日期：2026-12-11
- 交付仓：yspeng0366/amos-review-deliveries
- 固定交付 commit：4eef19de2fd8efd1e8d5c62131ee3bb5f9214f4d
- 交付报告：P0C2_DELIVERY_REPORT.md（blob 030dc6102b7f87e850159047e7e549555318d14b）
- 实现快照 HEAD：a54f701（父提交 ba14132）
- 方案基线：P0-C2 Revision 5，d0b4b3a013ab9c04a6e2987e5293f12283f65c50
- 方案复审：PASS，报告 commit 87c9058950fbc75c8b804940892c097814b2449e
- 用户授权：本轮非生产实施已获批准；本次不触碰生产环境。
- 复审范围：固定 SHA 的交付报告、源码快照、迁移、测试及证据清单。

## Verdict

**REVISE — P0-C2 实施尚未达到验收标准。**

实现已覆盖大部分主路径，报告中的 SQLite/PG 测试数量与明确标注的 CI/MinIO 缺口总体如实呈现。但固定快照中仍存在超时合同未落实、流式内存界被 JSON 校验绕过、回收外部副作用前缺少租约有效性复核、MinIO 枚举安全性缺陷等问题；此外，PG-29 并非交付报告所称的真实双 Worker 测试，内存与超时测试也未覆盖方案要求的判据。

本结论不否定已通过的测试；但这些测试不能覆盖或抵消下列阻塞项。请修订后以新的固定 SHA 交付复审。

## 一、阻塞项

### C2-I1：Artifact 请求总时限与下载发送时限未实现

**定位：** impl-snapshot/app/p0c_artifacts.py，UploadAuthMiddleware.__call__、upload_artifact、download_artifact。

发现：

1. TOTAL_DEADLINE 被定义，但源码没有实际使用它。中间件只对 request body receive 实施 RECEIVE_DEADLINE 与 IDLE_TIMEOUT。
2. 上传处理预算 PROCESS_BUDGET 在存储写入后、Artifact 元数据与审计提交前检查。DB commit/audit commit 不受该预算约束，不能证明 10 秒处理阶段或 150 秒总请求上限。
3. 下载端点先校验后返回 FileResponse，但没有实现合同规定的 120 秒下载字节发送截止，也没有 150 秒总请求截止。
4. PG-32 只断言四个 timeout 常量值，没有对慢速滴流、idle 超时、处理超时或下载发送超时进行故障注入。

**修订要求：**

- 对上传和下载两条指定路径实现可验证的总截止时间；上传 body 接收 120s、idle 15s、处理 10s、总计 150s，下载发送 120s、总计 150s。
- 处理预算必须覆盖方案/合同定义的完整处理阶段，包括必要的存储、元数据和审计提交；不能在 commit 前提前停止计时。
- 下载发送超时/客户端断开后必须清理校验 spool；上传超时/断开必须清理临时 spool，且不得产生半可见元数据。
- 新增真实 HTTP 层慢速滴流、idle、处理超时、下载发送超时与断开测试；测试截止可缩短，但必须断言资源清理和 DB/存储最终状态。

### C2-I2：JSON 内容校验违反有界内存合同

**定位：** impl-snapshot/app/p0c_artifacts.py，check_content()。

application/json 分支使用 f.read().decode("utf-8") 后一次性 json.loads。50MB 文件会被整体读入内存，JSON 解析还会产生额外对象内存；这违反方案 §5.3 的“任何时刻不把完整文件载入 Python 内存”及 §8.7c 的流式内存界。当前 test_streaming_memory_and_no_legacy_put 只上传 5MB，且仅打印 tracemalloc 峰值，没有断言峰值阈值；也没有覆盖 50MB JSON 或 4×50MB 并发。

**修订要求：**

- JSON 校验改为增量/流式解析，或明确调整支持的 JSON 大小并先修订上位合同；不得对 50MB JSON 做整文件读取。
- 对所有允许 MIME 路径核验峰值内存与文件大小无关，覆盖 JSON、text 与二进制。
- 增加 50MB 单上传峰值增量 <16MB 的断言，以及 4×50MB 并发有界测试；同时验证旧 put(bytes)/get() 零调用。
- 当前 5MB 测试不能作为 §8.7c 通过证据。

### C2-I3：回收器未在外部副作用前重新确认 claim 仍有效

**定位：** impl-snapshot/app/reclaim.py，run_reclaim()。

当前流程领取 claim、读取操作行、复核 Artifact 引用，随后启动心跳线程；心跳线程首次等待 heartbeat_seconds（默认 15 秒）后才执行第一次续租，主线程则立即调用 execute_external()。在领取后暂停、DB 引用复核耗时或调度延迟导致租约已过期的情况下，旧 worker 仍可能发起新的 delete/abort；即使 B 已接管，A 也没有在外部调用前执行即时 fencing/租约剩余时间检查。

方案 §5.3 第 3 步明确要求：外部调用发起前复核当前 claim 剩余租约 >25 秒；不足则先续租，续租失败不得发起外部调用。心跳 rowcount=0 后也必须阻止该 worker 新发起操作。当前实现未落实这一前置门禁。

**修订要求：**

- 每次外部 delete/abort 前，以 DB clock_timestamp() 在条件更新/锁保护下验证 op_id、claimed_by、claim_generation、未决状态、未过期租约及剩余时间 >25s。
- 续租失败、租约已过期、claim 已被接管时，不得新启动子进程/线程执行外部操作。
- 心跳线程需向执行线程传播失权状态；不能只 break 心跳循环而任由主线程继续。
- 新增确定性测试：A claim 过期后、B 接管前后分别恢复 A，断言 A 不会启动外部操作；B 可接管并完成。保留结果落账 rowcount=0、无重复结果审计断言。

### C2-I4：PG-29 不是真实双 Worker 进程测试，交付报告表述不准确

**定位：** impl-snapshot/tests/pg_p0c2_scenarios.py，PG-29。

PG-29 在一个测试进程中依次调用 claim_op(workerA)、sleep、heartbeat(workerA)、settle_op(workerA)，再调用 claim_op(workerB) 和 settle_op(workerB)。它确实使用真实 PG 的 clock_timestamp() 验证同代过期与新 generation 接管，但没有启动两个独立 Worker 进程，也没有验证跨进程心跳/领取/结果落账竞态。交付报告将 PG-29 描述为“R11 dual-worker”，超出了实际证据。

**修订要求：**

- 改为两个独立 OS 进程连接同一临时 PG16 数据库；通过 barrier 控制 A 领取、暂停/过期、A 恢复、B 接管与落账的顺序。
- 验证 A 的 heartbeat 与三种结果迁移均 rowcount=0、状态不变、无结果审计；B generation+1 接管并完成，结果审计恰一条。
- 另测 B 已接管后 A 旧 generation 迟到结果。
- 交付报告准确区分“单进程顺序 SQL 场景”与“多进程并发场景”，不能继续将前者称为 dual-worker。

### C2-I5：MinIO XML 枚举未解码对象 Key，可能把有效 Artifact 当作孤儿删除

**定位：** impl-snapshot/app/storage.py，MinioStorage.list_keys() 与 list_incomplete_multipart()。

当前实现用正则提取 S3 XML 中的 <Key> 文本，没有进行 XML entity 解码。上传文件名由 sanitize_filename() 清理路径和控制字符，但允许 & 等 XML 特殊字符；S3 XML 会将其编码为 &amp;。数据库中的 storage_key 是原始字符，而枚举得到的 key 是实体编码文本，引用集合匹配失败。超龄后该有效对象可能被回收器误判为无引用并删除。

**修订要求：**

- 使用标准 XML parser 解析 S3 ListObjectsV2/ListMultipartUploads 响应，正确处理 entity、Unicode 与 XML 特殊字符。
- 增加包含 &、<、>、Unicode 文件名的真实 MinIO/协议测试；已被 Artifact 行引用的对象不得进入候选集或被删除。

### C2-I6：MinIO 分页响应缺失 continuation marker 时未失败关闭

**定位：** impl-snapshot/app/storage.py，MinioStorage.list_keys() 与 list_incomplete_multipart()。

当响应声明 IsTruncated=true，但缺少 NextContinuationToken 或 NextKeyMarker/NextUploadIdMarker 时，当前代码将 cursor 设为 None。上层 run_reclaim() 会把这视为枚举结束并继续回收，而不是把本轮标记 incomplete 并停止。这违反方案要求的“任一页枚举失败，整轮零删除零 abort”。

**修订要求：**

- IsTruncated=true 但续页 marker 缺失/格式无效/重复不前进时，抛出枚举错误；不得返回正常终止 cursor。
- 为对象与 multipart 两类枚举分别增加缺失 marker、重复 marker、坏 XML、跨页遗漏测试；确认任一错误均导致整轮零 delete、零 abort、报告 incomplete。

## 二、未完成验收项与证据缺口

### 1. 真实 MinIO：BLOCKED

交付报告如实说明真实 MinIO 不可用，multipart/list/abort 仅以 in-memory S3-semantics fake 验证。方案 §8.7b 明确要求真实 MinIO 至少跑一次“创建 multipart、上传至少一个 part 后 SIGKILL、分页枚举、abort 与恢复”场景。该项仍 BLOCKED，不能视为实现验收通过。

修订交付需提供真实 MinIO 证据；若环境确实不可用，必须继续标 BLOCKED，不得以 fake 替代 PASS。

### 2. 流式内存测试不足

当前测试为 5MB 单上传、无峰值断言；缺少 50MB 峰值阈值及 4×50MB 并发界限。与 C2-I2 合并修复后重跑并保存原始输出。

### 3. MinIO 分页测试不足

Fake MinIO 测试仅创建一个 incomplete multipart；虽调用 page_limit=1，但没有两条以上记录形成真实 continuation 翻页，不能证明双 marker 多页续读正确。修复 C2-I5/I6 后增加至少两页对象与 multipart 数据，并覆盖真实 MinIO 路径。

### 4. CI：BLOCKED

固定交付 commit 4eef19de2fd8efd1e8d5c62131ee3bb5f9214f4d 的 push workflow runs 为空，combined status 为空。没有可核实的 GitHub CI 通过记录。保持 BLOCKED，如实说明原因；本复审不将其伪装为 PASS。

## 三、已核验且可保留的实现/证据

以下项目在固定快照中已看到相应实现或测试，修订时应保留：

- 上传纯 ASGI middleware 在 body receive 前进行 principal/scope 检查；上传七元组校验、claimed/running 规则与幂等重放前租约校验已实现。
- Artifact 上传采用 spool、增量 SHA256、50MB 文件大小检查；Local put_stream 使用临时文件、fsync、原子 replace；MinIO multipart 按 8MB part 写入。
- Migration 008 增加 Artifact owner/idempotency/execution/uploader 字段、部分唯一索引与 reclaim ledger；交付报告提供 PG16 up→down→up 记录及 legacy owner 回填证据。
- Result artifacts[] 在任务锁内校验 Artifact task/owner 绑定。
- ChatGPT 下载先 spool 完整校验 SHA256/大小，再以 FileResponse 返回；owner 与任务 owner 双重一致性检查存在。
- 列表分页、transfer 同事务同步 Artifact owner 已实现。
- reclaim intent 与 outbox 同事务；claim/heartbeat/settle SQL 对 worker、generation、状态与 DB 实时租约做条件校验；结果 rowcount=0 时不写结果审计。
- SQLite C2 matrix 13 passed、全套 289 passed/6 skipped，以及 PG 报告中的 PG-26..33 数值可作为交付方报告的测试结果保留，但须按本报告指出的覆盖边界准确描述。

## 四、CI/PG/MinIO 状态

- GitHub push workflow runs：空。
- Combined status：空。
- CI：BLOCKED。
- PostgreSQL：PARTIAL；PG16.2 临时库已有报告证据，但 PG-29 不满足双 Worker 进程测试要求，需补测。
- Real MinIO：BLOCKED；fake 不等价于真实服务验收。
- 生产环境：交付报告声明未部署、未执行生产迁移；本轮复审未执行任何生产操作。

## 五、修订交付要求

请至少修复 C2-I1 至 C2-I6，并补齐/如实保留真实 MinIO、CI 状态。新交付应提供：

1. 新的实现 HEAD 与固定交付 commit；不覆盖本轮固定快照。
2. 更新后的完整脱敏源码快照与 SHA256 manifest。
3. C2-I1 至 C2-I6 逐项修订对照表，标注文件/函数/测试编号。
4. 新增 HTTP 超时、内存界、双进程 PG fencing、MinIO XML/entity 与分页失败关闭的原始测试输出。
5. 真实 MinIO 结果；若不可用，明确 BLOCKED 和阻塞影响。
6. CI/PG/MinIO 覆盖范围逐项陈述，不以总 PASS 掩盖 BLOCKED/PARTIAL。

本报告只审查已交付固定 SHA；修订后须另行固定 SHA 复审。

## 最终裁定

**Verdict：REVISE。**

P0-C2 已有实质实现，但超时合同、内存上限、回收器外部操作 fencing、MinIO 枚举安全与分页失败关闭尚未满足冻结方案。PG-29 的证据表述亦须纠正并补齐真正的双进程场景。

本次不授权生产 migration 008、生产部署或任何生产变更。非生产实施修订可继续在既有授权范围内推进；修订完成后暂停并提交新的固定 SHA 供独立复审。
