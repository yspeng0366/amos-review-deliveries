# Cue 生产 detail.turn_id 关联键部署证据（2026-12-12）

用户 12:59 确认部署。Rev19 PASS（70aa734）next_action 硬门：部署生产
detail.turn_id 写入并回读证明等于 adapter_turns.id，未完成不得派发 task3。

## 改动（impl 提交 e6a46c9，基线 ad9f5e4）
- ConversationBusyError 携带 turn_id/agent_id（app/adapters/base.py）
- submit/continue 两处 busy raise 传 turn_id=self._turn_id（manus_cue.py:393,808）
- defer 事件 detail 改 {agent_id, turn_id}（app/tasks.py:321）
- 回归断言：defer detail.turn_id == deferred AdapterTurn.id
  （tests/test_r2_turn_isolation.py，4 passed）

## 部署
- 探活 gate PASS ec8b8faf6ca8：生产三文件哈希与本地基线一致，六容器 running
- 备份：/opt/amos/backups/turnid-20261212-050159（回滚点）
- 部署 gate PASS e904b83a374e：同步三文件，compose 重建 amos-api+worker
- 健康：GET /health -> {"status":"ok"}（首查启动中 502，复查 ok）
- 生产哈希回读 = 补丁哈希：
  base.py ac55d7e3… / manus_cue.py 86e4419d… / tasks.py dbbf3993…

## 回读证明（证据等级：容器内隔离验证）
无真实 defer 发生（未派发任务）。在生产 amos-api 容器内用内存库+假
busy 适配器跑真实 TaskService.dispatch 路径：
task_status=queued
defer_detail={'agent_id': 'cue', 'turn_id': 'bbbb…bbbb'}
turn_pk=bbbb…bbbb delivery_status=deferred
ISOLATED_PROOF_OK detail.turn_id == adapter_turns.id
验证 gate PASS c83d754ededb。未写生产库、未发真实任务。
真实 defer 事件的 detail.turn_id 将在 task3 派发对账时由编排器逐项校验
（legacy 无 turn_id 事件 fail-closed 不变）。

## 边界
只部署这一项；未派发剩余六项；异常回滚路径=备份目录三文件恢复+重建。
结论待复审，不自宣 PASS。
