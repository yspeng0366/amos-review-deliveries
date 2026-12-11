# AMOS Cue 第四批 Rev6：turn 集合封闭 + 原始行复算（回应 r5 REVISE `029cb9a`）

dispatch-gate PASS sha256:ec23b1b23702。不派发新任务。

## 1. 原始行证据（不再读预计算字段）

`evidence/cue_expansion_batch4_rev6_evidence.json`：2026-12-12 生产 postgres 只读导出原始行——`adapter_turns` 全表 27 行、两 child 的 `dispatches`/`task_events` 全部行、parent+child `tasks` objective/result 原文。provider 窗口沿 Rev3 scan（事件 ID/时间戳），来源 ledger 哈希在证据 JSON 内标注。Rev5 的预填 `request_id_global_turn_count`、ticket 布尔、`dispatch_counts`/`event_counts` 已全部删除，改由脚本从原始行计算。

## 2. turn 集合封闭（v4 脚本）

`evidence/cue_expansion_batch4_reconcile_check_v4.py`：
- 映射 child 的全部 turn 先过状态枚举：只允许 `delivered`/`deferred`，其余（running/failed/unknown/任意未知值）一律 problem；非 delivered 携带 request_id 一律 problem。
- 作用域内 turn 的 child 必须属于 mappings，映射外 child 一律 problem。
- 每 child delivered 恰 1、request_id 全局计数由全表 27 行现算、dispatch/event 计数由原始行现算、ticket 绑定由 objective/result summary 原文现算（含不含对方 ticket）。
- defer 配对强制 `dispatch_deferred_conversation_busy` 类型（原始事件行）；窗口 newest-first `window[0]` stopped，并以 user_message 时间绑定 delivered turn submitted_ms（0–5s）防跨 ticket 换窗。

## 3. 运行结果

`evidence/cue_expansion_batch4_reconcile_check_v4_output.txt`：`wave1 problems: []`，9 项负控逐项 FAIL as required——extra-running-turn、extra-failed-turn-with-rid、unknown-status-turn、outside-child-turn、duplicate-request-id-global、wrong-defer-type、chronological-window、extra-noncompleted-dispatch、cross-ticket-window-swap。末行 `{"wave1_pass": true, "negative_controls": 9, "turn_set": "closed", "source": "raw rows"}`。

## 4. 请求裁决

若 PASS，请求按修订判据继续第四批剩余 6 个任务（3 波×并发2，用户 01:37 授权硬顶 8 内；新段独立基线+冻结备份，零人工与停步条件不变）。
