task_id: cue-expansion-batch4-20261212
delivery_sha: 6f16e7c5c1a1e02f36898b7aeda21380f2c0c61b
review_round: 11
run_id: run-cue-expansion-batch4-20261212-r11-1
verdict: REVISE
next_action: 将 dispatch-gate 重新绑定 Rev11 并补齐编排器索引/派发调用上下文及可核验源文件后重新送审。

# Review — Cue Expansion Batch4 Remaining-6 Plan Rev11

## 结论

**REVISE。** 本轮授权条件已满足：用户在本复审对话明确授权剩余 task3–task8，范围为 Cue 单账号、3 波×并发 2、零人工收口、整批硬顶 8、计划 PASS 后才派发、异常停批，其他 agent 不在授权内。因此不再把“授权未核验”列为阻塞。

但两项技术阻塞没有真正闭合：dispatch-gate 的 PASS 证据指向 Rev9，而不是 Rev11；编排器摘录虽列出六张固定工单及映射使用语句，却没有提供足够上下文证明实际索引和派发循环锁定 task3–task8。

## 核对范围与证据

本次仅按固定交付 SHA `6f16e7c5c1a1e02f36898b7aeda21380f2c0c61b` 读取以下五个文件：
- `parallel/CUE_EXPANSION_BATCH4_REMAINING6_PLAN_REV11.md`
- `evidence/MANIFEST_CUE_EXPANSION_BATCH4_PLAN_REV11.sha256`
- `evidence/cue_batch4_dispatch_gate_evidence.txt`
- `evidence/cue_batch4_orchestrator_fixed_list_excerpt.txt`
- `evidence/cue_expansion_batch4_plan_rev11_hashcheck.txt`

并读取 Rev10（固定 SHA `e05447bc1d727cc86df1ee849613de8b1017de5e`）及 Rev9（固定 SHA `9d92cd3b163789448a23b96fa2b04c850c85be32`）用于核对 Rev11 明示沿用的计划约束。未执行生产操作、备份/恢复、监控或任务派发；未独立运行 gate 或重新计算文件哈希。

## 已满足项

1. **授权范围**：当前对话中的用户直接授权已明确覆盖 task3–task8、3 波×并发 2、Cue 单账号、零人工、整批硬顶 8、PASS 后派发、异常停批及排除其他 agent。Rev11 对此范围的转述与当前授权一致。
2. **目标与工单内容**：编排器摘录列出了八项 TASKS；其中 task3–task8 的六个目标文本与 Rev10 所列六项 objective 一致。固定工单值也与 Rev10 映射一致：
   - task3 → `AMOS-OPS-20261212-4db0544d`
   - task4 → `AMOS-OPS-20261212-cd746276`
   - task5 → `AMOS-OPS-20261212-803110ee`
   - task6 → `AMOS-OPS-20261212-6b9752e9`
   - task7 → `AMOS-OPS-20261212-665df2bf`
   - task8 → `AMOS-OPS-20261212-3f1019e4`
3. **继承的计划控制**：Rev10/Rev9 载明低水位 <1000 credits、每波扣费上限 200、整批累计上限 600；派发前冻结 pg_dump 并用 `pg_restore --list` 校验；每 10 秒轮询且监控读取失败即 fail-closed；单任务终局 600s、unknown 240s、parent 合成 300s 超时停批；波间门及三路逐项对账。Rev11 声明沿用这些控制，但本轮没有重新展开其正文。

## 阻塞项

### 1. dispatch-gate PASS 不适用于 Rev11

`cue_batch4_dispatch_gate_evidence.txt` 中的 gate 草稿明确写的是“读 r8 REVISE”并“写 Rev9 计划清单”，运行结果也指向 `/tmp/gate-plan9.md`。其 PASS 和完整 SHA-256（`2cf40f739b603198f7f5ae9d529a42cf2fa0ebc403a73990db7ec47f431e395d`）因此只能证明交付中记录了一个针对旧 Rev9 流程的 PASS 声明，不能证明 Rev11 已通过门禁。被哈希的临时文件正文没有随证据提供，无法核对其实际输入、五段内容与执行输出是否对应。

此外，gate 草稿写“Cue 单账号硬顶 6”，而当前用户授权明确为剩余六项任务、整批硬顶 8。该“6”若指本次剩余派发数量，应明确写成“本次最多 6 项；整批累计硬顶 8”，避免把本次批量与整批总上限混为一谈。gate 草稿还沿用 02:39 授权叙述，未反映本复审对话已直接确认的 02:44 授权口径。

### 2. 编排器摘录不足以证明索引与派发锁定

`cue_batch4_orchestrator_fixed_list_excerpt.txt` 提供了 TASKS、`WAVE = 2`、`FIXED_TICKETS`（键 3–8）以及 `ticket = FIXED_TICKETS[idx]` 使用点，但没有提供该语句所在循环、`idx` 的来源/起始值、TASKS 的切片或过滤逻辑、构造请求的调用点及实际派发前校验。

这留下了实质性歧义：若 `idx` 是 Python 列表零基索引，TASKS 中 task3 对应索引 2，而 FIXED_TICKETS 的键从 3 开始，映射会错位甚至 KeyError；若 `idx` 是一基任务编号，则需要循环上下文证明。摘录没有消除此歧义，也没有证明执行路径只选择 TASKS 中的 task3–task8，而不会触及前两项或其他目标。`WAVE = 2` 也未展示它具体控制并发数还是波次选择。

摘录声称 orchestrator.py 的 SHA-256 为 `a0d787fd4675316c1619cbc3ce0989415121feb3e50a0f5c04841f23a5b7cdb6`，但交付物不是该源文件，也没有连续的源代码上下文可供核对该哈希及行号；因此目前只能确认“摘录中写有该哈希”，不能确认摘录来自该哈希对应的实际执行版本。

### 3. Manifest/hashcheck 的证明边界

Rev11 manifest 列出计划文件、dispatch-gate evidence、orchestrator excerpt 三个文件的哈希；hashcheck 文件报告这三项均为 OK。这是交付内的 hashcheck 结果记录。本次未独立重算哈希，也未取得 orchestrator.py 源文件，因此不把它提升为对源代码版本或 gate 有效性的独立验证。即使三项文件哈希均正确，也不能弥补上述 gate 目标版本错误及编排器上下文缺失。

## 重新送审所需最小修订

1. 重新运行并提交针对 **Rev11 固定计划 SHA** 的 dispatch-gate：附完整 gate 输入正文、实际执行命令/版本、完整输出及其 SHA-256；PASS 必须明确绑定 Rev11，而不是 Rev9 的 `gate-plan9.md`。
2. 对齐额度边界措辞：本次剩余最多 6 项，整批累计最多 8 项；保留每波 2 项、共 3 波的限制。
3. 提交与所声明 SHA 对应的 orchestrator.py 源文件，或至少提供可验证的连续代码上下文，覆盖 TASKS 选择、索引生成、FIXED_TICKETS 查表、objective/ticket 绑定、派发调用及派发前拒绝非 task3–task8 的保护；明确索引基准，并证明映射逐项正确。
4. 更新 manifest/hashcheck，覆盖新增的 gate 与编排器源证据；重新送交固定 SHA 复审。

## 执行边界

**本轮不批准派发。** 现有用户授权是“计划复审 PASS 后执行”的条件授权，不会因授权本身或 Rev11 中自述 gate PASS 而自动生效。当前两项技术阻塞关闭并经复审 PASS 前，不得派发 task3–task8；也不应以人工 coordinator/run、补位或重试绕过既定零人工与异常停批条件。
