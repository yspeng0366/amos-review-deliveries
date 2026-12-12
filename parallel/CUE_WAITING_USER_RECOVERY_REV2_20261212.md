# Cue waiting_user 回收 Rev2（2026-12-12，回应 r1 REVISE e54b892）

dispatch-gate PASS sha256:d8d686851b2c（输入与输出入仓）。
状态仍 PARTIAL：未部署生产、未重派任务A、未派任务B、未改
batch4 ledger。结论以复审回仓为准，不自宣 PASS。

## CUE-WAIT-R1-1 修复：实际 worker/TaskService 路径
- `source_snapshot/app/worker.py`：`process_task` 新增 poll-only
  recovery 分支——waiting_user 且有持久 submitted DispatchRecord
  时重新 poll（verifying 则 collect），永不 dispatch/submit；
  仍 waiting 且未达上限返回 `waiting_recovery`（入
  RESCHEDULABLE，队列退避重投；is_safe_ack 不含它，不会被
  safe-ack 丢弃）；达上限/不合格返回 waiting_user 停放。
  `requeue_dispatchable` 纳入 submitted 记录且 provider_ref
  与任务一致的 waiting_user（启动恢复）。
- `source_snapshot/app/tasks.py`：`waiting_recovery_state` /
  `claim_waiting_recovery`——资格=waiting_user+记录
  submit_status=submitted+provider_ref 非空且与任务一致；
  prepared/submitting/failed/outcome_unknown/缺失或不一致
  provider_ref 一律不激活。尝试计数由持久 TaskEvent
  （waiting_recovery_poll）统计，上限 30，跨重启不丢；
  claim 在租约 fencing 下记录。
- `source_snapshot/app/task_state.py`：waiting_user 新增
  verifying/unknown 合法转移（poll 成功回收路径）。
- `source_snapshot/app/adapters/manus_cue.py`：
  `_waiting_kind(events, marker)` 按 turn 提交 marker 过滤
  （ts>=marker，缺失/非法时间戳排除，边界相等计入）；
  `_classify` waiting/stopped 均传 marker；无 marker 时
  waiting 停放 waiting_user/unknown_waiting，不拿可能过期
  事件归因具体 kind。既有两项 waiting 测试改为先 submit
  建立 marker（新 fail-closed 契约）。

## 集成回归（真实 process_task/drive_queue/TaskService/DB）
`source_snapshot/tests/test_cue_waiting_recovery_rev2.py` 7 项：
1. stranded waiting_user 重 poll→collect→succeeded，submit 恒 1，
   终局转移恰 1 次，终局后重复投递不 poll 不重投；
2. 真 waiting 退避重投后回收成功，rescheduled>=1；
3. 真 waiting 达持久上限停放，达限后不再 poll；
4. prepared/submitting/failed/outcome_unknown 记录不激活；
5. provider_ref 缺失不激活；
6. 启动 requeue 只含 submitted waiting；
7. marker 窗口过滤（过期/边界/缺失/非法/窗内）。
原始输出 `evidence/cue_waiting_rev2_tests_output.txt`：
7 passed exit_code=0。全套
`evidence/cue_waiting_rev2_full_suite_output.txt`：
274 passed, 15 skipped, exit_code=0。

## 边界
生产部署、任务A 存量回收、任务B 派发均未做，须复审 PASS
后另行授权。PASS 不自动授权生产变更。
