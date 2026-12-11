task_id: cue-expansion-batch4-20261212
delivery_sha: e05447bc1d727cc86df1ee849613de8b1017de5e
review_round: 10
run_id: run-cue-expansion-batch4-20261212-r10-1
verdict: REVISE
next_action: 补齐可核验的用户授权与 dispatch-gate 证据后重新送审；在此之前保持剩余六项停止派发。

# 复审结论

**REVISE。** 本次仅审查固定提交 `e05447bc1d727cc86df1ee849613de8b1017de5e` 中列出的 Rev10 计划、manifest 与 hashcheck。Rev10 对 r9 的任务清单缺失问题有实质改善，但仍不足以解除剩余六项的停止状态。

## 已满足 / 改善项

1. **六项任务目标已逐项展开。** Rev10 列出 task3–task8 的完整只读文本目标、波次（2/3/4）、六个固定 ticket、requester=`cue-expansion-batch4`、`required_agents=[cue]`，并规定 ticket 追加到 objective 末行。相较 r9 仅给任务标题和范围，这使待派发内容更可审查。
2. **波次和停止规则有明确引用。** Rev10 保留两任务一波、并发上限 2；600s 终局、240s unknown、300s parent 合成超时停批；禁止 coordinator/run、补位和重试。其预算、备份、监控、波间门及三路逐项对账明确沿用 Rev9。已读取 Rev9 固定交付 `9d92cd3b163789448a23b96fa2b04c850c85be32`：包括 credits 低水位 <1000、每波上限 200、整批上限 600、10 秒轮询且读取失败 fail-closed、备份 TOC 检查，以及 ticket→parent/child→dispatch→delivered turn→request_id→provider ticket 的逐项闭合要求。
3. **提交内证据文件一致。** manifest 只列 Rev10 计划文件，hashcheck 记录该文件 `OK`。本复审确认三份文件均存在于指定 SHA；未独立重算 SHA-256，故只将 hashcheck 视为提交所附验证记录，不声称独立校验通过。

## 阻塞项

1. **用户授权仍未得到本次可核验的直接确认。** Rev10 仍声称 2026-12-12 02:39 CST 已在“主聊”授权，并由主代理转达；但授权原文不在本次复审对话或可核验的本次交付证据中。计划本身也承认：若复审要求用户本人在本对话确认，执行段将停步。交付文件中的授权陈述、代理转述或其自身的审查请求不能替代用户直接授权。此前停止状态因此继续有效。
2. **dispatch-gate 证据未随本次交付提供。** Rev10 仅写 `dispatch-gate PASS sha256:2cf40f739b60`，没有给出完整摘要、对应文件/对象、生成记录或可复核的 gate 输出；本次 manifest 也只覆盖计划文件。故无法验证该 gate 标记指向什么内容、是否对应本版本计划、以及 PASS 判据是否实际满足。
3. **编排器锁定声明仍未被独立佐证。** 六个 ticket 和 objective 已在计划中展开，但“编排器 FIXED_TICKETS 锁定”以及目标与 `TASKS[2:8]` 同源仍是计划中的声明；本次三份交付物未包含编排器固定清单或其哈希，无法核验执行端实际将逐字使用这些目标和 ticket。child/parent task_id 与 dispatch 的逐项绑定拟在派发时生成、事后送审，这可作为派发后审计安排，但不能替代派发前对固定任务输入和 gate 的可验证性。

## 处置边界

- **剩余六项继续保持 STOP；本次 REVISE 不构成派发批准。**
- 不执行备份、恢复、监控配置、派发、重试或 provider 操作；本次只是固定 SHA 的文档审查。
- 重新送审前，需由用户在对话中直接确认剩余六项授权，并提交可验证的 dispatch-gate 完整证据及编排器固定任务/ticket 对照证据。
- 即使后续计划审查通过，也只表示该计划及其证据达到审查要求；实际派发仍须按既定波次门、额度限制、fail-closed 和逐项对账条件执行，不能把计划 PASS 表述为已完成执行。

