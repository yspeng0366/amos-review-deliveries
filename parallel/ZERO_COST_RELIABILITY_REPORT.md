# 零费用任务书车道 C：P1 自研通道可靠性补齐报告

日期：2026-12-11。任务书：REVIEWS/ZERO_COST_FORMAL_CHANNEL_TASKBOOK_20261211.md 第 4 节 P1。
基线：实现仓 amos-hub-impl master 766a598cc3c3027ad414552d191ba9decf5f680e（450 passed/1 skipped，Rev3）；自研通道 channel/ Rev5（30 passed）。
状态：**PARTIAL**（六子项中五项 PASS、一项 CI workflow 修复 BLOCKED 于 token scope、PG 通道层未实现如实标注）；非生产，未改生产，未注入密钥，未付费，未注册新服务。
方法：先写补测 channel/tests/test_channel_p1_reliability.py（8 项），旧代码 5 红 3 绿，逐项修复后 channel 全套 38 passed（evidence/zero_cost_p1_channel_tests.txt，EXIT=0；1 warning 为既有 Rev 测试线程警告，非本轮引入，P1 文件单独 -W error 跑 8 passed）。

## 逐子项 verdict

### 1. 执行端持久幂等 — PASS（可证明范围内）
已有 Rev4/5：独立进程 DurableExecutor，副作用与幂等记录同一 SQLite 事务；before_commit 崩溃回滚、after_commit 响应丢失重试回存储结果、8 进程并发同 key 恰一副作用、重启只靠持久 DB。
本轮补测+修复：10 进程并发同 key 全 0 且 effect=1；响应丢失（exit71）后新进程 replay 不重复；**新缺口已修**：同 key 异 effect detail 此前静默返回旧结果，现抛 IdempotencyConflict 拒绝；fencing 非正整数/bool 拒绝。
exactly-once 声明边界：仅对接入 DurableExecutor 同事务模型的副作用成立；外部系统无原生幂等键/同事务记录时为 at-least-once+幂等契约，不宣称普遍 exactly-once。

### 2. fencing 端到端 — PASS（修一处真缺口）
已有：watcher claim 租约+fencing、接管 +1、旧 owner transition 拒绝；executor 持久 max fencing、更高 fencing replay 原子推进、旧 token exit 3。
**真缺口已修**：租约过期但无人接管时，旧 owner 的 _transition 此前仍可提交（只校验 owner+fencing+状态）。现 transition 校验 lease_until>now，过期即拒（补测红→绿）。
E2E 补测：w1 执行后崩溃（副作用已发生、结果未落盘）→租约过期→w2 接管 fencing=2 经 executor 同 key 去重完成，effect=1；旧 owner watcher transition 与 executor fencing=1 双双被拒。

### 3. 任务身份不可变版本 — PASS（修一处真缺口）
已有：job identity=(文件名,内容 sha256)，同名新内容是新 job 不跳过。
**真缺口已修**：ledger 此前不约束 envelope id，同 id 换 nonce/idem/内容（或 review 同 id 换 delivery_sha）可二次入账冒充旧任务。现 ledger 加 env_id 唯一索引（旧库自动加列并从 body 回填），同 id 异内容拒、完全相同 replay_ok；新版本必须新 id。协议文档已同步。

### 4. Git anchor — PASS
已有 Rev4：专用 ref channel-anchor、plumbing 只含锚点文件 commit（本地未推提交不搭车，负向测试）、read 先 fetch 最新、seq 单调/回滚/同 seq 异 hash 拒、非快进重试、缺失/不可达 fail closed。
本轮补测：双 clone 并发同 seq 异 hash 双写恰一胜者、败者明确 ProtocolError，败者 fetch 后 seq+1 推进成功，锚点树仍只含锚点文件；**补强**：checkpoint 字段严格校验（seq 非负整数且非 bool、hash/signature 64hex），push 前与 read 后同校验，畸形不入远端。
边界不变：channel-anchor ref protection 为托管侧配置，未配置不冒充；HMAC 非公开可验证。

### 5. 协议 schema 验证 — PASS
已有：严格 allowlist、签名 64hex、nonce 格式、sha 40hex、verdict 枚举、objective/summary 类型长度、未知字段拒。
本轮补强+补测：created_at 必须带时区（naive 拒）；id/idempotency_key 字符集 [A-Za-z0-9][A-Za-z0-9._-]*；blockers ≤100 项、单项 ≤64。CHANNEL_PROTOCOL.md 同步（v2.0 Rev5+P1）。

### 6. PostgreSQL 隔离补测 — PARTIAL
Hub 侧 PASS：隔离 PG（127.0.0.1:54334，本车道自建库 amos_zero_c_test，trust 本地无真实凭据），实现 766a598 四文件（test_postgres_integration/test_p0c_postgres/test_p0c2_postgres/test_pg12_crash_recovery）**23 passed EXIT=0**（evidence/zero_cost_p1_pg.txt；首跑 14 setup error 因库须预建，建库后重跑全绿，如实记录）。
通道侧未实现：channel/ 为 SQLite 单机实现，无 PG 后端；多主机通道不在本轮范围，不宣称 PG 通道验收。无付费数据库引入。

### 7. CI 免费额度/workflow — PARTIAL（实证 success；workflow 修复 BLOCKED）
实证（gh api，evidence/zero_cost_p1_ci.txt）：实现 766a598 的 CI run 48734004693 conclusion=success（push 触发，2026-12-11T07:09:24Z）；workflow ci 状态 active，Actions enabled、allowed_actions=all。此为该 SHA 的 CI PASS 实证，不外推到未推送的本地泳道提交。
免费额度：billing API 返回 404（当前 token 无权读），额度余量未能核实，不宣称。
workflow 可控问题已定位并备好补丁（evidence/zero_cost_p1_ci_workflow.patch：permissions contents:read、concurrency 取消被取代 run 省免费分钟、job timeout-minutes 20），但推送被远端拒绝：OAuth token scopes=codespace/gist/read:org/repo，**无 workflow scope**，GitHub 拒绝更新 .github/workflows/ci.yml。实现仓 master 未变（766a598）。解法：用户给 token 加 workflow scope 或网页端改 workflow 后再推此补丁；在此之前标 BLOCKED，不宣称已修复。

## 改动清单（交付仓）
- channel/protocol.py：schema 补强 + env_id 唯一身份（迁移回填）
- channel/watcher.py：transition 租约过期校验
- channel/executor.py：同 key 异 detail 冲突拒 + fencing 正整数校验
- channel/anchor.py：checkpoint 严格字段校验
- channel/tests/test_channel_p1_reliability.py：新增 8 项补测（旧代码 5 红）
- channel/CHANNEL_PROTOCOL.md：同步
- evidence/zero_cost_p1_channel_tests.txt（38 passed）、evidence/zero_cost_p1_pg.txt（23 passed）、evidence/zero_cost_p1_ci.txt、evidence/zero_cost_p1_ci_workflow.patch
- evidence/MANIFEST_ZERO_COST_P1.sha256
实现仓：无推送（CI 补丁 BLOCKED 于 workflow scope，见上）；基线 SHA 766a598cc3c3027ad414552d191ba9decf5f680e。
