task_id: cue-expansion-batch4-20261212
delivery_sha: 454fafd66f29919799e1740cfeb7f014ae19f24a
review_round: 4
run_id: run-cue-expansion-batch4-20261212-r4-1
verdict: REVISE
next_action: 修正窗口顺序并按适配器的 window[0] 语义验证终态；补齐 defer event 类型、dispatch/request_id 唯一关联及 ticket-child 映射，再提交固定版本复算证据。

# Review — Cue Expansion Batch4 Rev4

## 裁决范围

仅审查固定交付提交 `454fafd66f29919799e1740cfeb7f014ae19f24a` 中列出的 Rev4 报告、manifest、stopped 源码摘录和 v2 复算脚本，并读取脚本所引用的输出文件。未审查移动分支，也未执行任何新任务派发。

## 已改善的部分

1. Rev4 补充了 `manus_cue.py` stopped 分支 489–560 行摘录，并标注实现 HEAD `ad9f5e4d39813aa7be8c6955cb534ff660bd36bd`。摘录显示：仅当本适配器有提交 marker、当前 turn window 有活动证据，且最新事件为 stopped 时才可能报告 succeeded；无上下文、无事件或证据不足时保持 unknown。该逻辑回应了 R3 对缺失源码证据的意见。
2. deferred turn `eadcfcee5fab44b5b2d3d1b5a4006d90` 与 defer event `b9a91769d141435ca6e38652d21becae` 具有相同 child，时间差 22ms（脚本时间戳为 1797010758088 与 1797010758110），并且 deferred detail 未带 request_id。脚本增加了单次使用配对、5 秒窗口和 deferred reason 检查。
3. 脚本增加了重复 completed dispatch、错配 child、缺失/过期 stopped、deferred 携带 request_id 等负向样例。交付的输出文件记录了基础样例无 problems 及五项负控触发失败。
4. 报告明确写明“不派发新任务”，当前材料本身没有声称已执行剩余六项。

## 必须修正的问题

### 1. Provider window 顺序与适配器实际判定方向相反

源码摘录第 536 行使用 `newest = window[0]`，第 542 行随即以该元素判断 stopped；第 544–546 行也只在 `window[1:]` 中寻找更早的 running 事件。因此适配器要求传入窗口以最新事件在前（或至少要求 window[0] 为最新事件）。

但 v2 脚本的两个 `WINDOWS` 样例都按时间正序排列：user_message、running、assistant_message、stopped；其检查只验证时间戳递增，并把列表末尾的 stopped 当作最新事件。这个样例顺序下，若直接按摘录中的适配器逻辑读取，`window[0]` 是 user_message，不是 stopped。脚本没有调用/复现适配器的排序过程，也没有按适配器输入顺序验证 `window[0]`，所以它并未证明这两条真实窗口会被适配器映射为 succeeded。

请固定窗口排序契约，并用与适配器一致的实际输入顺序复算；负控也应按同一顺序构造。此项是当前 verdict 的主要阻断点。

### 2. Dispatch 与 provider execution 之间仍没有唯一关联证明

脚本中的 `DISPATCHES` 只有 `child` 和 `status`，没有 dispatch ID、request_id 或 provider execution ID。它只统计每个 child 的 completed 数量为 1；这不能证明 delivered turn 中的 request_id 唯一，也不能证明该 request_id 对应唯一 dispatch/provider execution。它也没有检查同一 child 是否另有非 completed 的额外 dispatch。

此外，`WINDOWS` 的 ticket key 没有映射到 child、delivered turn ID 或 request_id。因而当前复算不能证明两个 provider 窗口分别属于所列的两条 delivered turn，更不能排除跨 ticket/跨 child 错配。

请补入稳定 ID，并验证 child → delivered turn → dispatch → request_id/provider execution → provider ticket/window 的逐项唯一映射；同时检查不允许存在的额外 dispatch/execution。

### 3. Defer event 配对没有验证事件类型

配对候选只按 child、时间差和 event ID 是否已使用筛选；尽管数据含有 `type` 字段，代码没有要求它等于 `dispatch_deferred_conversation_busy`。因此同 child、时间接近的其他类型事件也可能被当成 defer event 配对通过。

请把预期 event type 纳入候选条件，并加入“同 child、同时间窗但 event type 错误”的负控。

### 4. 交付输出不是独立复算证明

`..._v2_output.txt` 记录了脚本预期输出，但本次审查没有独立运行该脚本，也没有独立重放 DB/provider 原始数据。故输出可作为交付方运行记录，不能表述为本次独立复验。修正上述逻辑后，应提交对应脚本、完整运行输出及其输入证据的一致性材料。

## 结论与边界

**REVISE。** Rev4 对源码摘录和 deferred 逐条配对有实质进展，但窗口顺序与适配器读取语义冲突，且 dispatch/execution 与 provider ticket 的唯一映射仍未闭合。当前不能据此批准继续第四批剩余六个任务，也不能把 wave1 reconciliation 认定为已被完整证明。

保持停步：不派发剩余任务、不重试、不扩大并发或批次。修正后须针对固定 SHA 重新提交审查；本 verdict 只针对本次固定 SHA 的证据，不评价未提交的实现状态。
