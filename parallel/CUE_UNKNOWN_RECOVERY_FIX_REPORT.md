# AMOS Cue unknown 续驱修复报告（送审，生产未部署）

- 日期：2026-12-12 CST（2026-12-11T16:04Z 起组装）。
- 授权口径：用户 2026-12-11 23:55 同意在实现仓与交付仓改代码、跑测试、推仓送审。
- 诚实状态：**非生产、未改生产、未部署**。本修复只存在于实现仓本地 commit 与本交付仓快照；生产仍跑现行代码，未派发任何真实任务，未碰其他 agent，未读密钥。扩围第二批（`parallel/CUE_EXPANSION_BATCH2_PLAN.md`）派发仍以本修复复审 PASS 为前置门，且部署本身另需授权（候选写路径与生产 Alembic 005 不兼容问题见 R5 复审，本修复不改变该结论）。
- 实现仓 commit：`faeb1571a71e0ca803a7bafcff4f91231e15ac6e`（父提交 `b6ab0bf720b84c61428b1d246c3b38f44ae141df`；实现仓 master ahead 5 / behind 22，未 push 远端，本轮不推实现仓）。
- 改动文件（4 个，+271/−24）：`app/adapters/manus_cue.py`、`app/worker.py`、`tests/test_cue_unknown_recovery.py`（新，5 tests）、`tests/test_r1_regressions.py`（ack policy 断言更新）。四文件原文已入 `impl-snapshot/` 对应路径，与实现仓逐字节 cmp 一致。

## 1. 问题（灰度首批暴露）

非 marker 真实任务首轮 poll 时 provider 尚未完成，任务落 `adapter_unknown` 后 worker 停驱：`process_task` 对 unknown（非 provisional marker）直接 break，`is_safe_ack` 又把 unknown 当安全点 ack 掉，任务被搁置、只能靠人工 `POST /coordinator/run/{parent}` 收口。两个根因：

1. **适配器 stale-stop 误判**：提交后 provider 状态仍可能是上一轮的 `stopped`，本轮窗口内只有刚发的 user_message、无任何生命周期/回复事件，旧逻辑把这种「本轮尚未开始」判成 unknown。
2. **worker 对可续驱 unknown 停驱+ack**：unknown 且带 `provider_ref` 时本可只读 poll/collect 续驱（dispatch 记录保证绝不重提交），旧逻辑却停驱并 safe-ack，等于把可恢复任务丢弃到人工通道。

## 2. 修复

### 2.1 `app/adapters/manus_cue.py`（stale stopped → turn_pending）

`raw == "stopped"` 分支前置 stale-stop 守卫：取本轮 `submitted_ms` marker，窗口 = marker 之后事件；**仅当窗口非空且全部为 `user_message`** 时返回 `status=running, stop_reason=turn_pending`。其余情形（idle stop、窗口为空、已有 agent 活动、无 marker）全部落回原保守路径（waiting_user / unknown 等），**永不判 succeeded**。marker/window 计算上提复用，下游 stopped 判定逻辑不变。

### 2.2 `app/worker.py`（unknown+provider_ref 只读续驱）

- `process_task` 轮询 break 条件收紧：unknown 仅在「非 provisional marker **且无 provider_ref**」时停驱；带 ref 的 unknown 继续 poll/collect。
- `is_safe_ack(status, has_provider_ref=None)`：unknown 不再无条件是安全点——仅当**已证明无 provider_ref**（`has_provider_ref is False`）才 safe-ack（防队列空转）；带 ref 或未证明一律不 ack。终局/waiting/missing 口径不变。
- `RESCHEDULABLE` 加入 `unknown`；新增 `_settle_queue_entry` 统一结算：safe-ack → ack；可续驱 → reschedule（InMemoryQueue backoff / Redis pending-claim）；其余留 pending 待队列恢复。`drive_queue` 与 `main` 两条路径共用，结算前以 `has_provider_ref(db, task_id)` 读持久化状态。
- 续驱全程只读 poll/collect：dispatch 记录使重提交不可能（新测试 `test_unknown_resume_never_resubmits` 断言）。

### 2.3 测试

新 `tests/test_cue_unknown_recovery.py` 5 tests：

1. `test_stale_stopped_with_only_user_message_is_turn_pending` — stale stopped+仅 user_message 窗口 → running/turn_pending。
2. `test_true_idle_stop_stays_unknown` — 真 idle stop 仍 unknown（保守不变量）。
3. `test_unknown_with_provider_ref_rescheduled_to_completion` — unknown+ref 被 reschedule 并续驱到终局。
4. `test_unknown_without_provider_ref_safe_acked_no_spin` — unknown 无 ref safe-ack 不空转。
5. `test_unknown_resume_never_resubmits` — 续驱绝不重提交。

`tests/test_r1_regressions.py::test_ack_policy_safe_points_only` 同步新口径：unknown 移出无条件安全点，断言无证明/带 ref 不 ack、无 ref 才 ack。

## 3. 证据（`evidence/cue_unknown_recovery_tests.txt`，Python 3.12.3 / pytest 9.2.0）

| 项 | 结果 |
|---|---|
| 相关套件（cue_unknown 5 + manus_adapter 44 + adapters 6 + r2_worker_queue 3 = 58）+ ack policy 1 | **59 passed，exit 0** |
| 新测试在父提交 b6ab0bf 旧代码上（回归有效性） | **4 failed / 1 passed**（idle-stop 保守不变量新旧皆过，其余 4 个正是修复点） |
| 全套 `pytest tests/ -q`（本轮复跑） | **387 passed / 22 skipped / 11 failed**，exit 1 |
| 同日先行全套运行 | 386 passed / 22 skipped / 12 failed = 11 基线 + 1 flaky（复跑时该 flaky 通过，387/11） |
| 基线证明：上述 11 个失败在父提交 b6ab0bf 上逐一复跑 | **11 failed**，同一集合——全部为改动前既有失败，**未新增失败** |

11 个基线失败分布：test_coordinator 2、test_m1_fixes 1、test_m1_round3 1、test_m21dc_e2e 4、test_r11_faults 1、test_r1_regressions 2。清单与原始输出行见证据文件。

## 4. 边界与未做事项

- 未改生产、未部署候选代码、未派真实任务、未接其他 agent、未读/未注入任何密钥。
- 实现仓未 push（ahead 5/behind 22 的分叉处置不在本轮授权内）；交付仓快照为审阅正本。
- 本修复 PASS 只解除扩围第二批的前置门之一；生产部署路径（与 Alembic 005 的兼容处置）与实际派发仍需主线/用户另行决策。

## 5. 交付物

- 本报告 `parallel/CUE_UNKNOWN_RECOVERY_FIX_REPORT.md`
- `evidence/MANIFEST_CUE_UNKNOWN_RECOVERY.sha256`
- `evidence/cue_unknown_recovery_tests.txt`（原始输出）
- `evidence/cue_unknown_recovery_hashcheck.txt`
- `evidence/cue_unknown_recovery_log_binding.txt`（绑定 impl commit / 测试数 / 基线说明）
- 快照：`impl-snapshot/app/adapters/manus_cue.py`、`impl-snapshot/app/worker.py`、`impl-snapshot/tests/test_cue_unknown_recovery.py`、`impl-snapshot/tests/test_r1_regressions.py`

## Revision 2（R1 REVISE 逐项回应，2026-12-12）

R1 verdict（`REVIEWS/cue-unknown-recovery-fix-20261211-r1-run-cue-unknown-recovery-fix-20261211-r1-1.md`，交付 SHA `85cf4c2042a1e5c0e3501256c3e7dadea7521b74`）唯一阻塞项：快照 `app/worker.py::is_provisional_marker_task` 的 Cue-only 守卫被放宽为任意非空 `agent_id`，使其他 configured 未验 submit 的 agent 也能走 Cue 专用 provisional marker 路径，超出本修复范围。核心 unknown 续驱逻辑与证据口径 R1 已接受。

处置（实现仓新 commit `3c53e1b6317384d84f8c97644744f058282238b8`，父 `faeb1571a71e0ca803a7bafcff4f91231e15ac6e`，仍未 push 实现仓、生产未部署）：

1. **恢复 Cue-only 守卫（worker）**：`is_provisional_marker_task` 首条件改回 `task.agent_id != "cue"` 直接拒绝；注释/docstring 明示 marker 路径 Cue 专属。
2. **同类收紧（coordinator，主动补齐）**：`Coordinator._agent_facts` 的 `provisional_dispatchable` 同样缺 Cue 身份条件（R1 未点名，但与 worker 是同一扇门的两侧），一并加 `agent.agent_id == "cue"`，避免 plan 选中非 Cue agent 后 worker 拒驱的不一致。`app/coordinator.py` 原文已入快照。
3. **跨 agent 负例回归测试**：新 `test_provisional_marker_gate_rejects_non_cue_agent`——cue 与 other-agent 同为 configured+submit 未验、同一 marker objective：worker 门 cue=True / other=False，coordinator facts cue provisional=True / other=False。该测试在 R1 代码（faeb157）上 **1 failed**（红），修复后绿。
4. **复跑**：相关套件（cue_unknown 现 6 + manus_adapter 44 + adapters 6 + r2_worker_queue 3 = 59）+ ack policy 1 = **60 passed，exit 0**。全套口径不变（R1 已接受 387/22/11 基线说明；本轮改动仅收紧门+加测试，相关套件全绿）。
5. 快照刷新：`impl-snapshot/app/worker.py`、`impl-snapshot/app/coordinator.py`、`impl-snapshot/tests/test_cue_unknown_recovery.py` 与实现仓 3c53e1b 逐字节 cmp 一致；manifest/hashcheck/log-binding 已按 Revision 2 重新生成并绑定新 impl commit。
