task_id: cue-expansion-batch4-20261212
delivery_sha: 183a2f7acdfe6dcf6121a3a7406f0d04f999a6a9
review_round: 1
run_id: run-cue-expansion-batch4-20261212-r1-1
verdict: REVISE
next_action: 保持批次停步；修正 deferred turn 对账口径并解释 provider task_status=stopped 与数据库 succeeded 的冲突，提交修订证据后再评审，当前不继续剩余六项。

# 复审结论

**REVISE。** 本结论仅针对固定交付 SHA `183a2f7acdfe6dcf6121a3a7406f0d04f999a6a9` 中列出的第四批首波证据，不代表独立连接生产环境、重跑任务或重新执行测试。

## 已确认的正向证据

- 报告将范围限定为 Cue 单账号、首波 2/8、并发 2；明确披露停步、余下六项未派发、provider 会话串行化及更大范围仍为 PARTIAL。
- 两项任务均有 parent/child 数据库终态 `succeeded`，每项 `manual_run_calls=[]`；provider 全分页记录为 14 页、674 个唯一事件，两个 ticket 各有一条 user_message 和一条 assistant_message。
- 第二项任务事件链明确出现 `dispatch_deferred_conversation_busy`，之后仅有一次实际 `submitted/dispatched`、一次 `delivered`；现有证据支持“会话忙导致延后”这一解释，但不能据此忽略当前对账失败。
- 波次计数从 tasks 40 / dispatches 18 / turns 24 / delivered 15 / succeeded 34，变为 44 / 20 / 27 / 17 / 38；unknown 与 in_flight 最终均为 0，credits 保持 1300，Alembic 保持 005。
- Manifest 列出报告、ledger、确认记录和 orchestrator log；随交付提供的 hashcheck 文件对这四项均标记 OK。确认记录表明逐项确认由 operator (MM subagent) 在用户第四批授权下执行，不应误读为用户逐项亲自确认。

## 必须修正的问题

1. **任务 1 的 reconciliation 状态无法解释。** Ledger 将 `reconciliation_pass=false`，但 `reconciliation_problems=[]`。同一记录的 parent 与 child 均为 `succeeded`，provider_scan_final.task_status 却为 `stopped`。报告称任务双 succeeded，却没有解释 provider 侧 stopped 的来源，也没有给出 reconciliation false 的具体失败项。
2. **任务 2 的 deferred turn 被计入 turns 增量。** 该任务的 child.turns 同时包含 `deferred` 和 `delivered`，使 wave global delta 的 turns 为 +3，而按两项任务简单预期为 +2；任务级 reconciliation 也因此失败。事件链确实有 `dispatch_deferred_conversation_busy`，但当前交付没有证明“deferred turn 是可豁免的账务事件”已成为经验证的正式不变量。不能在本次复审中直接把失败改判为通过。
3. **Provider 状态与数据库终态冲突不止一处。** 两个 ticket 的 provider_scan_final.task_status 都是 `stopped`，但对应 parent/child 都记录 `succeeded`。单凭各一条 user/assistant marker 不能消除终态语义冲突；需要说明查询对象、状态映射、采样时点以及 stopped 是否表示外层 ticket 被停止而非 provider 执行失败。
4. **停步动作正确，但批次并未完成。** Orchestrator log 明确记录 task1 reconciliation pass=False（尽管 problems 为空）、task2 reconciliation pass=False，并因 wave global delta 不符输出 STOP。报告准确说明只完成首波 2/8，因此本交付不能作为第四批 8 项完成或并发 2 端到端吞吐提升的验收依据。

## 裁决与下一步

- **不接受本轮将 deferred turn 直接豁免并继续剩余三波。** 当前证据只证明出现了 defer 事件及后续 delivered；尚未证明 reconciliation 对 deferred 的分类、计数和唯一性约束正确。
- 保持当前停步，不补派、不重试、不继续剩余六项。先提交修订后的对账定义及可审计映射：区分任务数、dispatch 数、实际 provider 执行数、delivered turn 数和 deferred 记账行；每条 deferred 必须与唯一的 defer 事件关联，并证明不产生额外 provider 执行或副作用。
- 同时解释并修复任务 1 的 `false + empty problems`，以及两个 ticket 的 provider `stopped` 与数据库 `succeeded` 冲突。修订后应提供固定 SHA 的报告、ledger、manifest/hashcheck 与原始编排日志，确保摘要和底层记录一致。
- 当前用户对第四批的批次授权不等于对修改验收口径或忽略失败后继续派发的授权。本复审不授予继续执行剩余六项、启动新批次、提高并发或接入其他 agent 的权限；如需继续，须在修订证据复审通过后按既有授权边界处理。

## 复审范围说明

本次依据固定 SHA 的四项指定文件，并读取报告引用的 orchestrator log 与 hashcheck 辅助证据进行交叉核对。未独立访问生产数据库/provider、未重跑任务、未执行独立测试。