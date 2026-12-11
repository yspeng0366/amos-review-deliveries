# AMOS Cue 扩围第四批报告（并发2 首波 2/2 succeeded，停步触发待裁决）

- 日期：2026-12-12 CST（批次窗口 01:38:56–01:42:32 CST，Asia/Shanghai UTC+8）。
- 授权：用户 2026-12-12 01:37 CST「继续扩围下一批」（选项确认）。前置：第三批 6/6 零人工 PASS（review `7071423`，交付 `dd2c646`）。
- 设计：8 个真实只读文本任务，4 波×并发2（每波两任务先全部 plan 再等待终局），零人工标准（manual `POST /coordinator/run` 禁用，合计 0 次），硬顶 8、无补派；停步条件沿用第三批（对账任一路不符即停批）。
- 边界：仅 Cue 单账号；其他 agent 零派发零改动；不注入不读密钥；schema alembic 全程 005；未改代码未部署。
- 派发门禁：dispatch-gate PASS sha256:fa50dab7216f。

## 1. 结果：首波 2/2 succeeded 零人工，但对账停步触发，批次停在 2/8

- 批前基线（01:38:56 CST）：health/ready 200/200；Cue healthy revision 6；六容器 running restart 0；计数 tasks 40/dispatches 18/turns 24/delivered 15/succeeded 34/unknown 0/in_flight 0/alembic 005；credits 1300。
- 回滚点：批前冻结备份 `/root/amos-backups/amos-db-cue-batch4-20261211T173903Z.dump`（75528B，sha256 `fda0457a…`，pg_restore --list exit 0，TOC 45）；未回滚。
- 并发重叠证据：两任务同波 plan（http 201×2）；轮询样本显示 task1 running 时 task2 draft→queued，in_flight 峰值 2（01:39:32–01:40:04 CST 三个样本），即 AMOS 层双任务确实同时在飞。
- 终局：task1 `AMOS-OPS-20261212-af986097` 81.1s parent+child 双 succeeded；task2 `AMOS-OPS-20261212-69584f47` 149.9s 双 succeeded；manual run 0 次；credits 1300→1300；批后计数 tasks 44/dispatches 20/turns 27/delivered 17/succeeded 38/unknown 0/in_flight 0。

## 2. 停步原因：provider 会话串行化产生 deferred turn 记录

task2 事件链含 `dispatch_deferred_conversation_busy`：Cue 单账号共用同一 provider 会话，第二任务派发时会话忙，被 defer 至 task1 收口后自动续派。由此 task2 的 adapter_turns 有 2 条（`deferred` + `delivered`），波次全局增量 turns+3 而非预期 +2，对账严格判据不符，编排器按停步条件停批，剩余 6 个任务未派发。

恰好一次实质未破：两任务 dispatch 各恰 1 条 completed；delivered turn 各恰 1 条；provider 全分页（14 页/674 事件）每工单 user_message×1 + assistant_message×1，无第二条同工单消息；全局增量除 turns 外严格 tasks+4/dispatches+2/delivered+2/succeeded+4/unknown+0/in_flight+0。多出的仅是 deferred 记账行，不是重复派发或重复发送。

## 3. 待 GPT 裁决

1. deferred turn 记账是否可接受为并发2 的正常形态，对账判据修订为：delivered 严格 = 任务数、turns = 任务数 + deferred 数（且 deferred 必须与 `dispatch_deferred_conversation_busy` 事件一一对应）；
2. 若接受，是否可按修订判据继续剩余 3 波（6 个任务）完成第四批；
3. 若不接受，是否须先改代码（deferred 不落 turn 行或复用同一 turn）再继续。

在裁决前不继续派发。限定：本报告仅认首波 2 任务证据；并发2 在 provider 层实际串行化（会话锁），AMOS 层并发成立但端到端吞吐未提升；更大批量/其他 agent/006–008 迁移/L4/L5/Gateway 仍 PARTIAL，须另行授权。

## 4. 证据

- `evidence/cue_expansion_batch4_ledger.json`（基线/备份/逐任务 plan、事件链、重叠样本、三路对账、provider 分页摘要、stop 记录）
- `evidence/cue_expansion_batch4_confirmations.md`（派发前确认记录）
- `evidence/cue_expansion_batch4_orchestrator.log`（编排器原始输出，含 STOP 行）
- `evidence/MANIFEST_CUE_EXPANSION_BATCH4.sha256` + `evidence/cue_expansion_batch4_hashcheck.txt`
