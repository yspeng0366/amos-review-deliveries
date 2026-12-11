# AMOS 并行加速 D：身份 / Owner / Handoff API 审计（2026-12-11）

只读审计（初稿）。依据：合同 V3.1（基线 fe4ebed，CC-01 过期=410）、`P0_AUTHORIZATION_DESIGN.md`、实现仓 HEAD 6d05db2（初稿时点）。

> **状态修订（2026-12-11 12:15 CST，泳道 I Rev2）**：P0-B/C1 PASS，P0-C2 Rev6 **PASS 限定范围**（见 REVIEWS P0C2 Rev6）；泳道 A Gateway Rev4 PASS 限定范围、泳道 G /revoke REVISE（public-client 绑定 PASS、confidential-client authentication 未实现，`REVIEWS/LANE_G_A_REV4_1_REVOKE_REVIEW_20261211.md`）；泳道 C 轮换 runbook 已交付 PASS 限定范围；CI 已解锁并有真实绿跑：实现仓 `yspeng0366/amos-hub-impl` workflow `ci` run `48710369593`，head `27ba32d4867c89fd646a6d7f5cc95e9473a031f4`，conclusion success（交付方报告证据，复审方未能独立核验私有仓 run——reviewer-unverified）（job test，含 PG integration 步）；但其后 head（1d2a6ea/1bcd2df/8ba3716/0a84d51）run 均为 failure，当前 HEAD 未绿，不得称当前 CI PASS。真实身份发放仍未做、未授权。

## 结论
身份/Owner/Handoff 的**代码面基本齐了**（阶段2 的 70% 主要差在真实身份发放+PG 并发证据+生产迁移，不差接口）。今天落地版不需要新写身份代码，需要的是：发一对真实 service identity（ChatGPT/Muse）、把 Gateway 接上、用 PG 跑一遍越权矩阵。

## 已实现 / 未实现矩阵

| 能力 | 状态 | 证据 |
|---|---|---|
| 三 principal（chatgpt/muse/admin）+ principals/credentials 表 | ✅ | 迁移 006；models.py |
| 不透明 Token+HMAC-SHA256+pepper、audience=amos-hub | ✅ | principal_auth.py |
| 无效/撤销/audience 不符 401、过期 410 credential_expired、scope/类型不符 403 | ✅ | principal_auth.py:67-105 |
| scope 全集（chatgpt tasks:create/read-own/cancel-own、artifacts:read-own；muse tasks:claim/execute、artifacts:write；admin:* 读写分离） | ✅ | app/*.py 共 21 个 scope 字面量 |
| bootstrap 原子初始化、旧 Bearer 旁路关闭 | ✅ | p0b_api /admin/v1/bootstrap |
| principal 创建/停用/撤销、credential 签发/轮换/撤销（原文仅一次） | ✅ | p0b_api admin 路由全套 |
| Owner 绑定：owner_principal_id+created_by、复合幂等 (effective_owner,idempotency_key)、ADMIN 代创建 effective owner=目标 | ✅ | p0b_api create_task；models 唯一约束 |
| IDOR 统一 404（detail/list/events/result/artifacts/cancel 按 owner 过滤） | ✅ | p0b_api chatgpt 路由 |
| transfer 清 lease+fencing+1、同步 artifact owner、reason 必填 | ✅ | p0b_api:387-418 |
| 审计：成功+拒绝（匿名指纹）、audit_outbox 事务性、失败关闭 503 | ✅ | audit_outbox.py |
| Handoff API：claim（长轮询/槽位）/ack/renew/progress/result/release/cancel-ack、七元组校验、lease_owner=principal_id | ✅ | p0c_api 全套，C1 PASS |
| Artifact owner 联表继承、上传 muse+租约、下载 chatgpt owner 校验 | ✅ | p0c_artifacts（C2 Rev6 聚焦修复 PASS 限定范围；全套/PG 仍 PARTIAL） |
| ChatGPT/Muse 真实 service identity 发放（生产/预发各一对凭据+轮换演练） | ❌ 未做 | 只有测试凭据；生产冻结未授权 |
| MCP Gateway 侧身份透传 | ⚠️ 隔离实现 PASS 限定范围（泳道 A Rev4）；真实连通/G0 未验，/revoke confidential-client 认证未实现（泳道 G REVISE） | parallel/LANE_A_GATEWAY_REPORT.md、LANE_G_REVOKE_REPORT.md |
| 多 Muse principal 隔离 PG 并发越权测试 | ⚠️ 部分 | SQLite 有；PG PARTIAL，设计稿明列 P0-D 清单 |
| owner 列 NOT NULL 收紧（现 nullable+FK SET NULL） | ⚠️ 待生产数据核查 | 迁移 006 前置检查逻辑在，生产未跑 |
| credential 过期/轮换的运维流程 | ⚠️ runbook 已交付（泳道 C PASS 限定范围）；真实演练/定时提醒未做 | lane-c/IDENTITY_ROTATION_RUNBOOK.md |
| break-glass 流程 | ⚠️ 设计有、未实现 | 授权设计 §2，仅设计 |
| CI 真实 run 覆盖身份矩阵 | ⚠️ 旧 head 绿跑含全套测试，当前 HEAD 未绿 | run 48710369593（head 27ba32d success）；其后 run failure |

## 下一工作包（按落地顺序）
1. **WP-D1 身份发放包**（半天内）：预发环境 bootstrap→建 chatgpt/muse/admin 三 principal→签发凭据入保险库→轮换一次演练→写 runbook。需用户批预发/生产边界。
2. **WP-D2 PG 越权矩阵**：多 muse principal 互抢租约、跨 owner 探测、transfer 并发，真实 PG 跑并留原始输出（并入阶段5）。
3. **WP-D3 Gateway 身份对接**：随阶段4，Gateway 只持 chatgpt scope 凭据，验收 ADMIN 经 Gateway 403。
4. **WP-D4 生产迁移前置**：owner 空值核查脚本只读跑生产副本，确认可加 NOT NULL（生产执行另行审批）。

## 风险
- 身份代码已验收但从未用真实凭据跑过端到端，pepper 配置/凭据注入方式未定，是落地当天最可能的卡点。
- owner nullable+SET NULL：principal 删除会静默解绑任务，生产前须定策略（建议 RESTRICT）。
