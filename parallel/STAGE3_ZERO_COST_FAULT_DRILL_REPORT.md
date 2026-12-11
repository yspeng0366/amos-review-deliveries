# Stage 3 — 零费用运行故障演练报告（2026-12-11）

**状态：** PARTIAL（待复审）；非生产、零费用、离线确定性演练；未改生产、未注入密钥、未部署。
**基线：** Stage 2 r4 PASS（review commit `8d426c3`，交付 `932e2de`）；本交付基于交付仓 HEAD `5762e7f03651eabbe0969147c3d2781692cc9a02`。
**任务书：** `REVIEWS/NEXT_STAGE_TASKBOOK_20261211.md` Stage 3；用户 2026-12-11 22:04 授权进 Stage 3，22:06 批准处理交付仓完成 Stage 3。
**run_id：** `stage3-fault-drill-20261211-r1`（演练 harness 绑定标识；复审 run_id 由 resident runner 生成）。

## 环境

- 一次性临时目录（sqlite ledger / status），fake pointer/readback source，合成身份与 SHA；无网络、无真实凭据、无生产 endpoint。
- Python 3.12.3，pytest 9.2.0（实现仓 venv 解释器，仅作测试运行器）。
- teardown：临时目录随测试销毁；无常驻设施、无端口、无外部副作用。

## 实测结果（交付方实跑）

1. 七项演练：**23 passed, 6 subtests passed, EXIT=0**（`evidence/stage3_fault_drills.txt`）。
2. Harness 逐项预期/实际 JSON：七项全 PASS（`evidence/stage3_harness.txt`，`stage3/stage3_drill_harness.py`）。
3. 全套回归 watcher/tests + channel/tests + validate_pointer 四文件：**305 passed, 137 subtests passed, EXIT=0**（`evidence/stage3_regression.txt`）。注：watcher 单跑时 `test_concurrent_first_upgrade_no_race` 曾 1 次 `database is locked`（已知并发 flake），单独连跑 3 次全 OK，pytest 全套 305 全过，如实记录不掩盖。

## 七项演练对照（预期 / 实际 / 证据）

| # | 演练 | 预期 | 实际 | 测试 |
|---|---|---|---|---|
| 1 | runner 重启 | 重启不重派；dispatch 中崩溃同 run_id 恢复（幂等）或 needs_manual（非幂等） | PASS，副作用计数=1，run_id 不变 | Drill1RunnerRestart ×3 |
| 2 | 短时断网/恢复 | 多轮离线不派不丢；部分失败（head ok/list 失败）同；断网期间 pointer 被推进不重提 | PASS | Drill2NetworkOutage ×3 |
| 3 | 旧 pointer replay | 新轮次已 claim 后旧轮次重投 = SKIP_REPLAY 不派发 | PASS（修复后；修复前 EXECUTE，见缺陷节） | Drill3OldPointerReplay ×2 |
| 4 | 重复投递 | 同批重复条目+重复 poll 只派一次 | PASS | Drill4DuplicateDelivery ×2 |
| 5 | readback timeout | 真 TimeoutError/TimeoutExpired 触发 → pending_retry/NOT ACCEPTED，永不推断成功、永不 commit；恢复后精确 identity commit 一次 | PASS | Drill5ReadbackTimeout ×5 |
| 6 | 畸形 receipt | 重复头字段/空文件/头超 12 行/round 非数字/坏 verdict/identity 不符 = 终局 result_mismatch 不 commit；同 identity 修正版仍终局 | PASS | Drill6MalformedReceipt ×5 |
| 7 | commit/readback 中断 | committer 崩溃 = commit_error 可重试；重试幂等 commit 恰一次；commit 已落账本丢失走 already；readback 重启不双 commit | PASS | Drill7CommitInterruption ×3 |

## 本阶段发现并修复的缺陷

**旧轮次 replay 语义缺口（Stage 3 演练钉死并修复）：** `channel/validate_pointer.py::decide_action` 去重键为 `(task_id, delivery_sha, review_round)` 精确键；r2 已 claim 后，r1 以不同 delivery_sha 重投时精确键未见、status=pending、attempt=0，返回 `EXECUTE`（修复前实测复现）。修复：review_round 按 task_id 单调，任一已见轮次高于当前轮次即 `SKIP_REPLAY`（fail closed）。新测试 `Drill3OldPointerReplay` 在旧代码上为红（decide 返回 EXECUTE、watcher 实际派发第二次），修复后绿；全套回归 305 passed 无破坏。

## 验收判据对照（任务书 Stage 3）

- 每项演练有预期、实际、机器可核验证据：是（上表 + harness JSON + raw evidence）。
- 恢复无重复提交或静默丢失：是（副作用计数断言：dispatch/commit 次数与 run_id 身份）。
- readback 确认精确 committed 结果及 identity fields：是（Drill5/7 断言 run_id/verdict 精确值）。
- timeout/UI 不可用/缺 run-bound 证据 = BLOCKED/NOT ACCEPTED 不推断成功：是（Drill5 pending_retry、Drill1 needs_manual、Drill6 terminal mismatch 均不 commit）。
- manifest 绑定 run ID、commit SHA、artifact digest：是（`evidence/MANIFEST_STAGE3.sha256` 24 条 + `evidence/stage3_run_binding.txt` + `evidence/stage3_log_binding.txt` + `evidence/stage3_hashcheck.txt`）。
- 手动粘贴 pointer 不算 runner E2E：本报告不声称 runner E2E；演练为 resident watcher/readback 代码路径的确定性故障注入，真实 runner 通道证据沿用零费用 E2E final5 PASS（限定范围不变）。

## 边界与已知限制

- 演练为离线 fake source，未覆盖真进程 SIGKILL 常驻 watcher、真网络断连、ChatGPT UI 不可用实景；这些状态在代码路径上映射为 offline/needs_manual/pending_retry 并已断言，但不声称实景验证。
- 整体仍 PARTIAL；本阶段 PASS（如获）不构成 Stage 4 或生产授权，Stage 4 须用户另行授权。

## 文件哈希（sha256）

- `evidence/MANIFEST_STAGE3.sha256`（24 条执行源）: `613d262977afb8fb244257c82e2ac5f2cbacdf3465d8a11101f5736805417ed9`
- `channel/validate_pointer.py`: `17bc3427c9e85531e98737e6a8c8f53d30294d123273c28300b4cd962537926c`
- `watcher/tests/test_stage3_drills.py`: `5d0736ca2f6ab3c1522c0eb368d3a717f0490f30c226dcd5eea2e1d92422b3bf`
- `stage3/stage3_drill_harness.py`: `f0eedf89c3ea546e594f089d82a0a236b988060861c8e83ddbf8ee7f182f6371`
- `evidence/stage3_fault_drills.txt`: `86bf09d0ff89e476501fcf65e596979e823a3102bc9599b810feb09c1fef2938`
- `evidence/stage3_harness.txt`: `59584cb93b232a2f2c7ee69c02e603f993dd29c611bbaac4149557d81d2e5d5b`
- `evidence/stage3_regression.txt`: `a9da66ffe6b9dc6bbf93df02de491b6d22bc1a8aefe805d5f9133deb8b94a90c`
