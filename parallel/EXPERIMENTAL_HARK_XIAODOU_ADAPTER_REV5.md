# 小豆/Hark 自研实验车道适配器 Rev5（回应 r4 REVISE `5ea6a44`）

dispatch-gate PASS sha256:1a8c96dc01b1。状态仍 **PARTIAL / 离线**，未登录、未真实请求、未接生产。

impl `6b87d0acbd8475410a15e8002d467627356d417a`。

## 修复
1. **marker 纳入统一身份校验**：body 身份字段校验提到 marker/non-marker 分支之前；marker 消息自身身份冲突不计命中。负控 `test_marker_identity_conflict_rejected`（错误 body.provider_ref、错误 body.task_id、message 身份冲突均 unknown）。
2. **marker 须终态**：精确 marker + terminal 才 succeeded；非终态/缺失 state 返回 `running/marker_seen_not_terminal`。负控 `test_marker_requires_terminal`。
3. **快照测试绑定**：测试记录 `evidence/experimental_hark_xiaodou_tests_rev5.txt` 头部给出 impl 工作树文件与交付快照的 sha256 逐对相等（适配器 `118d4943…`、测试 `c6fd41be…`），证明 29 passed 测的正是交付快照内容。Python 3.12.3 / pytest 9.2.0 / 29 items / **29 passed**。

限制不变：account_label 标签 pin、ledger 进程内存、单进程锁；每平台各一 disposable account 串行，主号排除，真实登录/派发另行授权。
