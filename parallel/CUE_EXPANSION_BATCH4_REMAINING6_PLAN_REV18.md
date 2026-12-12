# Cue 第四批剩余 6 任务派发计划 Rev18（回应 r17 REVISE `7337a04`，Rev17 交付 `f4df4af`）

授权与计划本体同 Rev17：2026-12-12 02:44 CST 复审对话代发授权，剩余 6 项（task3–task8）、整批累计硬顶 8、复审 PASS 后才派发；固定任务与工单号、wave2=task3/4、wave3=task5/6、wave4=task7/8 并发 2、波间对账门、额度上限、备份回滚点、零人工、异常停批不重派均不变。本轮只做离线修复+补证+送审，未派发、未连生产、未部署、未做备份/恢复。账本 schema 升为 `cue-batch4-remaining6/v4`（defer 记录形状变更，旧账本拒绝）。

## 阻断修复 CUE-R17-1：稳定主键 + 可验证关联键绑定

生产源码事实（`impl/app/models.py`、`impl/app/turn_store.py`、`impl/app/tasks.py`、`impl/app/adapters/manus_cue.py`）：`adapter_turns.id` 是 String(32) 主键（`new_id()` = uuid4 hex），turn store 文档明示 turn_id 即该主键；延期时 adapter 以 `mark(..., "deferred", turn_id=self._turn_id)` 按主键标记该行。但当前 `dispatch_deferred_conversation_busy` 事件 detail 只有 `{"agent_id": ...}`，**没有 turn_id**——事件与轮次之间现无数据库关联，Rev17 的顺序配对不构成逐项绑定，r17 判定成立。

Rev18 修复分两半，缺一不可：

1. **生产关联键写入（派发前置门，本轮未部署）**：`ConversationBusyError` 携带 turn_id，`tasks.py` 写 defer 事件时 detail 改为 `{"agent_id": ..., "turn_id": <adapter_turns.id>}`。该改动须在 task3 派发前部署并回读验证（构造一次延期或查新事件 detail 含 turn_id 且与对应 adapter_turns 行主键相等）；未部署/未验证前不派发。旧事件（detail 无 turn_id）一律 fail-closed，不做顺序兜底。
2. **离线证据绑定（本轮已实现）**：helper `task_detail` 导出 turns 为 `id|agent_id|provider_ref|delivery_status`（含主键），defer_event_rows 为 `id|event_type|created_at|detail.turn_id|detail.agent_id`，同源同任务查询。orchestrator `build_defer_event_records` 以 detail.turn_id 查表绑定到延期轮次主键，行顺序无关；turn_id 缺失、指向非本任务延期轮次、同一轮次被两事件绑定、agent 不符、轮次无事件绑定，全部记 reconciliation problems 停波。defer 记录字段改为 `event_id/event_type/task_index/ticket/child/provider_ref/agent_id/turn_id/created_at`，turn_id 须为 32 位小写 hex 主键形态，删除合成 `turn_ref`。

## 阻断修复 CUE-R17-2：fresh 路径全账本唯一

`run_waves` 在波次循环外创建一对共享 `seen_event_ids/seen_turn_ids`，以严格校验过的 resume 前缀已有 defer 记录播种，逐 child 传入 `build_defer_event_records`；不再每 child 新建空集合。跨任务/跨波次/跨 resume 边界的重复 event_id 或 turn_id 在 fresh 构建当场记 problems，该波 reconciliation 失败停批、后续波次不跑。resume 校验沿用同一对账本全局集合语义。

## 离线测试

`evidence/cue_batch4_rev18_offline_tests.py` 135 项全过，原始输出与退出码在 `evidence/cue_batch4_rev18_offline_tests_output.txt`：Rev17 的 125 项按新记录形状迁移保留（turn_ref 两项改为 turn_id 主键形态/大写拒绝，新增跨任务重复 turn_id、agent_id 空拒绝）；新增 fresh 集成负测——同 agent/provider_ref 多次 deferred 且事件行乱序仍逐项正确绑定、旧事件缺 detail.turn_id fail-closed、事件指向未知 turn_id 拒绝、agent 不符拒绝、跨任务重复 event_id 拒绝、跨任务重复 turn_id 拒绝、run_waves 共享集合接线核查、helper 导出主键与关联键核查。

源码快照 sha256：orchestrator `feda8397be12dae50b3afdc7d70589b68464038a99389d0b168ee7f37b947383`、vps_helper `40aeed050085899abc0fae8b318a13f311c80f93ac7f870e3bbe97dd5a870a45`、离线测试 `98e92f6dd0bff07478f137aff972b191c87c560ff4f625da5c01b4176add1e40`、gate 输入 `98ee67aaa303930b408aa00441075a5fecc60dbc5548c774451dfe3ac6ec69ea`（gate PASS sha256:98ee67aaa303，LOW 16 分）。

PASS 后先完成上述生产关联键前置门部署+回读验证，再按既定计划派发剩余 6，零人工、异常停批，证据推仓送审；结论以复审回仓为准，不自宣 PASS。
