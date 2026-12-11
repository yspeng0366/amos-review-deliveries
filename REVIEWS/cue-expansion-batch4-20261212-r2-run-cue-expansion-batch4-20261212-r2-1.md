task_id: cue-expansion-batch4-20261212
delivery_sha: 78245e25cb025c26d794f5f8502c3293991d27ed
review_round: 2
run_id: run-cue-expansion-batch4-20261212-r2-1
verdict: REVISE
next_action: 暂停剩余六项；补充每个 ticket 的 turn-closing status_update 原始事件证据、task1 对账计算依据及后续编排器实现/验证，再提交固定 SHA 复审。

# 复审结论

**REVISE。** 本结论仅针对固定交付 SHA `78245e25cb025c26d794f5f8502c3293991d27ed` 的 Rev2 文件及其引用的原始 ledger，不代表独立连接生产环境、重跑任务或重新执行测试。

## 已解决或得到合理解释的部分

1. **Deferred 计数口径在算术上自洽。** Rev2 将 turn 行拆分为 delivered turn 与 deferred bookkeeping row。首波 task1 为 1 delivered + 0 deferred；task2 为 1 delivered + 1 deferred，且各自 deferred 行数与同一 child 的 `dispatch_deferred_conversation_busy` 事件数匹配。波次 turns +3 = delivered +2 + deferred +1。
2. **未见重复 provider 消息的现有证据。** Ledger 记录两个 ticket 各全分页 14 页、674 个唯一事件，每 ticket 各一条 user_message 与 assistant_message；各自一条 completed dispatch、一条 submitted 事件及一条 delivered turn。现有材料支持 deferred 没有表现为第二次 provider 消息，但不足以替代下面要求的关单状态证据。
3. **task1 的 false/empty 解释具有合理性，但尚未被独立证实。** 若 orchestrator 确实以“任务级问题为空且波次级问题为空”计算任务的 reconciliation_pass，那么波次级 turns delta 错误会连带把 task1 标为 false，即使 task1 自身 problems 为空。Rev2 对此给出解释，但没有附实际代码位置或计算过程的可复核证据。
4. Rev2 明确没有重写原 ledger、没有派发新任务，并保留首波 2/8、剩余 6 项未派发的事实。Manifest/hashcheck 所列三项文件均显示 OK。

## 仍需修正的阻断项

1. **Provider stopped 的解释仍缺关键原始证据。** Rev2 声称适配器 `manus_cue.py` 只有在存在 turn-closing `status_update` 事件时，才把 `stopped` 视为成功完成；但本批 mapping 仅列出每 ticket 的 user/assistant marker、DB parent/child succeeded 和 `adapter_succeeded`。它没有给出对应的 `status_update` 事件 ID、类型、时间、内容摘要或其与 ticket/turn 的关联。单有 assistant_message、数据库结果和 adapter_succeeded，不能证明其所声明的必要 status_update 条件已满足。
2. **共享会话 task.detail 的 stopped 语义尚未被本批证据闭环。** 两个 ticket 查询到同一 provider_ref，task.detail 都是 `stopped`。Rev2 以“共享会话 turn 关闭后空闲”解释，并引用第三批同样出现 stopped；但历史批次的一致现象不是该状态语义的直接证明。应提供本批原始 status_update 事件及适配器判定路径，说明共享会话状态如何映射到各 ticket 的执行终态。
3. **task1 的 reconciliation_pass 仍保留 false，解释没有转化为可验证的复算。** Mapping 如实记录 false/empty，并说明它是 wave-level 问题污染；但没有给出 orchestrator 对该字段赋值的源码行、对应 wave problems 的输入值及可复现计算结果。Rev2 声称后续波次将把 task-level 与 wave-level pass 分开记录，却没有提交该实现或测试证据。
4. **修订判据尚未通过实际编排器验证。** Mapping 的 `wave1_check` 是一组声明为 true 的结果，未提供执行该检查的脚本/命令、输出或独立可复算的逐项输入。当前能确认的是首波原始计数符合新定义的算术关系，不能据此认定运行时 reconciliation 已采用新定义，也不能证明下一波会按新定义安全停步。

## 裁决与下一步

- 接受“turn 行 = delivered + deferred bookkeeping rows”作为待验证的候选对账定义；要求每条 deferred 与同一 child 的 defer 事件一对一关联，且不增加 submitted、completed dispatch 或 provider 执行。
- 暂不接受本轮将首波整体改判为 reconciliation PASS；也不接受据此继续第四批剩余三波六项。
- 下一版请补充：每个 ticket 对应的 turn-closing `status_update` 原始事件证据及关联关系；`manus_cue.py` 的 stopped 判定代码/源码行；task1 reconciliation_pass 计算路径与 wave-level 输入；修订后对账逻辑的可复算脚本或测试输出。
- 在上述证据复审通过前，保持批次停步，不补派、不重试、不继续剩余六项。本次 REVISE 不授予并发提升、后续新批次或其他 agent 接入权限。

## 复审范围说明

本次读取固定 SHA 的 Rev2 报告、manifest、mapping、原始 ledger，并核对其 manifest 对应的 hashcheck 记录。未独立读取运行环境中的适配器源码、未访问生产数据库/provider、未重跑任务或测试；因此不会把 Rev2 的文字解释表述为已独立验证的实现事实。