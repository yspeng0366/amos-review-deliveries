# 小豆/Hark 自研实验车道适配器 Rev4（回应 r3 REVISE `23dde96`）

dispatch-gate PASS sha256:1a8c96dc01b1。状态仍 **PARTIAL / 离线**，未登录、未真实请求、未接生产。

impl `e645b0f8f449fdf936269d0d59160b15107b1d69`（分支 `agent/experimental-hark-xiaodou`），快照与测试记录同 Rev3 路径更新（tests_rev4）。

## 三项修复
1. **逐消息归因**：succeeded 的 result 只从明确匹配当前 provider_ref/task_id 的 assistant message 中选取（body 级归因时仅选无身份字段的消息）；归因到其他任务的消息永不被选中。负控 `test_mixed_messages_result_bound_to_attributed`：匹配消息在前、他人消息在后，结果为前者。
2. **provider_ref 唯一**：submit 写入 ledger 前检测 ref 冲突，冲突 fail-closed `outcome_unknown/provider_ref_conflict` 不覆盖不沿用；poll/evaluate 查找要求恰好一条匹配。负控 `test_duplicate_provider_ref_conflict_fail_closed`。
3. **身份冲突拒绝**：body/message 已提供的 provider_ref 与 task_id 必须全部与本地记录一致，任一冲突返回 `unknown/identity_conflict`（去掉 OR 漏洞）。负控 `test_identity_conflict_rejected`。

测试：Python 3.12.3 / pytest 9.2.0 / 27 items / **27 passed**（`evidence/experimental_hark_xiaodou_tests_rev4.txt`）。限制不变：account_label 标签 pin、ledger 进程内存、单进程锁；每平台各一 disposable account 串行，主号排除，真实登录/派发另行授权。
