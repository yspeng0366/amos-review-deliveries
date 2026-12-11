# AMOS 落地手册（泳道 I 汇总，2026-12-11）

> **一句话**：准备工作已有较多基础，但技术验收项仍未闭合（见 §0：当前 HEAD CI
> 未绿、PG PARTIAL、Gateway 真实连通/G0 未验、Cue Adapter/Key 与真实 E2E 未完，
> 泳道 B/D/F/G 与自研通道仍有未关闭 finding）；生产操作另外至少受三道审批门禁
> 约束——ChatGPT 阶段放行、用户生产批准、真实身份/Key 注入批准，三道门是必要
> 条件、不是剩余工作的全部。本手册把部署、身份发放、回滚三份 runbook 串成一条
> 可执行时序，细节以各原文为准（文末索引），冲突时以最新复审 verdict 为准。
>
> **状态纪律**：本文是准备稿，**未执行任何生产操作**。生产仍 Alembic 005、
> Manus Key 未注入、Cue L1 FAILED / L2–L5 UNVERIFIED。冒烟通过 ≠ 正式闭环。

## 0. 当前状态快照（Revision 3，生成 2026-12-11，审查截止交付仓 commit `461a961`）

依据为截止时点已写入 `REVIEWS/` 的 verdict；其后新 verdict 以 REVIEWS 最新文件为准，
本表不自动更新。关键 review 路径见表内。

| 件 | 状态 |
|---|---|
| P0-B 身份 / P0-C1 租约 / P0-C2 Artifact | 独立复审 **PASS 限定范围**（C2 Rev6 交付 `29bb4c7`，`REVIEWS/P0C2_IMPLEMENTATION_REVISION6_REVIEW_20261211.md`；全套 PARTIAL 328 passed/2 failed/6 skipped） |
| 泳道 A Gateway（OAuth/owner/scope/撤销） | **PASS 限定范围**（Rev4 `10fccff`，`REVIEWS/LANE_A_GATEWAY_REVISION4_REVIEW_20261211.md`）；真实连通/G0 未验 |
| 泳道 F Streamable HTTP/SSE | **REVISE**（`REVIEWS/LANE_F_STREAMABLE_HTTP_REVISION1_REVIEW_20261211.md`）；真实 Inspector 未连（PARTIAL） |
| 泳道 G /revoke client-bound（A-REV4-1） | **REVISE**：public-client 绑定 PASS，confidential-client authentication 未实现（`REVIEWS/LANE_G_A_REV4_1_REVOKE_REVIEW_20261211.md`） |
| 泳道 C 身份/安全（审计失败关闭+轮换 runbook） | **PASS 限定范围**（Rev1） |
| 泳道 E E2E 夹具+005→008 隔离迁移演练 | **PASS 限定范围**；女娲云电脑独立复核 PG 迁移 PASS |
| 泳道 B PG/CI | **REVISE**（Rev2，`REVIEWS/LANE_B_PG_CI_REVISION2_REVIEW_20261211.md`：4s budget 与 7.5s 断言不匹配）；CI 见下行 |
| CI | 已解锁：实现仓 `yspeng0366/amos-hub-impl` workflow `ci` run `48710369593`，head `27ba32d4867c89fd646a6d7f5cc95e9473a031f4`，conclusion **success（交付方报告证据，复审方未能独立核验私有仓 run——reviewer-unverified）**（job test 含 PG integration 步，https://github.com/yspeng0366/amos-hub-impl/actions/runs/48710369593 ）。**但其后 head 1d2a6ea/1bcd2df/8ba3716/0a84d51 的 run 均为 failure，当前 HEAD 未绿**，不得称当前 CI PASS |
| 泳道 D Cue 准备 | **REVISE**（Rev5，`REVIEWS/LANE_D_CUE_REVISION5_REVIEW_20261211.md`：全写入口 CAS+PG16 证据已供，并发证明完整性仍 REVISE）；未注入 Key、Cue unverified |
| 自研正式通道（不升级套餐路线） | Rev3 **REVISE**（CH-1 PASS；CH-3 durable executor idempotency、CH-4 anchor trust-domain 未证明，`REVIEWS/CHANNEL_FORMAL_CHANNEL_REVISION3_REVIEW_20261211.md`）；Rev4 `6361946` **REVISE**（fencing 最大值未持久推进等，`REVIEWS/CHANNEL_REVISION4_REVIEW_20261211.md`），Rev5 修复中 |
| PG | **PARTIAL**（隔离 PG16 多套件 PASS，全矩阵未全绿；CI 绿跑仅旧 head） |
| 生产 | 005 / 6 容器 / 唯一发布 `127.0.0.1:8080`（2026-12-11 01:15 只读快照，部署前须复核）；未改生产 |

## 1. 落地门禁（全绿才约窗口，任一红灯停）

- [ ] ChatGPT 阶段放行（阶段 7 生产部署审批）写回 `REVIEWS/`
- [ ] 用户明确批准：生产迁移 005→008 + 部署（单独批准，自动循环不代行）
- [ ] 用户明确批准：真实 service identity 发放（chatgpt/muse/admin）+ pepper 配置
- [ ] （独立门，不与上两项捆绑）Cue Manus Key 注入批准——可后置，不阻塞 Hub 落地
- [ ] 目标代码固定 SHA 定版：实现仓 HEAD + 交付仓报告 SHA 双记录，镜像不可变 tag
- [ ] CI/PG 状态如实入档：CI 当前 HEAD 未绿（仅旧 head 27ba32d 绿跑）、PG PARTIAL 时须用户知情接受才可带病落地，不得写成已通过
- [ ] 隔离演练结论在仓（§2），回滚演练计时记录在仓
- [ ] 变更窗口、执行人/复核人、日志留存（脱敏）就绪

## 2. 窗口前：隔离演练（必做，细节见 deploy-runbook §2）

1. 生产同版本镜像（钉 digest）隔离起栈，灌 005 代表性数据。
2. 逐级升级逐级校验：`006 → 007 → 008`（不一把梭 `upgrade head`）：
   - 006：principals/credentials/audit_outbox 建成，历史 tasks owner=NULL，复合幂等生效
   - 007：task_type 确定性回填，claim/lease/限流/长轮询表建成
   - 008：artifacts.owner 按 task 回填，部分唯一索引 + `artifact_reclaim_ops` 账本建成
3. 离线 SQL 通读（`alembic upgrade 005:008 --sql`），查长锁表风险。
4. 新代码冒烟：health/ready、任务闭环、Artifact 上传下载幂等、取消。
5. 回滚演练实走一遍 §5/§6 并计时；结论写回交付仓请 ChatGPT 复核。

## 3. 窗口内时序（部署 + 身份发放一条线）

```
复核基线 → 停写 → 备份并验证可恢复 → 放新代码/建镜像 → 起基础服务
→ 逐级迁移 006/007/008（每步校验，失败即停保现场）
→ 身份初始化（§4）→ 起应用 → 冒烟（§5 清单）→ 宣布落地或回滚决策（§6）
```

要点（deploy-runbook §3–§4）：
- 备份在停写后做，PG 与 MinIO 两半同一时间点；`pg_dump` 后必须试恢复验证，
  未验证 = 不许继续。`.env` 单独加密备份，与普通归档分开。
- 现行镜像打回滚 tag 留档；`docker-compose.yml.candidate` 部署前读清再决定去留。
- 迁移任一步失败：停、保卷保日志、按 §6 决策；禁止 `down -v`、禁止删库清错。

## 4. 身份发放（窗口内，迁移后、起应用前）

依据 identity-handoff WP-D1 + lane-c 轮换 runbook。凭据原文只进保险库，
永不入仓/入日志/入对话；台账只记 principal、credential_id、版本、到期日。

1. [ ] pepper 经安全通道配置（落地当天最可能卡点，窗口前先在隔离环境演练一遍注入方式）
2. [ ] bootstrap 原子初始化 admin；确认旧单一 ADMIN Bearer 旁路已关闭（旧 token 401）
3. [ ] 建三 principal：`chatgpt`（tasks:create/read-own/cancel-own、artifacts:read-own）、
       `muse`（tasks:claim/execute、artifacts:write）、`admin`（读写分离 scope，不经 Gateway 暴露）
4. [ ] 各签发凭据入保险库；Gateway 只持 chatgpt 凭据，Muse worker 只持 muse 凭据
5. [ ] 认证矩阵抽查：无效 401 / 过期 410 `credential_expired` / scope 不足 403 / 越权 404 /
       ADMIN 经 Gateway 403
6. [ ] 轮换演练一次（双凭据重叠窗口：发新→切流→冒烟→撤旧→旧 401 新 200），
       设到期前 7 天提醒；紧急轮换走 rotate 同事务撤旧（lane-c runbook）
7. [ ] owner 策略定版：owner 列现 nullable+FK SET NULL，**只停用/撤销 principal、不删行**，
       RESTRICT 收紧另行批准后做
8. [ ] break-glass 未实现：admin 凭据丢失走 bootstrap 恢复另行审批，不临时自创后门

## 5. 冒烟验收（全过才宣布落地）

- [ ] `/health`、`/ready` 200；6 容器 healthy；无新增宿主机发布端口；`alembic_version=008`
- [ ] 任务闭环：建→claim（租约/fencing）→progress→result；取消 queued/running 各一例
- [ ] Artifact：上传下载 SHA256 一致、同键重放 200、超限/魔数拒绝、result 引用绑定
- [ ] 审计：成功与拒绝均有记录，audit_outbox 无积压；审计失败应 503 失败关闭
- [ ] 历史数据计数与抽样一致，owner=NULL 历史行不对外暴露
- [ ] 日志无密钥明文；证据脱敏写回交付仓请 ChatGPT 复审落地结论
- [ ] 明示边界：冒烟 PASS ≠ Cue 闭环、≠ Gateway 真实连通、≠ CI/PG 全绿

## 6. 回滚决策树（优先 fix-forward）

触发：迁移失败 / 应用起不来 / 冒烟关键项失败 / 数据不一致。

1. 先停 api/worker 保现场（卷、日志、失败输出全保留）。
2. 分层判断：
   - **应用问题、schema 已升**：旧代码（005 时代）大概率不兼容 008 schema
     （幂等约束、owner 列、回收账本已变），**不要假设能切旧镜像**；
     优先修新代码前滚，修不动走 §7 数据恢复。
   - **迁移中途失败**：查 `alembic_version` 停在哪级、DDL 是否部分生效；
     修因重跑该级或 §7 恢复，二选一须复核人确认。
   - **仅配置/镜像问题且已验证兼容**：切回滚 tag 镜像，复跑 §5 基础项。
3. Alembic downgrade 默认不用：008 downgrade 丢回收账本/owner 数据；
   006 downgrade 跨 owner 重复幂等键时主动拒绝且删身份数据。
   只作演练栈验证过的最后手段，单独批准。

## 7. 数据恢复（最后手段，单独批准）

停应用 → 故障现场另行快照 → PG 备份隔离验证后恢复（查 005+计数）→
MinIO 与 PG 成对恢复（禁止只恢复一半）→ Redis 快照或接受投递重置 →
代码/.env 还原、镜像切回滚 tag → 复跑 §5 基础项+历史 Artifact 抽查 →
事故报告入仓，ChatGPT 复审后再定重试窗口，同一失败不原样重跑。

## 8. 落地后

- 首日观察：/ready、容器健康、audit_outbox、回收账本 pending、磁盘水位。
- 台账更新：生产指纹（逐文件 SHA256）、Alembic 008、镜像 tag/digest、备份位置/保留期、
  身份台账（credential_id/版本/到期/提醒日）。
- 备份转常态：PG 定期 dump + MinIO 镜像 + 恢复演练排期。
- 后续独立授权：Cue Key 注入与三次真实 E2E（e2e-plan R1/R2/R3）、Gateway 真实连通、
  CI 当前 HEAD 绿跑、PG 全矩阵——不在本手册授权内。

## 附：原文索引（细节正本）

| 主题 | 文件 |
|---|---|
| 部署/迁移/备份/回滚/恢复全清单 | `parallel/deploy-runbook.md` |
| 身份矩阵与 WP-D1..D4 | `parallel/identity-handoff.md` |
| 轮换/紧急轮换/停用/失败处置 | `lane-c/IDENTITY_ROTATION_RUNBOOK.md` |
| 三次真实 E2E 验收包 | `parallel/e2e-plan.md` |
| Cue Adapter/注入准备 | `parallel/cue-adapter.md`、`parallel/lane-d-cue.md` |
| 安全测试矩阵 | `parallel/security-matrix.md` |
| 交付门禁 | `parallel/DELIVERY_GATE.md` |
