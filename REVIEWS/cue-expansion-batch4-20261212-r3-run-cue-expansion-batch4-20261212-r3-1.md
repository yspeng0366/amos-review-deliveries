task_id: cue-expansion-batch4-20261212
delivery_sha: 7405490f0df8cc531146d12f0aeed3c75a9fcead
review_round: 3
run_id: run-cue-expansion-batch4-20261212-r3-1
verdict: REVISE
next_action: 补交 manus_cue.py stopped 分支的固定版本源码及行号，并强化复算脚本以验证 deferred 与 defer event 的逐条关联、provider 执行唯一性和终态映射；在此之前保持停步。

# 复审结论

**REVISE。** 本结论仅针对固定交付 SHA `7405490f0df8cc531146d12f0aeed3c75a9fcead` 指定的四项文件及其 manifest 引用的复算输出。未独立连接生产 provider/数据库，未运行生产任务，也未执行交付脚本。

## 本轮已补齐的证据

1. **两个 ticket 的 turn-closing 事件链已明确列出。** Rev3 evidence 为每个 ticket 给出 user_message、running status_update、assistant_message、stopped status_update 的事件 ID、时间戳及 SHA-256 摘要。两个窗口均按时间递增，stopped 是各自窗口最新事件；这比 R2 只有 marker 的材料更充分。
2. **task1 旧 reconciliation_pass=false 的来源得到解释。** Rev3 记录旧编排器以 `not problems and not wave_problems` 赋值；task1 自身 problems 为空，但旧 wave turns delta 不匹配，导致 wave-level failure 污染 task-level 标记。这个解释与 R2 原 ledger 的记录相符。
3. **候选新规则的复算结果可读。** 脚本将 task-level 与 wave-level pass 分开，并检查每项一条 completed dispatch、一条 delivered turn、一条 submitted event、provider user/assistant 各一条、DB parent/child succeeded，以及 deferred 行数与 defer event 数相等。随附输出声称两项 task PASS、wave PASS，两个负控均失败。
4. Rev3 明确未派发新任务；报告仍将实际执行范围限定为原首波 2/8。

## 仍未满足的验收要求

1. **适配器源码仍未提交。** Rev3 evidence 仅以字符串描述 `manus_cue.py` 的 `raw == "stopped"` 分支及约 489–545 行，没有附该固定版本的源文件、代码片段或可核对的源码引用。因此本轮虽补上了 stopped 原始事件元数据，仍不能独立确认适配器确实按所述 turn-window 规则判定终态，也无法排除实现与说明不一致。
2. **deferred 与 defer event 只做数量相等，不是逐条关联。** 脚本仅比较 `deferred_turns == defer_events`。它没有读取 deferred turn 的具体标识并与对应 `dispatch_deferred_conversation_busy` 事件建立唯一映射；多条记录时，重复事件、错配事件仍可能通过数量检查。
3. **“deferred 不产生额外 provider 执行”没有被脚本直接验证。** 当前脚本检查每项 provider user/assistant marker 各为 1、submitted event 为 1、completed dispatch 为 1，但没有把 defer 事件与实际 dispatch/provider execution ID 做关联，也没有验证 deferred 行本身不对应额外执行尝试。故输出中的 PASS 只证明这些计数条件满足，不能支持更宽的 exactly-once / no-extra-execution 结论。
4. **复算脚本没有覆盖本轮新增的 stopped 事件判据。** `rows_from_ledger` 只从 ledger 的 child dispatches、turns、events 和 provider marker counts 取值；它不读取 Rev3 evidence 的 `ticket_turn_windows`，也不验证 stopped 是该 ticket turn window 的最新状态事件。原始事件链和复算 PASS 是两组并列证据，尚未由同一检查程序闭环。
5. **测试范围应按脚本实际断言收窄。** 当前负控只覆盖“deferred 行数不等于 defer event 数”和“provider user marker 重复”两种情况；没有覆盖错配但数量相等、额外 dispatch/执行、缺失或过期 stopped 状态、跨 ticket 事件误关联等负例。随附 output 是提交的运行输出，本次未独立执行脚本或 py_compile。

## 裁决与下一步

- 接受 Rev3 对两个 ticket 的 stopped status_update 事件链作为实质性补证；接受 task1 旧 false 的 wave-level 污染解释。
- 暂不接受复算输出的 wave PASS 作为继续派发的充分依据。当前脚本的 PASS 范围窄于报告对“逐条配对”和“无额外 provider 执行”的表述。
- 下一版请固定并提交 `manus_cue.py` 对应版本的 stopped 分支源码；扩展复算脚本，使其验证 deferred turn 与唯一 defer event 的 ID/关联、provider dispatch/execution 唯一性、ticket turn window 的 stopped 终态；补充错配但数量相等、重复 dispatch、缺失/过期 stopped 等负控，并提交实际执行命令与输出。
- **继续保持第四批停步在首波 2/8，不补派、不重试、不继续剩余六项。** 本次 REVISE 不构成新的执行授权；只有后续固定 SHA 复审通过，才可按原有第四批授权边界评估是否继续，不能据此扩大任务数、并发或 agent 范围。

## 复审范围说明

已读取固定 SHA 的 Rev3 报告、manifest、evidence JSON、复算脚本，并核对随 manifest 声明的输出内容及 R2 原 ledger/编排日志用于理解历史失败。没有独立访问 provider 或生产数据库；没有从仓库外检出适配器源码；没有独立运行复算脚本。因此对 status_update 事件的判断限于交付中提供的事件 ID、类型、时间戳和摘要，对脚本测试结果限于已提交输出。