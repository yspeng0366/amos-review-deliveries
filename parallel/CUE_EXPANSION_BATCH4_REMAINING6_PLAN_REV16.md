# Cue 第四批剩余 6 任务派发计划 Rev16（回应 r15 REVISE `a1bf584`，Rev15 交付 `34576d2`）

授权与计划本体同 Rev15：2026-12-12 02:44 CST 复审对话代发授权，剩余 6 项（task3–task8）、整批累计硬顶 8、复审 PASS 后才派发；固定任务与工单号、wave2=task3/4、wave3=task5/6、wave4=task7/8 并发 2、波间对账门、额度上限、备份回滚点、零人工、异常停批不重派均不变。本轮只做离线修复+补证+送审，未派发、未连生产、未做备份/恢复。

## 阻断修复 CUE-R15-1：turns 锚点绑定 deferred 证据（持久化模型）

选复审给出的第一种一致模型：deferred turns 允许，但必须有持久化证据，fresh 与 resume 同一口径。

1. **运行路径持久化**（`run_waves` 对账段）：每任务记录新增 `delivered_turns`（delivered turn 计数）、`deferred_turns`（deferred turn 计数）、`defer_events`（`dispatch_deferred_conversation_busy` 事件原文列表），与既有校验（delivered 恰 1、deferred 数 == defer 事件数）同源写入账本。原先 `deferred_total` 读的 `rec["deferred_turns"]` 现在真实落账，不再恒为 0。
2. **恢复校验逐任务绑定**（`validate_resume_ledger`）：`deferred_turns` 须为非负整数（bool 拒绝）、`defer_events` 须为列表且长度恰等于 `deferred_turns`、每条须以 `dispatch_deferred_conversation_busy` 开头、`delivered_turns` 须恰为 1；任一缺失/矛盾 fail-closed。
3. **波次增量绑定**：`global_delta.turns` 须恰等于 `2 + 本波两任务 deferred_turns 之和`，且与 counts_before→baseline_after.counts 的 turns 差值相等。原 `turns >= 2` 的开放口径删除；自洽但无 deferred 证据的 turns_delta>2 账本被拒绝，恢复门不再弱于 fresh 门。

Rev15 已验收项保持：provider 路绑定、resume 身份/连续前缀/固定工单与锚点语义校验、helper SQL 参数绑定、request_id 逐值绑定、gate 证据可复核。测试 fixture 的每波 turns+3 现在语义自洽：delivered 2 + 首任务 deferred 1（带 defer 事件）。

## 离线测试

`evidence/cue_batch4_rev16_offline_tests.py` 108 项全过，原始输出与退出码在 `evidence/cue_batch4_rev16_offline_tests_output.txt`：Rev15 全部 96 项保留；新增 turns 绑定 12 项——自洽 turns_delta=4 无匹配 deferred 证据拒绝（走 `validate_resume_ledger` 全路径）、deferred 证据移除/事件缺失/计数不符/事件种类错/负数/bool/字段缺失拒绝、delivered_turns 非 1/缺失拒绝、turns_delta=2 无 deferred 接受、turns_delta=4 带足额 deferred 证据接受。

源码快照 sha256：orchestrator `bf72af96f7c72890533962c75db3265c04ab40489ce226323f9417728c344f8f`、vps_helper `321ce1d2df0f57d55350e720cd00cdaf88163673fbcfa2c6aee58ede6d1331bf`（未改）、离线测试 `781f8a0e7b1159b66c299726ff3a62199029b909ffd2c4da59abffcb71a89a81`、gate 输入 `e9dfa6e834faadc2e9629928d7cbdb2b933a7b71660b8379f65d58a5d790b98b`。

PASS 后按既定计划派发剩余 6，零人工、异常停批，证据推仓送审；结论以复审回仓为准。
