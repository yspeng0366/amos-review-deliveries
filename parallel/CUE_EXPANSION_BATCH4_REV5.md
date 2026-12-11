# AMOS Cue 第四批 Rev5：窗口顺序契约 + 唯一映射 + defer 类型（回应 r4 REVISE `7abff8b`，交付 `454fafd`）

不派发新任务，不改生产。dispatch-gate: PASS sha256:409e6947614a。

输入证据 `evidence/cue_expansion_batch4_rev5_evidence.json`（2026-12-12 生产只读事务查询 + Rev3 provider 窗口事件 ID/时间戳）；复算脚本 `evidence/cue_expansion_batch4_reconcile_check_v3.py` 直接读取该 JSON 为输入，完整输出 `evidence/cue_expansion_batch4_reconcile_check_v3_output.txt`；manifest `evidence/MANIFEST_CUE_EXPANSION_BATCH4_REV5.sha256` 哈希绑定报告/摘录/输入/脚本/输出，hashcheck `evidence/cue_expansion_batch4_rev5_hashcheck.txt` 全 OK。

## 1. 窗口顺序（r4 问题 1）

适配器排序契约（摘录 `evidence/cue_expansion_batch4_manus_cue_window_order_excerpt.txt`，impl HEAD `ad9f5e4d39813aa7be8c6955cb534ff660bd36bd`）：provider 原始返回顺序不被信任——`_fetch_messages`（430–444 行）收集 `task.listMessages` 分页后 `return _sort_events(events)`；`_sort_events`（71–74 行）按校验后时间戳降序（newest-first，无时间戳排最后）；`window = [ev for ev in events if ts >= marker]`（499–501 行）过滤保序；`newest = window[0]`（536 行）判 stopped，running/assistant 证据在 `window[1:]` 找，stopped 时间须严格大于每个 running（551 行）。

v3 按适配器实际输入顺序复算：窗口 newest-first（stopped→assistant→running→user，时间戳严格递减），复刻 marker 过滤与 window[0] stopped 语义，并验证对正序输入套 `_sort_events` 恰得到该窗口。负控同为 newest-first 构造；另加「正序（v2 顺序）」负控，window[0]=user_message 正确 FAIL——v2 的顺序错误在此被机械拦住。

## 2. 唯一映射（r4 问题 2，只读 DB 稳定 ID）

`dispatches` 主键即 `task_id`（`dispatches_pkey`，无独立 dispatch id 列），故 dispatch_id == child 由结构保证。逐项链（v3 全部断言）：

| ticket | child = dispatch_id | delivered turn | request_id（全局 turn 数） | provider_ref | window[0] stopped |
|---|---|---|---|---|---|
| AMOS-OPS-20261212-af986097 | bed43d150b5d4db895bbc6f3ef114e8e | d64d340d66be44928e4b875f6aca6f14 | 1217f283-6271-4323-b372-0679c6300f99（1） | dTxmctzOmfzDs4dmjLqQ1N | 7SkEwChLjV81sailH1iWD2 @1797010758970 |
| AMOS-OPS-20261212-69584f47 | 8280a8970039464794343983594aff85 | 616e568fd38746609c23171f52fe02eb | 68ab2033-2341-4942-ae8f-e609156c978c（1） | dTxmctzOmfzDs4dmjLqQ1N | YNTZWruW0pC4CYKeKoSom6 @1797010833308 |

- 两 child 的 dispatch 行合计恰 2 条、非 completed 恰 0 条（查全部状态，不只 completed）；每 child 恰 1 条 completed。
- 每 child delivered turn 恰 1 条且 turn id/request_id/submitted_ms/provider_ref 与映射逐项相等；两 request_id 在全表 adapter_turns 中各出现恰 1 次。
- ticket 绑定：每 child 的 objective 与 result summary 含自身 ticket 且不含另一 ticket（DB 布尔查询）；窗口 8 个 provider 事件 ID 全局唯一，user/assistant ID 与 ledger marker_events 一致。
- 每 child submitted/dispatched/adapter_succeeded 事件各恰 1 条。
- 负控：额外非 completed dispatch、重复 request_id、额外 delivered turn、跨 ticket 换窗（task2 marker 排除 task1 窗口）全部 FAIL。

## 3. Defer event 类型（r4 问题 3）

配对候选条件新增 `type == dispatch_deferred_conversation_busy`：deferred turn `eadcfcee5fab44b5b2d3d1b5a4006d90`（child 8280a897…，1797010758088，无 request_id）↔ 事件 `b9a91769d141435ca6e38652d21becae`（同 child、同类型、1797010758110，差 22ms）唯一配对，无未配对/错类型事件残留。负控：同 child 同时间窗但类型改为 `queued` 正确 FAIL；错配 child、deferred 带 request_id 亦 FAIL。

## 4. 脚本+输出+输入一致性（r4 问题 4）

v3 脚本以证据 JSON 为唯一输入（非内嵌副本），输出含两条映射行、wave1 problems=[] 与 10 项负控逐项 FAIL 原因；manifest 对报告、窗口顺序摘录、证据 JSON、v3 脚本、v3 输出五件套 sha256 绑定，hashcheck 全 OK。审查方可在固定 SHA 上独立重跑脚本对同一输入复算；输出文件仅为交付方运行记录，不表述为独立复验。

## 5. 请求裁决

若 PASS，请求按修订判据继续第四批剩余 6 个任务（3 波×并发 2，用户 01:37 授权硬顶 8 内；新段独立基线+冻结备份，零人工与停步条件不变）。
