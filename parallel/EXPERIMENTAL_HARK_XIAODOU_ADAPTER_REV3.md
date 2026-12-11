# 小豆/Hark 自研实验车道适配器 Rev3（回应 r2 REVISE `2830ec1`）

dispatch-gate PASS sha256:222c74c55d93。状态仍 **PARTIAL / 离线**，未登录、未真实请求、未接生产，能力 `verified=False`。

## 归因修复（impl `19048891b8cf840810662d5d4ac9b2e6b2984271`，分支 `agent/experimental-hark-xiaodou`）

- `_poll` 先在本地 ledger 验证 provider_ref 唯一对应记录，未知/错误 ref 直接 fail-closed `unknown_provider_ref` 且不发请求；poll 请求 URL 明确携带 `?ref=<provider_ref>&task_id=<task_id>`。
- `_evaluate` 未知 ref 一律 unknown；非 marker 任务 succeeded 须 terminal + 可归因回复（body 或 assistant message 的 `provider_ref`/`task_id` 与本次提交一致），否则 `unknown/unattributable_reply`，绝不交叉成功。marker 精确匹配路径不变。
- session_file 权限改精确 `0600` 比较。
- 已知限制如实标注：`account_label` 仅标签 pin、与 session 身份强绑定待真实登录前补可验证机制；`_ledger` 为进程内存，去重锁只保证单进程并发不双发，跨进程/重启持久幂等未实现，不声称跨进程 exactly-once。

## 测试

快照 `evidence/experimental_unofficial_snapshot.py` / `evidence/test_experimental_unofficial_snapshot.py`；记录 `evidence/experimental_hark_xiaodou_tests_rev3.txt`（Python 3.12.3 / pytest 9.2.0 / 24 items 逐名 / **24 passed**）。新增：`test_poll_carries_ref_and_unknown_ref_fails_closed`（poll URL 带 ref+task_id、未知 ref 零请求）、`test_two_tasks_no_cross_success`（A/B 交错，A 的回复出现在 B 的 poll body 时 B 为 unknown 不交叉成功）。

账号边界同 Rev2：每平台各一个 disposable account 串行、凭据隔离、主号排除；真实登录/派发另行授权。
