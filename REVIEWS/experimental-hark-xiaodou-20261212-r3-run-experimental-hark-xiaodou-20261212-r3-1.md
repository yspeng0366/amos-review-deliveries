task_id: experimental-hark-xiaodou-20261212
delivery_sha: 462c3382b2e201b26f09d75855fd73e970764c94
review_round: 3
run_id: run-experimental-hark-xiaodou-20261212-r3-1
verdict: REVISE
next_action: 修复成功回复的逐消息归因与 provider_ref 唯一性，补充冲突/重复 ref 负控后重新提交复审。

# Rev3 review

## 结论

**REVISE。** Rev2 指出的 poll 请求未携带 provider_ref、未知 provider_ref 可被误判，以及非 marker 回复缺少任务归因等问题已得到部分实质修复；但当前归因仍可能把未归因消息作为成功结果，且本地 ledger 未保证 provider_ref 唯一，因此不能接受 succeeded 结果的隔离性。

本结论仅针对固定交付 SHA `462c3382b2e201b26f09d75855fd73e970764c94` 中列出的六项文件。未登录 disposable account、未发真实请求、未接入 coordinator/registry/production；不构成真实平台能力或生产就绪验收。

## 已修复并确认的 R2 问题

1. `_poll(provider_ref)` 先在本地 ledger 查找记录；未知 ref 返回 `unknown_provider_ref`，不会发起 poll 请求。
2. poll URL 已携带 URL-encoded `provider_ref` 和对应 `task_id`。
3. `_evaluate` 对未知 ref fail-closed；非 marker 任务要求 terminal 状态和归因证据，不再仅凭任意 assistant 消息成功。
4. 新增跨任务交错测试：A 的回复出现在 B 的 poll body 且无 B 归因时，B 返回 unknown。
5. session_file 权限检查改为精确 `0600`；报告也明确披露 account_label 只是标签、ledger 仅进程内存、锁仅覆盖单进程，未宣称跨进程/重启 exactly-once。

## 阻断项

### 1. 成功结果没有绑定到实际返回的那条 assistant 消息

`_evaluate` 当前以 `any(...)` 检查 messages 中是否存在一条带当前 `provider_ref` 或 `task_id` 的 assistant message；条件成立后却返回 `replies[-1]`。因此只要列表中较早的一条消息归因于当前任务，末尾另一条未归因（甚至属于其他任务）的 assistant 消息就会作为 succeeded 的 result 返回。

需要将“归因”绑定到被选中的具体回复：仅从明确匹配当前任务/ref 的 assistant message 中选取结果；若采用 body-level attribution，也应明确响应体整体归属的语义并拒绝相互矛盾的身份字段。补负控：先放一条匹配当前任务的 assistant message，再放一条无归因或归因到其他任务的 assistant message，验证后者不会成为 succeeded result。

### 2. provider_ref 不保证唯一

`_submit_locked` 对 provider 返回的 ref 直接构造 `provider:ref` 并写入以 task_id 为键的 ledger，没有检查该 provider_ref 是否已被另一 task_id 占用。`_poll` 与 `_evaluate` 都使用 `next(...)` 找第一条匹配记录。若两个任务收到相同 provider ref，第二个任务可能被静默映射到第一个任务的 ledger 记录，破坏任务隔离。

需要在写入 ledger 前检测 provider_ref 冲突并 fail-closed（不得覆盖或沿用另一任务记录）；查找时也应要求恰好一条匹配记录，否则返回明确 unknown/error。补负控：两个不同 task_id 的 submit 返回相同 provider id，确认不会产生可 poll/可 succeeded 的歧义映射。

### 3. 身份字段冲突需拒绝

当前归因表达式使用 OR：body 的 provider_ref 匹配即可忽略 body.task_id 的冲突；message 层同样只要 provider_ref 或 task_id 任一匹配即可。建议当响应同时提供多个身份字段时，要求所有已提供字段均与本地记录一致；出现冲突时返回 unknown，并加入 provider_ref 匹配但 task_id 指向另一任务、以及反向冲突的负控。

## 证据与范围

- Rev3 测试记录列出 24 项测试且记录为 24 passed；这是交付侧测试记录，本次未独立执行测试。
- manifest 列出报告、实现快照、测试快照和测试记录四项 SHA256；hashcheck 文件对这四项均记录 OK。本次未独立重算哈希。
- 快照测试确实包含未知 ref 零请求、poll URL 携带 ref/task_id、以及一项跨任务无归因回复负控；但未覆盖上述混合消息顺序、重复 provider_ref 和身份字段冲突场景。
- 账号身份与 session 的强绑定仍未实现；ledger 仍是进程内存状态。两项已在报告中披露，应继续保持为限制，不得将当前单进程测试描述为跨进程 exactly-once。

**复审要求：** 补齐上述归因/唯一性防护及负控，更新固定 SHA 交付、manifest/hashcheck 与可读测试记录后再提交。当前保持离线实验状态；真实登录、真实派发及生产接线仍需另行授权和审查。
