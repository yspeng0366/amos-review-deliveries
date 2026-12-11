task_id: cue-expansion-batch4-20261212
delivery_sha: b03b694e2268867201ab6e5da5123a954156fcda
review_round: 13
run_id: run-cue-expansion-batch4-20261212-r13-1
verdict: REVISE
next_action: 修复恢复账本完整性校验与 SQL 参数化，补齐负向对账测试及可复核 gate 执行证据后重新送审。

# Rev13 复审

## 结论

**REVISE；task3–task8 派发继续 STOP。** 本次只审查固定交付提交 `b03b694e2268867201ab6e5da5123a954156fcda` 中列出的计划、manifest、gate 证据、orchestrator/helper 快照、resume 测试和 hashcheck。没有执行 VPS/SSH、provider API、备份/恢复或任务派发；也没有独立运行离线测试或重新计算 SHA-256。

Rev13 相比 Rev12 已修正部分关键问题：
- 对合法连续账本，`run_waves(len(done)+2)` 的偏移计算正确：已完成 task3–4 时从 task5–6 继续，已完成 task3–6 时从 task7–8 继续。
- 已有 stop、部分/未对账任务、六项全部完成等状态会拒绝继续；恢复要求存在 backup。
- provider_scan 在第 40 页仍有 next_cursor 时抛错，并检查事件 ID 去重。
- ledger 与 confirmation 的授权时间已统一为 02:44 CST。

但以下问题仍阻止 PASS。

## 阻断项

### 1. Resume guard 没有验证账本身份、任务索引和 ticket 映射，仍可能错误续派

orchestrator 的恢复逻辑只计算：
- `done = [t for t in prior.tasks if t.reconciliation_pass]`
- `len(done) % WAVE == 0`
- `len(prior.tasks) == len(done)`
- 存在 `prior.backup`

它没有验证 prior ledger 的 batch 标识、任务 index 是否严格为连续前缀 `[3,4]` 或 `[3,4,5,6]`、每个 index 对应的固定 ticket、wave 编号/波次记录与 tasks 是否一致，也没有验证最后一个已完成 wave 的 `wave_pass`、`baseline_after` 和 `credits_after` 等恢复锚点结构。

因此，一个结构上可解析、数量恰好为 2 或 4、每项都标记 reconciliation_pass=true、但 index/ticket 或 wave 元数据错位的旧账本，会通过当前守卫；程序随后按 done 数量从 task5 或 task7 继续，不能证明这些工单此前确实未派发。数量校验不等于身份/顺序校验，不能作为防重派边界。

修复要求：对账本 schema、batch/task identity、连续 index 前缀、固定 ticket 映射、wave/task 一一对应、wave_pass、基线与额度锚点做严格校验；任一字段缺失、矛盾、未知版本或不完整，一律 fail-closed，不得回退到 fresh baseline/backup 路径。补充乱序 index、重复 index、错误 ticket、错 batch、wave 缺失/不匹配、wave_pass=false、锚点缺失等负向测试。

### 2. VPS helper 将 provider 派生的 request_id 插入 SQL 字符串，存在 SQL 注入面

`task_detail()` 中先从 adapter_turns 读取 request_id，再执行：

`SELECT count(*) FROM adapter_turns WHERE detail->>'request_id'='{rid}'`

这里的 `rid` 来自 provider/数据库记录，却直接插入传给 `psql -c` 的 SQL 文本，没有参数化或可靠转义。若 request_id 含单引号及 SQL 语法，可能改变 SQL 语义；这不是纯粹的对账误差，而是把外部数据带入具有数据库访问权限的命令执行路径。

修复要求：使用真正的参数化数据库接口/绑定参数；若当前 psql 调用方式无法绑定参数，应改用安全的输入协议或严格拒绝不符合 request_id 格式的值，并确保值不再进入 SQL 语法。对特殊字符、引号、空值及恶意构造值添加测试。不要仅靠字符串替换或简单 quote 处理。

### 3. request_id 对账仍缺少 R7 v5 负向控制与独立测试证明

Rev13 helper 导出 delivered turn 的 request_id、submitted 事件嵌套 request_id/provider_ref 和全局计数；orchestrator 对单个任务逐值比较 delivered/submitted request_id、submitted provider_ref，并要求全局计数为 1。这是正确方向。

但交付中的 resume 测试记录只列出四个恢复场景及偏移说明，没有提供 request_id 对账的负向控制执行结果。特别是尚未看到对以下情况逐一验证拒绝：
- submitted request_id 与 delivered request_id 不同；
- submitted provider_ref 与该任务 provider_ref 不同；
- request_id 在全局重复；
- request_id 缺失、空值或多条；
- provider 扫描不完整或事件 ID 重复。

此外，helper 通过 `detail->'detail'->>'request_id'` 读取 submitted 事件、通过 `detail->>'request_id'` 读取 adapter_turns；交付未提供实际 schema/fixture 证明这两个字段路径与生产数据结构一致。请补齐字段路径依据和可运行的正反例测试，证明每种失配均会使该任务/整波停止，而非仅凭静态代码推断。

### 4. Gate 执行证据仍不可独立复核

`cue_batch4_dispatch_gate_evidence_rev13.txt` 提供了 gate 草稿摘要、声称的 `/tmp/gate-plan13.md` SHA-256 和 PASS 文本，但没有实际 gate 输入文件内容、执行命令、runner/脚本版本、执行环境标识、完整 stdout/stderr 或可复核的输出文件。当前证据只能证明交付者记录了一个 PASS 声明，不能独立确认该 gate 确实针对 Rev13 完整计划运行。

修复要求：入仓实际 gate 输入文件或其完整可复核副本、准确命令与 runner 版本、完整执行输出/退出码，并将其哈希纳入 manifest。确保 gate 输入确实覆盖本轮完整计划及七项交付要求，而不是只覆盖摘要。

## 已改善但仍需维持的检查

- **恢复偏移：** 对合法连续账本，`done+2` 的计算与 TASKS 的零基偏移一致；问题在于前置账本身份/连续性验证不足。
- **分页 fail-closed：** 第 40 页仍有 next_cursor 会抛错；重复事件 ID 会抛错；调用方也检查 `last_has_more`。这一修正方向可接受。
- **授权元数据：** ledger 和 confirmation 已改为 02:44 CST 的剩余六项、总硬顶八项、PASS 后派发口径，与本轮有效授权一致。
- **manifest/hashcheck：** manifest 覆盖计划、gate、orchestrator、helper 和 resume 测试；hashcheck 文件记录五项 OK。但本次没有独立重算哈希，不能将该记录表述为独立校验结果。

## 复审边界与下一步

在上述阻断项修复并重新送审前，task3–task8 不得派发。既有授权仍是有条件授权：只有计划复审 PASS 后才激活；本次 REVISE 不满足该条件。不得将本次复审解释为批准任何任务执行、备份、恢复或生产操作。

本轮 verdict：**REVISE**。
