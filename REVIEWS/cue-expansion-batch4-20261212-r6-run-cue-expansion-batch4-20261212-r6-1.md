task_id: cue-expansion-batch4-20261212
delivery_sha: a54491e6f4239ea2d62ec1dbe775b705eaa9b1a3
review_round: 6
run_id: run-cue-expansion-batch4-20261212-r6-1
verdict: REVISE
next_action: 在 v5/v4 复算中将每条 delivered turn 的 request_id 与对应 child 的 submitted 原始事件 request_id 逐值绑定，并增加错配负控后提交新固定 SHA。

# Review — Cue Expansion Batch4 Rev6

## 裁决范围与结论

本次按固定 SHA `a54491e6f4239ea2d62ec1dbe775b705eaa9b1a3` 检查所列六项工件。Rev6 已显著补强 R5 的缺口：turn 状态枚举、原始行计数、ticket 文本校验、defer 事件类型和 hashcheck 交付均有改进。但仍缺少一条关键的跨表关联断言：**数据库 delivered turn 的 request_id 没有与同一 child 的原始 submitted event 中嵌套 request_id 做逐值相等校验**。因此本轮为 **REVISE**。

## 已解决的 R5 项

1. **turn 状态封闭**：v4 对映射 child 的全局 turn 行检查仅允许 delivered/deferred，拒绝其他状态；非 delivered turn 携带 request_id 也会报错。运行输出包含 running、failed、unknown 负控。
2. **原始行复算**：证据 JSON 提供全局 27 条 adapter_turns 行、child dispatch/event 行及 parent/child task objective/result 原文；脚本从这些行计算 request_id 全局计数、dispatch/event 数量及 ticket 文本绑定，不再读取 Rev5 的预计算 count/boolean。
3. **defer 约束**：从原始 task event 行按 `dispatch_deferred_conversation_busy` 类型、child 和时间窗配对，错类型负控失败。
4. **窗口顺序与映射**：窗口 newest-first，按 stopped/assistant/running/user 顺序和时间戳递减检查；user_message 与 delivered turn 的时间绑定用于基础断言及跨 ticket 换窗负控。
5. **Manifest/hashcheck**：manifest 的四项摘要与 hashcheck 输出文件均已交付，hashcheck 对四个目标文件逐项报告 OK。此处确认交付材料相互对应；本次未独立执行 sha256sum 或复跑脚本。

## 阻断 PASS 的问题

### 1. submitted event 的 request_id 未与 delivered turn 关联

v4 已从全局 turns 计算 request_id 出现次数，并检查每个 child 恰有一条 delivered turn；也从原始 events 计算 submitted 事件恰好一条。但两条检查目前彼此独立：

- delivered turn 的 request_id 从 `turns_global[].detail.request_id` 读取；
- submitted event 的 request_id 位于 `events_children[].detail.detail.request_id`；
- 当前代码只用 Counter 检查 turn request_id 全局次数为 1，并用事件类型计数检查 submitted 恰好一条；
- 没有断言同一 child 的 submitted event 的嵌套 request_id 与该 child delivered turn 的 request_id 相等，也没有校验 submitted event 的 provider_ref 与该 turn/provider 映射一致。

因此，只要将某 child 的 submitted event request_id 替换为另一个值，而保留 turn 行不变，现有 check() 仍可能返回空问题列表。这样就无法证明数据库 turn 与提交事件属于同一次 provider 请求，也无法闭合 R4 要求的 request_id 唯一映射链。

请在每个 child 的检查中：
- 取该 child 恰好一条 submitted 原始事件；
- 读取其嵌套 `detail.request_id`，要求非空；
- 与唯一 delivered turn 的 `detail.request_id` 做逐值相等比较；
- 同时校验 submitted event 的 provider_ref 与映射 provider_ref 一致；
- 增加“submitted event request_id 错配但 turn 全局计数仍为 1”的负控，必须失败。

### 2. 当前负控覆盖不能替代上述关联检查

9 项负控覆盖 turn 状态、重复全局 request_id、错 defer 类型、窗口顺序、额外 dispatch 和跨窗口时间绑定，但没有覆盖 submitted event 与 delivered turn 的 request_id 错配。该缺口是核心映射关系，不是单纯的测试数量问题。

## 证据与运行边界

- 固定 SHA 的证据 JSON 声称来自生产 Postgres 只读导出；本次只审阅交付的 JSON 原始行，不连接生产数据库，也不独立验证 SQL 导出过程。
- provider 窗口来源引用既有 Rev3 scan/ledger；本轮检查了交付窗口的顺序与时间绑定，但未重新调用 provider API。
- v4 输出文件是交付方运行记录；本次未独立执行 v4 脚本。
- 这份 REVISE 不批准派发第四批剩余六个任务。既有停止状态保持不变；修复 request_id 跨事件关联并在新固定 SHA 复审前，不得将 wave1 的局部证据 PASS 扩展为整批 PASS。

## 最终裁决

Rev6 已关闭 R5 的 turn 状态封闭、原始行复算和 hashcheck 交付问题；但 submitted event 与 delivered turn 之间缺少 request_id 逐值绑定，唯一执行链仍未闭合。故本轮 **REVISE**。
