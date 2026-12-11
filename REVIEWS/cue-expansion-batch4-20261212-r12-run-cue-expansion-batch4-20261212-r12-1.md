task_id: cue-expansion-batch4-20261212
delivery_sha: 729508037e4ad88f7e970b703717592454dfd3da
review_round: 12
run_id: run-cue-expansion-batch4-20261212-r12-1
verdict: REVISE
next_action: 修复恢复偏移、补齐逐值 request_id/全局唯一对账与完整分页 fail-closed，并补足 gate 执行溯源后重新送审。

# Review — Cue Expansion Batch4 Remaining-6 Plan Rev12

## 结论

**REVISE，不批准派发。** Rev12 对 R11 的两项证据缺口做了实质补充：gate 草稿现在明确指向 Rev12，且限定本次最多 6 项、整批累计硬顶 8；编排器快照展示了 TASKS、FIXED_TICKETS、索引计算及 plan 调用。初始执行路径的索引映射正确：`run_waves(2)` 从一基 task3 开始，`TASKS[idx-1]` 与 `FIXED_TICKETS[idx]` 对应 task3–task8。

但完整源码揭示至少三项执行/对账阻塞，另有 gate 溯源与分页完整性问题。尤其断点恢复路径存在确定的 off-by-two，会在已完成一波后从 task3 或 task5 再次派发，违反不重派发约束。

## 固定 SHA 与文件范围

按固定交付 SHA `729508037e4ad88f7e970b703717592454dfd3da` 读取并审查：
- `parallel/CUE_EXPANSION_BATCH4_REMAINING6_PLAN_REV12.md`
- `evidence/MANIFEST_CUE_EXPANSION_BATCH4_PLAN_REV12.sha256`
- `evidence/cue_batch4_dispatch_gate_evidence_rev12.txt`
- `evidence/cue_batch4_orchestrator_snapshot.py`
- `evidence/cue_expansion_batch4_plan_rev12_hashcheck.txt`

另逐段读取编排器快照 1–351 行。未执行该脚本、SSH、Manus API、生产备份/恢复、任务派发或 provider 查询；未独立重跑 gate，也未独立重算 manifest 哈希。

## 已改善项

1. **授权边界**：当前对话中的用户直接授权有效，限 task3–task8、3 波×并发 2、Cue 单账号、零人工、整批硬顶 8、计划 PASS 后派发、异常停批，其他 agent 不在授权内。Rev12 gate 文字已写明本次最多 6 项、整批累计硬顶 8。
2. **初始索引映射**：源码第 131 行定义 `WAVE=2`，第 132 行固定 task3–task8 工单；第 177–181 行从 `run_waves(2)` 开始，循环产生 idx=3、4；第 182 行使用 `TASKS[idx-1]`，第 183 行使用 `FIXED_TICKETS[idx]`。后续波次正常递增到 task5–6、task7–8。就首次运行路径而言，映射无 R11 所担忧的零基/一基错位。
3. **Gate 绑定**：Rev12 gate 草稿明确写明 Rev12、本次最多 6 项、整批硬顶 8 和 02:44 授权口径，并记录 PASS 与完整 draft SHA-256。较 R11 的 Rev9 gate 引用已有改进。
4. **预算/回滚控制沿用**：计划声明沿用 Rev9/Rev10 的 credits 低水位 <1000、每波上限 200、整批累计上限 600、派发前 pg_dump 与 `pg_restore --list` 校验、10 秒 fail-closed 轮询及波间门。源码第 197–218 行也包含基线、额度和备份检查；但本轮未执行这些步骤。

## 阻塞项

### 1. 断点恢复存在确定的重复派发偏移（严重）

源码第 143–150 行：
- `done` 统计已有 `reconciliation_pass` 的任务数；
- 当已有 2 个任务完成时，恢复分支调用 `run_waves(len(done), ...)`，即 `run_waves(2, ...)`；
- 但 `run_waves` 的参数是 TASKS 的零基偏移，初始全新运行也使用偏移 2 来对应一基 task3；
- 因而恢复时 done=2 会再次从 w0=2 开始，循环第 180–183 行再次生成 idx=3、4；done=4 时同理会再次生成 task5、6。

这不是理论边界：在第一波 task3/4 reconciliation PASS 后若进程中断，恢复会重派 task3/4。修正至少应将恢复起点换算为 TASKS 偏移（例如 `len(done)+2`），并增加 ledger 中既有 task/ticket/child/parent 的幂等检查；仅调整偏移仍不足以处理部分完成、存在 stop 或不完整 ledger 的情形。

另一个相关风险：若存在 prior ledger，但 done 不满足恢复分支条件（例如只完成 1 项、已有 stop、或完成数已达 6），代码会落入全新 baseline/backup 路径，而不是拒绝或安全恢复；缺少对已有 ledger 的统一防重派发保护。当前计划明确禁止重派发，源码却没有可靠落实该约束。

### 2. 三路对账缺少 request_id 逐值关联和全局唯一性

源码第 272–300 行的每任务检查仅验证：
- dispatch 数量为 1 且状态字符串以 completed 结尾；
- delivered turn 数量为 1；
- deferred turn 与 defer event 数量相等；
- submitted event 数量为 1；
- dispatch、turn、provider_ref 的 provider 标识一致；
- parent/child succeeded、ticket 出现在 result_text；
- provider_scan 中 ticket 标记的 user/assistant 消息各 1 条。

代码没有提取 submitted 事件内嵌 request_id，也没有把它与 delivered turn 的 request_id 逐值比较；没有检查 request_id 全局唯一性；也没有执行 R7 v5 曾要求的负向控制来证明错误关联会被拒绝。wave 层第 282–287 行的 global_delta 只比较计数，不会补足这些逐值关联。

因此，即使每项计数均相等，错误 request_id 或跨任务复用 request_id 仍可能通过当前检查。必须将 R7 v5 的 request_id 逐值相等、全局唯一及必要的负向控制判据实装到此执行路径，并让失败时 fail-closed 停批。

### 3. Provider 分页到上限后未 fail-closed

源码第 59–81 行的 `provider_scan` 最多读取 40 页；若第 40 页仍有 `next_cursor`，循环自然结束，但函数仍继续返回结果。虽然结果中保留 `last_has_more`，第 295–300 行的调用方并未检查它。

这意味着分页未读完时仍可能仅凭已读取页面中各一条 marker message 判定通过。应在页数上限仍有 cursor 时明确报错并停批，且对事件 ID 重复、分页连续性和 marker 关联执行完整性检查。

### 4. 授权审计元数据与当前有效授权不一致

源码第 134 行 ledger 的 authorization、以及第 187 行每项 confirmation 的 confirmed_by，仍写成“user 02:39 CST explicit authorization”。本轮有效依据是当前对话中用户于 02:44 CST 明确授权的代发授权句，Rev12 计划/gate 也引用 02:44。该脚本运行后会在 ledger 中落下过时的授权来源，造成审计记录与真实授权凭据不一致。应更新为准确的授权时间、来源及限定范围；不能用旧的 02:39 字符串覆盖当前授权依据。

### 5. Gate 执行溯源仍不完整

Rev12 提供了 gate 输入草稿全文和其 SHA-256，并记录 `/tmp/gate-plan12.md` 的 PASS，但未随交付提供该临时文件本体或可复核的 gate 命令、执行器/版本、完整标准输出/错误输出及输入文件绑定记录。manifest/hashcheck 只报告三个文件 OK；它们本身不能证明 gate runner 实际读取的内容就是 Rev12 固定计划及本轮草稿。此项较 R11 有进展，但仍不足以独立复核 PASS 的执行上下文。请补齐 gate 运行记录，或将 gate 输入文件本体及可验证执行记录一并入仓。

## 重新送审的最小要求

1. 修复恢复偏移，并对任何已有 ledger 状态执行防重派发/幂等拒绝；覆盖 done=0、1、2、4、6 及 stop/部分 ledger 情况的离线测试，证明不会重复生成 task3–task8。
2. 在实际执行路径实现 submitted request_id 与 delivered turn request_id 逐值相等、全局唯一性，以及 R7 v5 的负向控制；不能仅依赖汇总计数。
3. provider_scan 在分页上限仍有 next_cursor 时 fail-closed，并验证事件 ID/分页完整性。
4. 将 ledger/confirmation 中授权元数据更新为当前对话 02:44 的准确来源与范围。
5. 补齐 gate 输入文件及可复核的执行命令、版本和完整输出，绑定 Rev12 固定 SHA；更新 manifest/hashcheck。

## 执行决定

**不批准派发 task3–task8，维持 STOP。** 当前用户授权是计划复审 PASS 后执行的条件授权；Rev12 的 gate PASS 记录不覆盖上述源码缺陷。不得通过人工 coordinator/run、补位或重试绕过零人工与不重派发约束。所有结论仅针对本次固定 SHA 的计划和证据审查，不代表生产运行或实际派发已发生。
