# Cue waiting_user 结果回收缺口：诊断与修复方案（2026-12-12）

状态 PARTIAL：只读诊断 + 离线模型验证，未部署生产，未重派任务，
结论以复审回仓为准，不自宣 PASS。
父任务门 PASS sha256:8ce89393afbf；本包门 PASS sha256:451bac8e9ca0
（输入与输出入仓 evidence/）。

## 事实（台账 cue-two-lists-20261212）
- 任务A 工单 AMOS-OPS-20261212-47ecba01，12:40:09Z 派发，
  parent planned / child waiting_user，dispatches 恰 1（submitted）、
  turns 恰 1（delivered），credits 1300 不变。
- 事件链：lease_acquired → queued → submitted → dispatched →
  running → polled（+0.9s）→ adapter_waiting_user → lease_released。
- provider 侧已回复 5 项清单，marker user/assistant 各 1，
  task_status=stopped；600s 后 AMOS 侧仍 parent=planned /
  child=waiting_user，result_text=null，无自动续驱。

## 根因（三层）
1. 映射层：首轮 poll 在提交后约 0.9s，provider 处于瞬态 waiting，
   适配器 `_classify` 映射 waiting_user（manus_cue.py raw=="waiting"）。
   附带缺陷：`_waiting_kind` 不按本轮 submission marker 过滤事件，
   复用主会话里上一轮的 stale waiting status_update 也能把本轮
   stopped/waiting 误分类为 waiting_user。
2. 租约/队列层：worker `process_task` 见 waiting_user 即 break，
   `is_safe_ack("waiting_user")=True` 于是 ack 丢弃队列条目，
   租约正常释放——任务从驱动面消失，只剩 DB 里一行 waiting_user。
3. 续驱层：`RESCHEDULABLE` 与启动恢复 `requeue_dispatchable`
   都不含 waiting_user（后者只恢复 dispatched/running/verifying/
   unknown 且有 DispatchRecord 者）。故 provider 后续 stopped+回复
   永无人 poll/collect，parent 聚合永不触发。600s 无回收即此因，
   与 provider、credits、租约 fencing 无关。

## 修复方案（待复审，部署另行授权）
1. 续驱：waiting_user 且有 DispatchRecord（已提交证明）者纳入
   reschedulable 与启动 requeue，poll-only 驱动（dispatch record
   保证不重提交）；退避重投，恢复轮询设上限（如 30 次）。
2. 回收：恢复 poll 重新分类，provider stopped + 本轮 marker 回复
   证据齐备 → collect 终局 succeeded；终局转换幂等，重复恢复
   no-op，恰好一次。submit_count 恒为 1，禁止重派。
3. 真等待：达上限仍 waiting（真 AskUser/confirm）→ 停续驱、
   标记 needs_user 停放，不伪造成功，等用户输入通道处理。
4. 映射加固：`_waiting_kind` 只认本轮 marker 之后事件，
   stale waiting 不分类本轮。
5. 存量处置：任务A 本身不重派；修复部署后由恢复路径 poll-only
   回收其既有回复终局，或经复审后人工对账关闭——二选一待复审定。

## 离线验证
evidence/cue_waiting_recovery_offline_tests.py 模型复现现行规则
卡死（safe-ack+不 reschedule+不 requeue）与修复后恰好一次回收、
不重派、无 dispatch record 不自动驱动、真等待上限停放、
stale waiting 过滤，共 14 项全过，原始输出入仓。
模型为规则级验证，不冒充生产代码已改。

## 边界
不重派任务A、不派任务B、不改 batch4 ledger、不部署生产、
不碰凭据。整体仍 PARTIAL。
