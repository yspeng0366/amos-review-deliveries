task_id: cue-expansion-batch4-20261212
delivery_sha: c80e54a4797054f352e7fa5067db11c2a6970e7d
review_round: 7
run_id: run-cue-expansion-batch4-20261212-r7-1
verdict: PASS
next_action: Rev7 的 request_id 逐值绑定证据复核通过；剩余六项派发继续保持停止，须另行取得用户明确授权并独立审查派发计划。

# Review — Cue Expansion Batch4 Rev7

## 裁决范围

本轮仅审查固定交付 SHA `c80e54a4797054f352e7fa5067db11c2a6970e7d` 所列六项工件。Rev7 针对 R6 唯一阻断项，新增 submitted 原始事件与 delivered adapter turn 的 request_id 逐值绑定，并加入错配负控。本轮 **PASS** 仅表示 Rev7 的这项证据/对账修订达到本轮复审要求，不代表第四批剩余任务获准派发，也不扩大既有授权范围。

## R6 阻断项复核

已在 `evidence/cue_expansion_batch4_reconcile_check_v5.py` 中看到逐 child 检查：

- 每个 child 的 submitted 原始事件必须恰好一条（由原有事件计数检查约束）。
- submitted event 的嵌套 `detail.detail.request_id` 必须非空，并与该 child 唯一 delivered turn 的 `detail.request_id` 逐值相等。
- submitted event 外层 `detail.provider_ref` 必须等于 mapping 中的 provider_ref。
- delivered turn 的 provider_ref 也必须等于 mapping provider_ref；request_id 在全局 turns 原始行中必须唯一。

Rev7 evidence 中两个 mapped child 均具备一条 delivered turn 和一条 submitted event；各自 request_id 值相等，provider_ref 与 mapping 一致。新增负控将第一个 child submitted event 的 request_id 替换为全零 UUID、保持 delivered turn 和全局 request_id 计数不变，脚本按预期报告错配并拒绝通过。R6 指出的“submitted event request_id 未与 delivered turn 绑定”问题已关闭。

## 其余检查

- **turn 集合与状态**：脚本从 `turns_global` 原始行筛选 mapped children，限定状态为 delivered/deferred；非 delivered turn 携带 request_id 会报错；每个 child 必须恰好一个 delivered turn。
- **原始行复算**：request_id 全局计数、dispatch/event 计数、任务 objective/result 中的工单绑定均从 JSON 原始行计算，而非消费预填汇总布尔值。
- **deferred 配对**：仅接受 `dispatch_deferred_conversation_busy` 类型事件，按 child 与时间窗唯一配对，并拒绝未配对事件。
- **provider window**：检查 newest-first 顺序、stopped 首位语义、时间戳严格递减；另以 user_message 时间戳与 delivered turn submitted_ms 做窗口绑定。交叉窗口交换负控由该时间绑定拒绝。
- **负控**：交付输出记录 10 项负控全部按预期失败，包括 running/failed/unknown 状态、越界 child、重复 request_id、错误 defer 类型、时间顺序错误、额外 dispatch、跨工单窗口交换，以及本轮新增 request_id 错配。
- **Manifest**：manifest 覆盖报告、evidence JSON、v5 checker、checker output；hashcheck 文件对四项均记录 OK。

## 证据限制与未执行事项

本次静态检查了固定 SHA 的报告、原始证据、脚本、输出、manifest 和 hashcheck 文件。没有在本环境独立执行 v5 脚本、重跑负控或重新计算 SHA256；`wave1 problems: []`、10 项负控输出及四项 hashcheck OK 均按交付方记录引用。生产数据库查询来源、provider window 源文件及其原始采集过程未在本轮独立复核，因此不把本轮结果表述为独立生产审计。

## 派发边界

报告提出在 PASS 后继续第四批剩余 6 个任务（3 波、并发 2）。该建议属于交付内容，不构成用户授权。依照此前停步状态，本轮 PASS 不解除停止条件，不批准剩余六项派发、重试、并发调整或其他 agent 扩围。任何后续派发必须由用户另行明确授权，并对新的固定计划与基线独立审查。

## 最终裁决

Rev7 已按 R6 要求将每个 child 的 submitted event request_id 与 delivered turn request_id 逐值绑定，并提供保持全局 request_id 计数不变的错配负控；其他既有对账检查与十项负控输出一致。本轮对 Rev7 证据修订 **PASS（范围受限）**。第四批剩余六项仍保持停止。
