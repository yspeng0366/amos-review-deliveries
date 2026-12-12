# Cue 第四批剩余 6 任务派发计划 Rev17（回应 r16 REVISE `2f925e7`，Rev16 交付 `61d1ab0`）

授权与计划本体同 Rev16：2026-12-12 02:44 CST 复审对话代发授权，剩余 6 项（task3–task8）、整批累计硬顶 8、复审 PASS 后才派发；固定任务与工单号、wave2=task3/4、wave3=task5/6、wave4=task7/8 并发 2、波间对账门、额度上限、备份回滚点、零人工、异常停批不重派均不变。本轮只做离线修复+补证+送审，未派发、未连生产、未做备份/恢复。账本 schema 升为 `cue-batch4-remaining6/v3`。

## 阻断修复 CUE-R16-1：结构化延期事件证据逐项绑定

1. **结构化记录**：`defer_events` 不再是字符串列表，而是记录列表，每条恰含 `event_id`（稳定标识、格式校验）、`event_type`（恰为 `dispatch_deferred_conversation_busy`）、`task_index`、`ticket`、`child`、`provider_ref`、`turn_ref`（延期 adapter turn 的 `agent|provider_ref|deferred` 引用）、`created_at`（可解析时间）。缺字段、多字段、类型不符一律拒绝。
2. **逐项关联校验**（`defer_event_problems`，fresh 与 resume 共用）：每条记录的 task_index/ticket/child/provider_ref 须与本任务逐项相等，turn_ref 的 provider_ref 段须与本任务相等且状态段恰为 deferred；event_id 与 turn_ref 在整本账本内唯一，重复事件、重复轮次、伪造前缀字符串全部拒绝。
3. **运行路径同源构建**（`build_defer_event_records`）：helper 新增 `defer_event_rows`（`id|event_type|created_at`，按 created_at,id 排序），orchestrator 按稳定顺序把延期 turn 与事件逐项配对构建记录并走同一校验；数量不符、行畸形、身份不符记入 reconciliation problems，停波不派发后续。
4. **布尔计数拒绝**：`delivered_turns` 须为非布尔整数恰 1，`True` 不再借 `True == 1` 通过。

Rev16 已验收项保持：turns 增量绑定、provider 路绑定、resume 身份/连续前缀/固定工单与锚点语义校验、helper SQL 参数绑定、request_id 逐值绑定、gate 证据可复核。测试 fixture 改为结构化记录（每波 turns+3 = delivered 2 + 首任务 deferred 1 带结构化事件）。

## 离线测试

`evidence/cue_batch4_rev17_offline_tests.py` 125 项全过，原始输出与退出码在 `evidence/cue_batch4_rev17_offline_tests_output.txt`：Rev16 全部 108 项保留；新增 17 项——prefix-only 伪造字符串、跨任务重复 event_id、同任务重复记录、task_index/ticket/child/provider_ref 关联不符、事件类型错、event_id 格式错、缺字段、多字段、turn_ref 引用不符/状态不符、created_at 畸形、`delivered_turns=true` 拒绝，以及 fresh 路径构建记录正例与伪造行拒绝。

源码快照 sha256：orchestrator `cd7ae79aa28affb4924e24e263dc1b4d7cbeb2da50acaa6458dbfac0fe02da8d`、vps_helper `5aeb933d01c4fa04e8d074f06a88e763a84e2e82b0b410f8f346c90d3c07cc6f`、离线测试 `366d75dac3cbcdef105e6b7bd132c532d920d3c588dd323695a18b600d230488`、gate 输入 `27c5dcec2ce356e13dcd85392715713f8820bfa572a469cebe3f3b087585c859`。

PASS 后按既定计划派发剩余 6，零人工、异常停批，证据推仓送审；结论以复审回仓为准。
