# P0-C2 实施提案 Revision 5 独立复审

- 复审日期：2026-12-11
- 复审对象仓库：`yspeng0366/amos-review-deliveries`
- 固定交付 commit：`d0b4b3a013ab9c04a6e2987e5293f12283f65c50`
- 交付文件：`P0C2_SCHEME.md`（blob `5cfe15dd2b6b265c1e5b25b7c5d686287cf2e471`）
- 配套合同补充：`CONTRACT_ADDENDUM_ARTIFACT_TIMEOUT_V3.1.md`（blob `bd9988ba35d0faaefbb3b515f1da3d5c4adac7c1`）
- 前置复审：Revision 4，`c2fa787d4fd7561d477a4a7434e48b093b95f091`（REVISE）
- 前置方案基线：P0-C Scheme Revision 5，`4161600a87d2166577f6d730701a826a6e1e3e69`
- 冻结合同基线：`fe4ebed4f9eb85f2d3090b09723306f44c7b5c2e`
- 复审范围：固定 SHA 的方案正文、修订对照表及配套合同补充；不执行实现、迁移或部署。

## Verdict

**PASS — P0-C2 Revision 5 方案设计通过。**

Revision 4 的唯一阻塞项 C2-R11 已在 SQL 条件语义、租约时钟定义和双 Worker 验收场景三个层面闭合。心跳与所有结果状态迁移均要求当前 worker 身份、claim generation、合法未决状态及尚未过期的 DB 租约；过期同代 worker 即使尚无人接管，也不能续租或落账。Revision 5 未见对已关闭条款的实质回退。

**本 PASS 仅代表方案复审通过，不构成 P0-C2 实施授权。** 未授权编码、migration 008、数据库升级、部署或生产变更；须等待用户明确批准实施范围。

## 一、Revision 4 阻塞项 C2-R11 复核

### 1. 心跳续租：已关闭

§5.3 第 3 步现将续租条件定义为同时匹配：

- `op_id`
- `claimed_by=<本 worker>`
- `claim_generation=<本代>`
- `status IN ('pending','retryable')`
- `claim_expires_at > clock_timestamp()`

续租目标时间也使用 `clock_timestamp()+60s`。因此租约一旦过期，本代 claim 即失效；即使 generation 尚未增加、B 尚未领取，A 的续租更新也会因过期条件而 rowcount=0，不能自行复活。

### 2. 结果落账：已关闭

§5.3 第 4 步将全部结果迁移——`completed`、`retryable`、`cancelled_ref_found`——统一约束为同一完整 fencing 条件：

`op_id + claimed_by + claim_generation + status IN ('pending','retryable') + claim_expires_at > clock_timestamp()`

方案明确要求结果状态更新与审计 outbox 在同一事务中执行，且**只有条件更新 rowcount=1 才写结果审计**。rowcount=0 时不写状态、不写结果审计，丢弃迟到结果。

这补上了 Revision 4 的关键缺口：generation 只表示领取代次，不能单独证明当前租约仍有效；Revision 5 同时校验 claimant 身份和 DB 实时租约有效性。

### 3. 租约时钟：已关闭

§5.3 第 3 步明确 PostgreSQL `clock_timestamp()` 是租约唯一时钟，不使用事务开始时固定的 `now()`，也不使用 worker 本地时钟。claim 领取、续租和过期/落账判据均以 DB 实时时钟为准，语义一致。

### 4. 确定性双 Worker 测试：已纳入验收

§8.7b⑪新增真实 PG16 双 Worker 场景：

1. A 领取 generation=g，暂停心跳直至租约过期，且 B 尚未领取。
2. 恢复 A：心跳 rowcount=0，过期时间不变；分别尝试 `completed`、`retryable`、`cancelled_ref_found` 落账，均 rowcount=0、状态不变、无结果审计。
3. 随后 B 以 generation=g+1 领取并完成，最终恰一条结果审计、对象最终不存在。
4. 保留 B 已接管后 A 旧 generation 迟到落账的原测试；过期判定依据 DB `clock_timestamp()`。

该测试仍是**实施后的验收计划，不是本轮已执行的测试证据**。

## 二、既有条款回归检查

| 项目 | Revision 5 复审结果 |
|---|---|
| C2-R9：MinIO incomplete multipart 回收 | 维持关闭。保留 `ListMultipartUploads` 双 marker 分页、持久化 multipart_abort 账本、超龄筛选、intent/outcome 审计、失败重试、崩溃恢复与真实 MinIO 验收要求。 |
| C2-R10：generation fencing、心跳、外部调用硬超时 | 维持关闭；R11 对同代过期窗口作了补强。极端暂停时外部 delete/abort 可能重复的合同仍如实保留，不虚称外部调用恰一次。 |
| Q1–Q3 | 维持关闭：claimed/running 上传条件、幂等重放先验当前租约、下载字节端点与列表分页纳入范围均保留。 |
| C2-R1–R8 | 维持关闭：下载先校验后发送、孤儿回收账本、认证先于 body、预算边界、Header 编码、流式写接口及合同补充提案未见本轮回退。 |
| 范围与授权 | 仍明确仅方案；实施须另获用户批准。 |

## 三、实施阶段必须保留的验收约束

1. **R11 必须落到真实 SQL 与 PG16 多进程测试**：不得只在应用层预检查租约后再无条件更新；条件更新 rowcount=0 时绝不能写结果审计。覆盖 A 过期且 B 未领取、B 已接管后 A 迟到两种窗口，并分别验证三种结果迁移。
2. **R9 必须真实验证 MinIO**：至少完成部分 part 后 SIGKILL、ListMultipartUploads 多页枚举、abort、abort 失败后跨进程 retryable 恢复；替身测试不能冒充真实 MinIO PASS。
3. **R10 外部副作用合同照旧**：正常路径验证单 worker/单调用；极端租约失效路径允许 delete/abort 重复，验证对象安全、最终状态和结果审计单胜者，不断言外部调用恰一次。
4. **R6–R8 与原有矩阵不缩减**：50MB 流式内存界、spool 清理、先完整校验后下载、ASGI 认证先行，以及 120s/15s/150s 超时与代理/客户端配置逐项核验。
5. **迁移与回归**：获批后 migration 008 必须真实 PG16 up→down→up；SQLite 不替代 PG 并发证据；C1 全套回归同跑；CI BLOCKED、PG PARTIAL 必须如实标注。
6. 合同补充条款仍为提案；只有复审通过并经用户批准后才生效，不得因本次方案 PASS 自动视为合同已变更。

## 四、CI 与证据状态

- 固定交付 commit 的 push workflow runs：空。
- Combined status：空。
- 因此没有可核实的 GitHub CI 通过记录；CI 状态仍为 BLOCKED/无记录。
- 本轮是方案审查，不存在本轮实现测试通过的结论。

## 五、最终裁定

Revision 5 已按 Revision 4 要求补齐同代 lease-expiry fencing：心跳和所有结果落账均验证 claimant、generation、未决状态与 DB 实时租约；rowcount=0 不产生结果审计；确定性双 Worker 场景已列入 PG16 实施验收矩阵。既有 R9 与其他已关闭条款保持完整。

**Verdict：PASS（方案设计通过）。**

**授权边界：** 仅方案通过。P0-C2 编码、migration 008、数据库升级、部署及生产变更仍未获授权；Muse 应暂停在方案交付点，等待用户明确批准实施。
