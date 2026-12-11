task_id: cue-expansion-batch4-20261212
delivery_sha: ca603db21c9b216cc4b0d315b529142f0e82a048
review_round: 5
run_id: run-cue-expansion-batch4-20261212-r5-1
verdict: REVISE
next_action: 补齐对所有 turn 状态及映射外 turn 的封闭校验，并提供可追溯的原始查询结果/计算依据后，以新固定 SHA 复审。

# Review — Cue Expansion Batch4 Rev5

## 裁决范围

本结论仅针对交付 SHA ca603db21c9b216cc4b0d315b529142f0e82a048 中列出的六项工件。Rev5 对 R4 指出的窗口顺序、唯一映射和 defer 类型问题作出了实质修订；但当前复算脚本仍有未覆盖的 turn 状态，且若干关键断言依赖证据 JSON 中预先填入的汇总字段，未能从随交付的原始记录独立复算。因此 verdict 为 **REVISE**。

## 已解决的 R4 问题

1. **窗口顺序**：适配器摘录明确 _fetch_messages 返回 _sort_events(events)，按经校验时间戳降序排列；marker 过滤保留顺序，window[0] 是最新事件。v3 以 newest-first 窗口检查 stopped，并提供 chronological-order 负控。两条样本窗口的 stopped、assistant、running、user 顺序及时间戳递减关系在交付数据中一致。
2. **映射与 dispatch 数量**：脚本检查两条 mapping 的 ticket/child/dispatch/turn/request_id 唯一性、每 child 一条 completed dispatch、dispatch_id 与 child 对应，以及额外非 completed dispatch 负控。
3. **defer 类型**：配对候选要求 dispatch_deferred_conversation_busy，并检查同 child、5 秒窗口、唯一配对、无 request_id；错类型和错 child 负控均被拒绝。
4. **交付运行记录**：输出记录包含两条样本映射、wave1 problems: [] 及 10 项负控失败结果。此处仅确认交付记录内容，不将其表述为本次独立重跑结果。

## 阻断 PASS 的问题

### 1. turn 集合未封闭，未知状态与额外 turn 会漏过

check() 仅对 status == delivered 的 turn 做每 child 恰一条检查，并单独遍历 status == deferred。它没有：
- 拒绝 turns_all_for_children 中其他状态（例如 running、failed、unknown 或任意未识别状态）；
- 验证每一条 turn 的 child 都属于本次 mappings；
- 验证每一条 turn 都被归入明确允许的状态/处理分支；
- 检查未知状态 turn 是否携带 request_id，或是否构成额外执行尝试。

因此，向证据 JSON 添加一条映射 child 的 failed/running turn，或添加一条映射外 child 的 turn，现有 check() 仍可能返回空问题列表。当前 extra-delivered-turn 负控只覆盖额外 delivered turn，不能证明所有额外 turn 都会被发现。请将 turn 集合封闭：先校验 child 集合，再对每条 turn 的状态做显式枚举/拒绝未知值，并为每类允许状态定义数量与关联约束；增加未知状态、额外 running/failed turn、映射外 child turn 的负控。

### 2. 若干“全局唯一/来源绑定”断言只是读取预计算字段

- request_id_global_turn_count 是证据 JSON 中的预填数字；脚本只检查其等于 1，并未从可见的全局 turn 原始行集合计算该计数。
- ticket_in_child_objective、ticket_in_child_result_summary 等布尔值同样是预计算结论，原始 objective/result summary 文本未随证据提供，无法复核这些布尔值。
- dispatch_counts 和 event_counts 也是输入汇总字段；脚本对它们做一致性检查，但不能从原始 dispatch/event 行重新计算。
- provider 窗口数据说明来源于 Rev3 的 provider window/ledger 记录，但本次固定 SHA 的六项工件没有包含该来源记录本身。

请提供这些断言所依赖的只读查询结果或可复算的原始行/字段（敏感值可按稳定、可交叉核验的方式脱敏），并由脚本直接计算 request_id 全局次数、ticket 文本绑定、dispatch/event 计数及 provider 窗口映射。否则目前只能确认 JSON 内部自洽，不能确认它与底层记录一致。

### 3. Manifest 校验记录不在本次交付清单内

manifest 列出五个 SHA256 项，报告称 cue_expansion_batch4_rev5_hashcheck.txt 全部 OK，但该 hashcheck 文件不在本次六项工件中，也未被 manifest 列出。当前只能看到 manifest 声明和脚本输出，不能据此声称本次审查已独立完成 SHA256 校验。下轮请将可复核的 hashcheck 命令及完整输出纳入交付，或在报告中明确其证据位置和固定版本。

## 运行与授权边界

本次未连接生产数据库、未执行只读 SQL、未独立运行 v3 脚本；生产只读事务、窗口来源和 hashcheck 均按交付方证据陈述处理。此 verdict 不批准继续派发剩余六个任务，也不构成新的生产执行授权。现有停止状态保持不变；待上述缺口在新固定 SHA 中关闭后再复审。

## 结论

Rev5 的窗口排序修正、defer 类型约束及已覆盖的负控方向正确，R4 的主要逻辑矛盾已得到针对性修补。但 turn 集合未封闭和关键来源断言不可复算是实质性证据缺口，故本轮 **REVISE**。
