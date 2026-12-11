# AMOS 真实 E2E 验收用例包（准备稿，未执行）

> 状态：**只准备、未执行**。生产零改动；本文所有预期均为验收标准，不得表述为已通过。
> 依据：交付仓 `AMOS_CHATGPT_MUSE_ACCEPTANCE_TEST_PLAN_V3.md`（AT-E2E-01 十三步、AT-12/13 取消、AT-04/06/07 失败恢复、§7 判据、§8 证据）、V3.1 冻结合同、ChatGPT 2026-12-11 进度盘点（阶段 6 须三次真实端到端，含 Artifact 下载与取消场景）。
> 层级：用户 → Muse 总协调 → AMOS 正式任务中枢 → Cue 等执行方；ChatGPT 经正式 Gateway 参与。Muse 直连 Cue、人工复制、SQLite 结果均不计入本包 PASS。

## 0. 执行前置门禁（任一不满足即 BLOCKED，不开跑）

- [x] P0-C2 实施复审 PASS 限定范围（Rev6，2026-12-11）；执行时仍须锁定交付/实现双仓固定 SHA 并记录
- [ ] ChatGPT MCP Gateway 正式入口可用（写入能力、认证、Tunnel 有真实证据，非 BLOCKED）
- [ ] Cue 单账号经 AMOS Adapter 接入（Key 注入经批准流程完成；本文不含任何凭据）
- [ ] 隔离/预生产环境全栈健康：Hub、PG、Redis、对象存储、Gateway 版本与镜像 digest 记录
- [ ] 身份夹具就绪：chatgpt-a / chatgpt-b（隔离对照）、muse-1 / muse-2（接管对照）、admin-1（仅隔离验证，不参与闭环）；每身份独立凭据，报告只记夹具名
- [ ] 测试数据隔离：每轮独立 task、独立 idempotency_key、独立 correlation_id；清理只删测试数据
- [ ] 生产执行另需用户明确批准；未批准时本包只在隔离环境跑，结论只能写「隔离环境验收」，不得写「正式连通」

## 1. 三次验收总览

| 轮次 | 场景 | 核心断言 | 对应既有用例 |
|---|---|---|---|
| E2E-R1 | 正常闭环 + Artifact 上传/下载 | 13 步全通、字节 SHA256 一致、事件全序 | AT-E2E-01、AT-10 |
| E2E-R2 | 取消（queued/claimed/running 三态） | 取消语义与竞态先提交者胜、旧执行者写入全拒 | AT-12、AT-13、AT-14 |
| E2E-R3 | 失败恢复（执行者崩溃、租约过期接管、Hub 短暂不可用） | fencing 递增、旧 token 全拒、无重复/丢失、幂等重试不重复建任务 | AT-04、AT-06、AT-07a/b、AT-21、AT-22 |

三次须在同一固定 SHA、同一环境层级下完成；任一轮 FAIL 修复后三轮全部重跑（不只重跑失败轮），并发相关断言连跑 3 次无 flaky 才计 PASS。

## 2. E2E-R1 正常闭环 + Artifact 下载

脚本清单（逐步断言 HTTP / DB / 审计，任一步不符即停并记录）：

1. chatgpt-a 经 Gateway 创建任务（含 idempotency_key）→ `201`、status=`queued`、owner=chatgpt-a；审计 task.created
2. 同幂等键同内容重放 → `200` 原 task_id，仅一条任务（AT-26）；同键异内容 → `409`（AT-27）
3. muse-1 claim（supported_task_types、capabilities、max_tasks=1、claim_request_id）→ `200` 含 lease_id/execution_id/fencing_token/lease_expires_at；status→claimed
4. muse-2 同刻 claim → `200 tasks:[]`，无重复领取（AT-02 抽查）
5. muse-1 ack → `200` running；progress → `202`，事件落库、结果字段不变
6. AMOS 经 Adapter 派发 Cue 单账号执行真实小任务（确定性输入、预期输出可校验，如生成指定文本文件）
7. muse-1 上传 Artifact（lease_id/fencing_token/idempotency_key/content_type 齐全）→ `201` artifact_id/sha256/size；同内容同幂等标识重传 → `200` 同一 artifact_id（AT-10）
8. muse-1 提交 Result Envelope（schema_version=1.0，artifacts=[步 7 id]）→ `200` succeeded；终态/结果/Artifact 三者一致、无悬挂租约
9. chatgpt-a 读任务/结果/事件 → `200`，事件含 created/claimed/acked/progress/artifact_uploaded/result 全序
10. chatgpt-a 列 Artifact 并下载 → `200`，下载字节 SHA256 与步 7 一致、Content-Type 正确
11. 隔离抽查：chatgpt-b 读该任务/结果/下载 Artifact → 统一 `404`，字节不返回，拒绝审计落库
12. 终态后 muse-1 再传 Artifact / 异内容 result → `409`，原结果不变（AT-09）

通过标准：12 步全通；全程无 ADMIN 凭据参与；审计可按 correlation_id 串联；Artifact 哈希三处一致（上传响应、DB、下载字节）。

## 3. E2E-R2 取消

### R2a queued 取消
1. chatgpt-a 创建任务（不领取）→ cancel → `200` cancelled
2. muse-1 claim → 不返回该任务；重复 cancel → `409`（AT-14）

### R2b claimed 取消
1. 创建 → muse-1 claim（不 ack）→ chatgpt-a cancel → `200` cancelled、租约作废、fencing 递增
2. muse-1 以旧 fencing 提交 progress/result/artifact → 全部拒绝（409/410 按冻结码表断言）

### R2c running 协作取消 + 竞态
1. 创建 → claim → ack → Cue 执行长任务（可控时长）
2. chatgpt-a cancel → `202`、status 仍 running、cancel_requested=true、事件落库
3. 执行方确认停止（release/ack 取消）→ status=cancelled；其后旧执行者写入全 `409`
4. 竞态子用例：cancel 与 result 同刻提交 → 恰一方成功、另一方 `409`，终态唯一（连跑 3 次）
5. 超宽限期子用例：执行方不确认、租约失效 → Hub 强制终止、fencing 递增、旧写入全拒

通过标准：三态语义与冻结合同一致；取消后无任务复活、无结果覆盖；审计含 cancel_requested 与终态事件全序。

## 4. E2E-R3 失败恢复

### R3a 执行者崩溃与接管
1. 创建 → muse-1 claim+ack → 杀执行进程（SIGKILL），不续租不回传
2. 租约过期后 muse-2 claim 成功 → fencing 递增、新 execution_id、事件含 lease_expired/reclaimed（AT-04/06）
3. muse-1 复活以旧 fencing 提交 result/progress/artifact → `409` stale，全部不落库（AT-07a）
4. muse-2 完成执行、上传 Artifact、提交 result → succeeded；chatgpt-a 下载校验哈希

### R3b 租约过期未接管
1. claim 后不续租至过期、无人接管 → 原执行者回传 `410` lease_expired（AT-07b）；任务可被重新 claim

### R3c Hub/Gateway 短暂不可用
1. Gateway 超时但任务已创建 → 返回 `504` 统一错误信封（含 correlation_id）；同幂等键重试得原 task_id，仅一条任务（AT-21）
2. 隔离环境停 Hub 后请求 → `503` 无堆栈泄露；恢复后同幂等键重试成功、无半成品（AT-22）
3. （可选，L3）停 Redis：外部 API 以 PG 为权威继续，恢复后对账一致（AT-23）；停 PG：`503`、无部分写入（AT-24）

### R3d 失败/部分成功回传
1. 执行方提交 status=failed（含 error）→ `200` failed，ChatGPT 可读脱敏原因（AT-17）
2. status=partial（output+error）→ `200` partial，终态不可重开（AT-18）

通过标准：无任务丢失、无重复执行副作用、旧 fencing 永不覆盖新结果；故障注入与恢复时间点完整记入证据；注入只在隔离环境，证明未触碰生产。

## 5. 证据包清单（每轮一份，绑定固定 SHA）

- [ ] 环境清单：Hub/Gateway/PG/Redis/对象存储版本、镜像 digest、配置变量名（无密钥值）
- [ ] 每步请求/响应（脱敏：Token/Cookie/凭据打码）、状态码、correlation_id
- [ ] DB 断言结果：任务状态序列、租约/fencing 变化、计数（仅测试数据）
- [ ] 审计事件序列摘录（不含 Token/敏感内容）
- [ ] Artifact 上传/下载 SHA256、大小、MIME
- [ ] 故障注入记录（R3）：注入动作、时间点、恢复动作
- [ ] 缺陷清单：失败步、根因、对策、复测结果（根因不得写「未查明」后关闭）
- [ ] 执行人/执行器标识、起止时间、固定 commit SHA

## 6. 总判据

- 三轮全 PASS 且证据齐全 → 阶段 6 可判通过（仍须阶段 7 生产审批才算正式落地）
- 任一 P0/P1 缺陷未关闭（越权可见、重复领取、旧 fencing 覆盖、幂等串号、终态改写、审计含 Token）→ 整体不通过
- 状态标注只用 PASS/PARTIAL/BLOCKED/FAIL/NOT STARTED；设计完成≠实现、路由存在≠连通、SQLite≠PG、直连 Cue≠AMOS 闭环
- 本包当前状态：**NOT STARTED**（C2 Rev6 已 PASS 限定范围、不再是前置阻塞；前置门禁未齐：Gateway 真实连通、Cue Adapter/真实 E2E 未就绪）
