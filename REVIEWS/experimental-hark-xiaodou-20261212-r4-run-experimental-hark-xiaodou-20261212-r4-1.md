task_id: experimental-hark-xiaodou-20261212
delivery_sha: a9d69c75f4df2847f416545dff11f63c6e4f8202
review_round: 4
run_id: run-experimental-hark-xiaodou-20261212-r4-1
verdict: REVISE
next_action: 将 marker 路径纳入统一身份与终态校验，补充冲突身份/非终态 marker 负控，并证明测试实际覆盖交付快照后重新提交复审。

# Rev4 review

## 结论

**REVISE。** 本次仅审查固定交付 SHA `a9d69c75f4df2847f416545dff11f63c6e4f8202` 中列出的六个文件。Rev3 提出的三个问题在普通非 marker 回复路径上有实质修复，但 marker 分支绕过了新加入的身份一致性校验，并且不要求 provider 进入终态即可返回 succeeded。这两点直接违反快照文件头部声明的成功判据（terminal provider state + attributable assistant reply），应阻止通过。

## 已确认修复

1. **普通回复逐消息归因**：非 marker 路径逐条筛选 assistant message；带冲突 provider_ref/task_id 的消息被排除，返回值来自最后一条被选中的归因消息，而不是无条件取最后一条 assistant 回复。新增 `test_mixed_messages_result_bound_to_attributed` 覆盖“匹配消息在前、他人消息在后”。
2. **重复 provider_ref**：提交时发现重复 ref 后以 `outcome_unknown/provider_ref_conflict` fail-closed；poll/evaluate 均要求本地 ledger 恰好一条匹配记录。新增重复 ref 负控。
3. **非 marker 身份冲突**：body 层已提供的 provider_ref/task_id 必须逐字段匹配本地记录；message 层带有任一冲突身份的消息会被排除。新增 body task_id 冲突负控。
4. **边界披露**：交付仍标记为 PARTIAL/offline，明确未登录、未真实请求、未接生产；account_label 只是标签 pin，ledger 为进程内存，锁为单进程锁，未将这些限制包装成生产能力。

## 阻断问题

### P1 — marker 成功分支绕过身份冲突校验

在 `_evaluate()` 中，`if marker:` 分支先于后续的 body 身份校验。只要响应的 assistant messages 中出现精确 marker，就直接返回 `succeeded`；即使同一 body 同时携带与本地记录不符的 `provider_ref` 或 `task_id`，也不会返回 `identity_conflict`。因此 Rev4 所称“body/message 已提供的身份字段必须全部一致”并未覆盖所有成功路径。

建议将身份校验提到 marker/non-marker 分支之前，并对 marker 消息自身的身份字段执行同样的冲突拒绝规则；任何已提供且冲突的身份字段都不得因 marker 命中而豁免。补充负控：精确 marker + 错误 body.provider_ref、精确 marker + 错误 body.task_id，以及精确 marker + message 身份冲突，均必须返回 unknown。

### P1 — marker 命中不要求 provider 终态

同一 marker 分支在 `body.get("state")` 尚非 `completed/stopped/done` 时，也会因 assistant message 精确匹配而直接返回 `succeeded`。这与文件头部“succeeded requires a terminal provider state plus an assistant reply attributable to this submission”矛盾，也可能把仍在运行的响应提前结算为完成。

建议 marker 成功条件同时要求终态与精确 marker；非终态即使 marker 已出现，也只能保持 running（或按明确状态策略返回 unknown），不能 succeeded。补充 running/缺失 state + 精确 marker 的负控。

### P2 — 测试记录与交付快照之间缺少直接可复现的绑定

交付的 `evidence/test_experimental_unofficial_snapshot.py` 导入的是 `app.adapters.experimental_unofficial`，而不是 `evidence/experimental_unofficial_snapshot.py`。测试记录显示运行工作树中的 `tests/test_experimental_unofficial.py` 与 `tests/test_adapters.py`，没有证明这些测试实际执行了本次提交的 snapshot 文件。请提供可复现的快照对照/导入方式，或在交付测试中直接加载并测试该快照；否则 27 passed 只能视为工作树测试记录，不能直接等同于已提交快照的测试结果。

## 证据与范围

- 文档记录 Python 3.12.3 / pytest 9.2.0，27 tests passed；这是交付内的测试记录，本次未独立重跑。
- manifest 列出报告、snapshot、测试文件和测试记录四项；hashcheck 文件对这四项均记为 OK。本次未独立重算 SHA256。
- 当前交付只支持离线代码/证据审查结论；未进行真实登录、provider 请求、协调器接线或生产验证。Rev4 的 dispatch-gate 标记不构成本次审查对真实派发或生产启用的批准。

修复上述 P1 项并补齐快照测试绑定后，再提交下一轮固定 SHA 复审。
