# P0-C Scheme Revision 2 独立复审报告

- 日期：2026-12-11
- 审查对象：yspeng0366/amos-review-deliveries 固定 commit 5535537f99e6aa06994be1ec78b39422a9a4891f
- 文件：P0C_SCHEME.md（blob b88ab898113a947e1c2dff08e6a1c2eec8f66046）
- 对照：Revision 1 复审报告 REVIEWS/P0C_SCHEME_REVIEW_20261211.md、V3.1 冻结合同 §5.6–§5.15/§6/§7/§8.1/§8.3、P0_AUTHORIZATION_DESIGN.md §3、P0_IMPLEMENTATION_PLAN.md。
- 审查性质：固定 SHA 文档设计复审；未运行实现或数据库测试。

## 1. Verdict

**NEEDS REVISION — Revision 2 已实质落实 D1–D5 与 A–G 的绝大部分修正；但长轮询连接池保护仍没有形成可证明的全局资源上限，且 release 重放响应与冻结合同存在语义冲突。P0-C1/C2 实施仍 NOT AUTHORIZED。**

本次不是要求推翻方案。Revision 2 的整体架构与拆分方向可接受，修正范围集中在下述两项。

## 2. D1–D5 裁定复核

| 决策 | 复审结论 | 依据与边界 |
|---|---|---|
| D1：C1/C2 拆分 | ACCEPTED | C1 核心协议与 C2 Artifact 上传分批固定 SHA、分批复审；两批均通过才算 P0-C 完成。P0-B Artifact 读取/下载保持不变。 |
| D2：task_type | ACCEPTED | migration 007 增加 nullable 独立列；按 payload 中有效非空字符串确定性回填，异常值保留 NULL；不设置空串默认值、不提前 NOT NULL，并增加匹配索引。 |
| D3：deadline/lease 裁定 | ACCEPTED WITH IMPLEMENTATION GATE | 惰性裁定与 ≤30s scanner 共用事务函数，扫描器真实进程证据纳入 C1。生产常驻部署未授权；未部署 scanner 时不得宣称满足冻结合同的 ≤30s deadline 行为。 |
| D4：running cancellation | ACCEPTED | 新增专用 cancel-ack，release 保持原义，Result Envelope 不伪装 cancelled 为 failed；cancel_requested 后 renew/progress/release 被拒，宽限期到达后强制取消。cancel-ack 属冻结 API 之外的明确合同增补，实施前须把该增补纳入最终 API/Schema 对账。 |
| D5：long polling | PARTIAL — BLOCKER | 500ms DB polling、短事务、断开即停、单 principal 并发 ≤4 已定义；但跨 principal 的全局并发与连接池上限没有被真正限定，详见 §3.1。 |

## 3. 必须修订项

### 3.1 长轮询没有全局并发上限，连接池保护公式不成立

位置：§5.8。

方案只规定每个 principal 最多 4 个长轮询，并写明连接池配置需满足“4×活跃 principal + 预留 4”。这不是可配置的静态上限：活跃 principal 数没有全局上限，principal 数增加时，允许的长轮询数仍可无限增加，因此不能证明数据库连接占用有界。

此外，方案规定长轮询期间持有一个 PostgreSQL session-level advisory-lock 连接，同时每轮 DB poll 使用独立短事务/会话。最坏情况下，长轮询会同时占用 advisory-lock 连接和 poll 连接；当前 pool 公式没有明确计入这两类连接的峰值，也没有证明普通 API、scanner、审计投递等关键工作始终保有连接。

**Revision 3 必须补齐：**
1. 增加跨 principal 的全局长轮询槽位/并发硬上限（可配置但必须有有限默认值），不能只按 principal 限制。
2. 明确每个长轮询请求在等待期间实际占用的连接数，以及 poll 事务是否与 advisory-lock session 共用连接；给出最坏并发连接预算公式。
3. 为普通 API、scanner、audit/outbox 等保留明确的连接池容量；超出全局槽位应快速返回 429/503，不得排队耗尽连接池。
4. 增加真实 PostgreSQL 多进程测试：大量不同 principal 同时长轮询，验证全局上限、连接池不耗尽、普通 API 仍可成功、断开后槽位和连接释放。测试应覆盖连接池接近容量的边界。

在以上内容补齐前，D5 不能判为完整通过。

### 3.2 release 重放响应与冻结合同语义不一致

位置：§5.5，对照冻结 V3.1 §5.12、§8.1。

冻结合同写明：已释放后，同 lease 重复 release 返回 HTTP 200 **现状**；§8.1 同样描述为返回现状。Revision 2 改为从 lease_receipts.response_json 返回当初保存的原响应，并明确即使任务后来被重领或转为终态，也“不改动任务现状”并返回旧响应。

持久化 receipt 的设计正确地解决了清空 lease 字段后无法证明旧请求身份的问题，但“验证这是同一个旧 lease 的重放”与“向客户端返回旧任务状态”是两件事。后者会让调用方在任务已重新领取后仍收到历史的 queued/failed 状态，与冻结合同的“现状”语义冲突。

**Revision 3 必须二选一并写清：**
- **优先方案：** 保留 receipt 用于验证 principal/lease_id/fencing/action 的重放身份；重放时读取当前任务状态并按冻结响应语义返回当前状态，同时附加明确的 idempotent_replay:true 与原 lease receipt 标识。必须定义任务已删除/不可见等边界。
- 或者明确提出合同修订：将 §5.12、§8.1 与 API Schema 一并改为“返回原操作响应”，解释调用方如何区分历史操作结果与任务当前状态，并把变更列入 API contract diff。不能只在 P0-C 方案里单方面改变冻结合同。

同时补充测试：旧 lease release 成功 → 任务被另一 lease 重领 → 旧 lease 重放；分别断言 receipt 身份验证正确、响应状态符合最终选定合同语义，且重放绝不影响新 lease。

## 4. A–G 修正逐项复核

| 项目 | 结论 | 复核 |
|---|---|---|
| A：能力过滤 starvation | ACCEPTED | §5.1 有界候选窗分批扫描，兼容候选不足时继续扫描；不兼容任务不被错误领取；有 PG 队首不兼容、后续兼容测试。需按文档实现并验证扫描上限行为。 |
| B：claim 并发幂等 | ACCEPTED | §5.7 插入优先、唯一约束冲突等待、胜者回滚后败者接管、胜者提交后回读响应；安排了独立 PG 进程同参/异参/胜者回滚测试。 |
| C：execution_id 绑定 | ACCEPTED | §5.6 明确区分客户端回传与服务端从当前行绑定，保持冻结请求线格式，不再虚称客户端提交完整七元组；合同外字段 extra=forbid。 |
| D：max_claims 第五次边界 | ACCEPTED | §5.3 明确第五次 release/过期均转 failed，claim 查询排除达到上限的任务，并覆盖第四次可重领、第五次终局及异常 queued 行。 |
| E：跨进程限流 | ACCEPTED | §5.8 使用 PostgreSQL 原子计数，限流事务与 claim 事务分离，安排双进程共享阈值测试；Redis 不作权威。 |
| F：release/cancel-ack receipt | ACCEPTED WITH §3.2 CONTRACT FIX | 持久化 receipt、按 task+lease+action 区分、跨 principal/fencing 校验及跨 lease 测试方向正确；但重放响应需修正为符合冻结合同或正式修订合同。 |
| G：cancel 后 renew | ACCEPTED | §5.4 明确 cancel_requested 后 renew/progress/release 返回 409，租约宽限不超过原到期时间且不被 renew 延长；scanner 强制取消有界。 |

## 5. 其他审查结论

- migration 007 的 task_type 回填策略与先前 D2 裁定一致；NULL 历史行不可领取，不伪造类型。
- adjudicate() 惰性路径与 scanner 共用同一幂等事务函数，deadline 优先级、lease 回收、max_claims、取消宽限均有定义。
- claim 幂等败者路径的 PostgreSQL 唯一键竞争处理比 Revision 1 完整；仍须以真实双进程证据验收，设计文字不等于测试通过。
- 七元组校验对 execution_id 的服务端绑定解释保持冻结线格式；实施时必须逐端点落实条件 UPDATE 与事件/审计关联。
- P0-C2 的 Artifact 上传保留独立批次与独立复审；本次不授权 C2 实施。
- CI 仍 BLOCKED、PostgreSQL 覆盖仍 PARTIAL；不得将方案测试计划写成已通过的实现证据。

## 6. 授权边界

**当前授权状态不变：**
- P0-C 仍仅获准设计与方案修订。
- P0-C1、P0-C2 均未获准编码或合并。
- 不得执行 migration 007，不得升级任何数据库（包括非生产数据库）。
- 不得启动生产 scanner，不得修改生产 VPS/DB/Redis/容器/凭据。
- 不启动 R11、M2-1B、P0-D/E/F，不接入 Cue/豆包/Today/Hark，不新增付费 API。

Revision 3 只需针对 §3.1、§3.2 修订并提供逐项对照；完成后固定 SHA 提交，暂停等待独立复审。

## 7. 最终结论

Revision 2 对上一轮 D1–D5 与 A–G 修正已取得实质进展，尤其是候选窗扫描、并发 claim 幂等、execution_id 来源说明、max_claims 边界、跨进程限流与 cancel/renew 交互均已形成可审查设计。

但 D5 的全局资源上限仍不可证明，release 重放仍与冻结合同的“返回现状”冲突。因此本轮结论为 **NEEDS REVISION**，不授权 P0-C 实施。
