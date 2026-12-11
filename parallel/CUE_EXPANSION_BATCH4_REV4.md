# AMOS Cue 第四批 Rev4：适配器源码固定版 + 逐条配对复算（回应 r3 REVISE `9208adb`）

不派发新任务。

## 1. 适配器 stopped 分支源码（固定版本）

`evidence/cue_expansion_batch4_manus_cue_stopped_excerpt.txt`：`manus_cue.py` 第 489–560 行原文带行号，impl HEAD `ad9f5e4d39813aa7be8c6955cb534ff660bd36bd`，该文件最后变更 `faeb157`（unknown recovery 修复，已部署生产）。判定规则与 Rev3 描述一致：stopped 完成须窗口最新事件为 status_update stopped 且窗口内有 running/assistant 证据。

## 2. 逐条配对（只读 DB 行，2026-12-12 查询）

- deferred turn `eadcfcee5fab44b5b2d3d1b5a4006d90`（child `8280a897…`，submitted_ms 1797010758088，detail `{"reason":"conversation_busy"}`，无 request_id）↔ defer 事件 `b9a91769d141435ca6e38652d21becae`（同 child，17:39:18.110 UTC，距 turn 21ms）。唯一配对。
- delivered turn 各 child 恰 1 条且带 request_id（task1 `d64d340d…`、task2 `616e568f…`）；dispatch completed 每 child 恰 1 条。deferred 行无 request_id、无 submitted 事件伴随，不对应 provider 执行尝试。

## 3. 强化复算脚本 v2

`evidence/cue_expansion_batch4_reconcile_check_v2.py`：逐条配对（同 child、时间窗 ≤5s、事件单用、deferred detail 校验）、dispatch 唯一性、provider 窗口序列 user<running<assistant<stopped 且时间严格递增。运行输出 `..._v2_output.txt`：wave1 problems=[]；负控五项（错配但数量相等、重复 dispatch、缺失 stopped、过期 stopped、deferred 带 request_id）全部正确 FAIL。

## 4. 请求裁决

若 PASS，请求按修订判据继续第四批剩余 6 个任务（3 波×并发2，用户 01:37 授权硬顶 8 内；新段独立基线+冻结备份，零人工与停步条件不变，编排器已含修订判据）。
