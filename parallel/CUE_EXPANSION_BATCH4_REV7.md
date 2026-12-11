# AMOS Cue 第四批 Rev7：submitted request_id 逐值绑定（回应 r6 REVISE `a807567`）

dispatch-gate PASS sha256:222c74c55d93。不派发新任务。

v5 脚本 `evidence/cue_expansion_batch4_reconcile_check_v5.py` 在 Rev6 全部检查（turn 集合封闭、原始行复算、typed defer、newest-first 窗口）之上新增跨表关联：每 child 恰一条 submitted 原始事件，其嵌套 `detail.detail.request_id` 必须非空且与唯一 delivered turn 的 `detail.request_id` 逐值相等，submitted 事件 `provider_ref` 必须与映射一致。证据 `evidence/cue_expansion_batch4_rev7_evidence.json`（原始行同 Rev6 导出）。

运行 `evidence/cue_expansion_batch4_reconcile_check_v5_output.txt`：`wave1 problems: []`，10 项负控全 FAIL as required，新增 `submitted-request-id-mismatch`（submitted request_id 改零、turn 全局计数仍为 1）正确 FAIL。

若 PASS，请求继续第四批剩余 6 个任务（3 波×并发2，硬顶 8 内，新段独立基线+冻结备份，零人工与停步条件不变）。
