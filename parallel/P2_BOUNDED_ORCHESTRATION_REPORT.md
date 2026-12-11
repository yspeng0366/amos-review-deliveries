# P2 — 有界多 Agent 编排 + Transport Adapter 状态契约（Mock/离线）

- 任务书：`REVIEWS/DIEHAO_AMOS_NEXT_TASKBOOK_20261211.md` 第 4、5 节（P1 已 PASS Rev6，verdict `d1d3be4`）
- 范围：Mock/离线，不接真实账号、不改生产、不注入密钥；Muse 唯一控制面，不复制 commander 权限模型、不开放 A2A 循环

## P2-A 有界编排 `orchestration/bounded.py`（分支 agent/p2-a `07ff33f`）

- parallel：多成员独立产出，统一 task_id/run_id/input_version + input snapshot sha256 指纹；凭据形状键在成员看到前拒绝（只报路径不报值）；每成员深拷贝快照；结果保输入顺序。
- review：初稿 → 独立审查（作者不得自审、审查者互异）→ 控制面 summarizer。TaskContract（permissions/acceptance_criteria）冻结只读；审查者返回改写权限/验收标准/final_verdict 等键即 policy violation，意见丢弃并记录；ReviewOpinion（仅 recommendation）与 FinalVerdict（summarizer 决定、含 decided_by）分离。作者失败则审查/汇总 skipped 且无裁决；部分审查失败仍汇总但 partial；全审查失败不调用 summarizer。
- relay：固定 hop 上限（1 ≤ max_hops ≤ 32 硬天花板），重复参与者/回环在重复执行前检测停链，未知路由/达上限 returned_to_control 交回控制面。
- 通用：并行上限（单 run + 跨 run 共享信号量）、per-member 与 overall 超时、CancelToken 协作取消、失败隔离、同成员同会话串行（run 内/跨 run）、聚合诚实（succeeded/partial/failed/cancelled/timed_out，单失败不伪装全体成功）、每 outcome 含成员身份/session/task_id/run_id/input_version/输入指纹。
- 已知语义：线程不可杀，超时/取消后不配合 token 的成员继续后台运行并持有 session 锁至返回，串行不破坏。
- 测试：`orchestration/test_bounded.py` 32 tests OK。

## P2-B Adapter 状态契约 `orchestration/adapter_contract.py`（分支 agent/p2-b `f7c6dd4`）

- 六状态 not_started|submitted|response_observed|completed|failed|submission_unknown；AdapterResult frozen dataclass：provider/account_key（凭据形状拒绝）、task_id/run_id、transport kind（official_api/visible_ui/cli）、submission/response evidence、completion_signals、error_class/retryability、tz-aware 有序时间戳。
- 证据随状态单调且种类须匹配 transport（API ack 不能冒充 UI proof；artifact_observed 唯一跨 transport 完成信号）；submission_unknown 必须无证据。
- 错误形状：非 failed/unknown 时 error 必须 none；failed 须确定性 error；retryability 与规范映射一致（unknown_error fail-closed）；pre-submit 类错误不得带证据。
- 状态机：completed/failed 终局无出边；submission_unknown 只可经对账转 response_observed/completed/failed，永不转 submitted/not_started（不自动重发）；已确认 submitted 不得回退 unknown；同一 run 身份/transport/证据/关键时间戳不可改写；retryable failed 重试走新 run_id。
- 严格 to_dict/from_dict（字段集精确、naive 时间戳/未知枚举/凭据形状全拒）；MockTransportAdapter 确定性离线示例，重复 submit 幂等（submission_attempts 恒 1，含 8 线程并发）。
- 测试：`orchestration/test_adapter_contract.py` 51 tests OK。

## 合并实测

- 合并 master `44448f3`（P2-A `8225ba8` + P2-B，__init__ 冲突保留双导出）。
- 全套：`pytest channel watcher orchestration -q` → **485 passed, 208 subtests, EXIT=0**（48.26s）。

## 边界

Mock/离线限定；生产接线、真实账号、真实 provider、Cue 注入均未授权未动。
