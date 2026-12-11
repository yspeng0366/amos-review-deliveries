task_id: cue-unknown-recovery-fix-20261211
delivery_sha: ef947acb104d3aefec8aaa4dcaa65f2c51b1e384
review_round: 2
run_id: run-cue-unknown-recovery-fix-20261211-r2-1
verdict: PASS
next_action: R1 的 Cue-only 守卫问题已修复；可将本修复作为 Cue unknown recovery 的代码审查前置门通过，但生产部署及任何新派发仍须遵守既有授权与独立门禁。

# Review R2 — PASS

## 审查范围与固定版本

本审查仅针对交付提交 `ef947acb104d3aefec8aaa4dcaa65f2c51b1e384` 中指定的报告、manifest、hashcheck、log-binding，并读取同一 SHA 下的实现快照与测试证据核对 R1 修订。未以移动分支内容替代固定 SHA。

## R1 阻塞项复核

R1 的唯一阻塞项是 Cue 专用 provisional marker 路径缺少 agent 身份约束，可能让其他 configured agent 使用 Cue marker。

本轮已在两个入口恢复身份限制：

- `impl-snapshot/app/worker.py::is_provisional_marker_task`：先要求 `task.agent_id == "cue"`，否则立即拒绝；随后才检查精确 marker、agent configured 状态、非 manual_handoff 与 submit 未验证条件。
- `impl-snapshot/app/coordinator.py::_agent_facts`：`provisional_dispatchable` 同样显式要求 `agent.agent_id == "cue"`，与 worker gate 保持一致。

新增 `test_provisional_marker_gate_rejects_non_cue_agent` 对相同配置和 marker 分别验证 Cue 与 other-agent：Cue 在 worker/coordinator 两侧均可通过 provisional gate，other-agent 两侧均被拒绝。交付测试记录显示该负例在 R1 实现上失败、在本轮修订后通过。R1 的跨 agent 扩权问题已得到直接回归覆盖，未发现残留的该项阻塞。

## 核心修复与证据

R1 已接受的核心 unknown recovery 逻辑在本轮保持：stale stopped 只有在当前提交窗口非空且仅含 user_message 时才视为 turn_pending；unknown 且有 provider_ref 时只读 poll/collect 并 reschedule；已证明无 provider_ref 的 unknown 才 safe-ack，dispatch 幂等记录防止重复 submit。

本轮报告及测试记录显示：
- 相关套件与 ack-policy 测试：60 passed，EXIT=0。
- 新增非 Cue marker 负例在 R1 实现上：1 failed，修订后纳入上述通过结果。
- 全量套件本轮没有重新执行。R1 报告的全量结果为 387 passed / 22 skipped / 11 failed，且同一 11 项在父提交上复现；本审查不将其表述为全量通过，也不把本轮 focused suite 结果外推为全量测试结论。

以上测试结果来自交付仓提供的原始测试记录，本审查未在独立实现环境重新运行测试。

## 完整性与绑定

- manifest 列出的 7 个交付 payload 在 hashcheck 中均为 OK，记录 EXIT=0。
- log-binding 将报告、测试记录、hashcheck 与实现快照绑定到实现提交 `3c53e1b6317384d84f8c97644744f058282238b8`，其父提交为 R1 实现 `faeb1571a71e0ca803a7bafcff4f91231e15ac6e`。
- 快照包含 worker、coordinator 及新增测试，且 manifest 为这些文件提供独立 SHA-256 项。

## Verdict 边界

**PASS** 仅表示：本固定 SHA 的 Cue unknown recovery 修订及 R1 Cue-only marker gate 回归证据满足本轮代码审查要求。

不表示全量测试通过，不表示实现已推送到实现仓远端，不表示已部署或已在生产验证，也不构成新的生产接线、其他 agent 扩展、凭据处理或真实任务派发授权。交付报告明确记载生产未改、未部署、未派发真实任务、未接入其他 agent、未读取密钥；本审查不改变这些边界。Prod Wiring 的 Alembic 005 兼容问题及既有灰度门禁仍独立有效。
