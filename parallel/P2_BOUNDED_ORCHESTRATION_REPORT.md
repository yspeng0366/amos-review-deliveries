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

## Revision 2（复审 r1 REVISE 三项 P2-A 修复）

复审：`REVIEWS/p2-bounded-orchestration-20261211-r1-run-p2-bounded-orchestration-20261211-r1-1.md`（delivery `e5b987f`）。仅改 `orchestration/bounded.py` + `orchestration/test_bounded.py`，边界不变（Mock/离线）。

1. **超时后排队成员不得执行**：`_Slot` 增加 pending/running/expired/cancelled 状态机 + 自有锁。绝对 run deadline 传入 worker；worker 获信号量与 session 锁后、调 `spec.execute` 前原子 `try_start(deadline, token)` 检查 slot 状态/deadline/取消；协调器 overall timeout/取消时对仍 pending 的 slot 原子 `terminalise_pending`，与 worker 转入用户代码互斥（先拿锁者赢），不取消共享 token 误伤兄弟。已启动成员仍可作 zombie 完成（既有语义）。
2. **ReviewOpinion 身份伪造**：dataclass 路径逐字段校验 member_id/session_id/task_id/run_id/input_version/input_fingerprint 与当前 reviewer + run context 全等（含类型，非 str 即拒）；recommendation/comments/findings 与 mapping 路径同等类型与 bounds 校验（recommendation 非空 ≤256、comments str ≤10000、findings str 或 ≤100 条 list/tuple、每条 str ≤2000）。意见一律由校验后 context 重构，不透传 reviewer 对象；任一不符意见丢弃 + violation 记录 + summarizer 不收到。
3. **畸形 findings 不逃逸**：findings 只接受 str 或有界 list/tuple[str]，None/int/mapping/bytes/其他形状一律转 reviewer failure（partial）；comments 非 str 不再 `str()` 强转；`review()` 另对 `_parse_opinion` 做异常兜底转 violation，畸形输出不逃逸。

回归测试（`test_bounded.py` 32 → 41 tests，+40 subtests）：同 session 锁等待 + 跨 run 信号量等待两条确定性用例（holder 在等待 run 返回 `timed_out` 后才释放，断言 waiter 回调 0 次）；六个身份字段逐字段伪造 + 字段类型伪造 + recommendation/comments/findings 类型与 bounds 逐项；mapping findings=None/int/mapping/bytes/object/混合类型转 partial、合法 string/list/tuple 接受。新测试在旧代码上红：`evidence/p2_rev2_red_on_old.txt`（40 failed / EXIT=1，两 waiter 均在 timed_out 后执行 `['waiter']`）。

实测：`~/workspace/amos-hub-impl/.venv/bin/pytest channel watcher orchestration -q` → **494 passed, 248 subtests passed, EXIT=0**（52.24s），完整输出 `evidence/p2_rev2_tests.txt`。Manifest：`evidence/MANIFEST_P2_BOUNDED_REV2.sha256`（bounded/test_bounded/adapter_contract/test_adapter_contract/报告/两份 evidence）。
