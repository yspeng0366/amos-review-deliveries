# AMOS 生产接线灰度 Step3 证据（Cue 单账号首批 1 个真实任务）

- 授权口径：用户 2026-12-11 23:16 授权生产接线灰度，仅 Cue、限额首批 1 个真实任务、异常立即停并报告回滚。
- 前置：Step1/2 完成，备份 `/root/amos-backups/amos-db-prod-wiring-step12-20261211T151749Z.dump`，registry Cue healthy/submit_verified/revision6，health 200。
- 执行：2026-12-11 15:19:45–15:24:20 UTC（23:19–23:24 CST），VPS 96.44.177.20 生产 `/opt/amos`，正式 `POST /coordinator/plan`（required_agents=["cue"]），全程只派发 1 次、无重试盲发；未读/未打印任何密钥值（管理员令牌仅在 VPS 本机脚本内读取使用）。

## 派发前基线

- `GET /health` → 200 `{"status":"ok"}`
- `GET /agents/cue` → 200，status=healthy，revision=6，submit verified=true，manual_handoff verified=true
- DB 计数 tasks|dispatches|adapter_turns|delivered|succeeded = `14|5|11|2|6`（与 Step1/2 快照 tasks=14/dispatches=5/turns=11 一致）
- Manus credits（连接器只读）：total=1300（free=1000，refresh=300）

## 唯一一次派发

- 任务内容（非 marker 真实小任务，无害只读产出）：「请列一份 5 项的 AMOS 运维巡检清单，每项用一句话说明检查什么、为什么重要。只输出清单本身，不要执行任何操作。工单号 AMOS-OPS-20261211-8c3a378f，请在清单末尾单独一行注明工单号。」
- `POST /coordinator/plan` → **201**，status=planned，selected=["cue"]，problems=[]（其余 agent 均按既有规则 excluded：manual_handoff 非自动派发 / fake-* revoked / hark·today·xiaodou blocked）
- parent_task_id = `07234860d4474912b9714af85b5e43f4`
- child_task_id = `da79d6435b034e3ebfcce1375c248e98`（agent_id=cue）
- provider_ref = `dTxmctzOmfzDs4dmjLqQ1N`（绑定 Cue Agent 任务，与闭环验收同一 provider 任务）
- requester = `prod-wiring-step3-grayscale`

## 回收过程（含 unknown 处置，未重派）

child 事件链（UTC）：
created 15:19:46 → enqueued 15:19:48 → lease_acquired 15:19:49 → queued → submitted 15:19:50 → dispatched → running → polled 15:19:51 → **adapter_unknown**（首轮 poll 时 provider 尚在运行，adapter 映射 unknown）→ lease_released 15:19:53。

- worker 对非 provisional-marker 的 unknown 任务停驱（worker.py:56 设计：unknown 冻结、防盲重发），child 停在 unknown；DB 当时已确认 dispatch=submitted×1、turn=delivered×1，恰好一次送达成立。
- provider 侧只读核验（Manus 连接器）：task status=stopped；工单号在消息中恰出现 2 次 = user_message×1（id fWNeHYqdHg2DCIkUOnkMKA）+ assistant_message×1（id oWzhieBpBO0FpOdna0m1Hl），无重复派发。
- 恢复走正式 `POST /coordinator/run/{parent}`（unknown 只 poll/collect、dispatch 记录防重派）→ 200，parent status=succeeded；child 事件续：lease_acquired 15:24:11 → polled → adapter_succeeded 15:24:13 → result_collected/result_applied 15:24:17 → lease_released。
- 终局：**parent succeeded，child succeeded**，completed_at 2026-12-11T15:24:17Z（provider 结果 completed_at 15:19:57Z）。

## 结果摘要

Cue 产出 5 项 AMOS 运维巡检清单（每项一句话）：①六容器健康/重启次数 ②迁移版本/任务积压/worker 恢复 ③DB 与 Silo 备份及抽样恢复 ④Caddy 仅绑 127.0.0.1:8080、鉴权与 SSH 隧道 ⑤磁盘/内存/Swap/容器资源/脱敏日志与 Xray/Hysteria。末尾单独一行注明工单号 AMOS-OPS-20261211-8c3a378f，与要求一致。evidence kind=manus_task，usage={}。

## 恰好一次对账

- DB child dispatches：**1 条，completed**（provider_ref 一致）
- DB child adapter_turns：**1 条，delivered**（provider_ref 一致）
- DB 同 parent children：**1**
- 全局计数事后 tasks|dispatches|turns|delivered|succeeded = `16|6|12|3|8`，较基线增量 = tasks+2（parent+child）、dispatches+1、turns+1、delivered+1、succeeded+2，与单次派发严格对应，无多余写入。
- provider 侧：工单号 user×1 + assistant×1（见上），同一绑定任务，无第二任务产生。
- credits 事后 total=1300（free=1000/refresh=300），与派发前一致，未见扣费读数变化（usage 为空，扣费口径仍未文档化，与闭环报告口径一致）。

## 事后读回

- `GET /health` → 200 ok
- `GET /agents/cue` → 200，status=healthy，revision=6（未变），submit/manual_handoff verified=true
- 无 401、无限流、无重复派发、无 registry 异常；未触发停步/回滚条件。

## 观察项（供后续灰度决策，非本次异常）

- 非 marker 真实任务首轮 poll 若 provider 未完成即落 `unknown`，worker 不自动续驱，需 `POST /coordinator/run/{parent}` 回读对账才能收尾（本次即如此，约 4.5 分钟后人工触发 run 收口）。生产常态接线前建议修 adapter poll 映射（running 不应映射 unknown）或 worker unknown 续驱，否则每个真实任务都要人工 run。
- 本次限额 1 个任务已用满，未再派发。
