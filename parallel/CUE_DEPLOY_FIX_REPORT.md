# AMOS Cue unknown-recovery 修复部署生产 + 零人工收口验证报告

- 日期：2026-12-12 CST（部署窗口 00:52–00:58 CST）。
- 授权：用户 2026-12-12 00:51「授权部署修复到生产」（选项确认）；此前 23:52 继续推进、23:55 两仓操作同意。
- 前置：修复 R2 复审 PASS（review `1a56d42`，impl `3c53e1b`）；batch2 r1 REVISE（`7ca216f`）要求先让 unknown 自动续驱在生产现行版本生效并提交零人工收口证据，本报告即该证据。
- 边界：仅 Cue 单账号；其他 agent 零派发零改动；不重复注入、不读密钥值；schema 不动（alembic 全程 005，未跑 006–008 迁移）。

## 1. 部署方式（最小面，非候选全量）

生产三文件（`app/worker.py`、`app/coordinator.py`、`app/adapters/manus_cue.py`）部署前与修复父提交 `b6ab0bf` 逐字节一致（diff 0 行），故只替换这三文件为 impl `3c53e1b` 版本，不引入候选其余代码、不触碰 Alembic 005 写路径兼容问题。

- 回滚点：DB 冻结备份 `/root/amos-backups/amos-db-cue-deploy-fix-20261211T165302Z.dump`（54441B，sha256 `d79198a2…e85d3`，pg_restore --list exit 0，TOC 45）；三文件原文备份 `/root/amos-backups/cue-deploy-fix-20261211T165304Z/`；旧镜像打 rollback tag（api `9aa1f8bfad05`、worker `153d0427a002`）。
- 部署：scp 三文件 → sha256 与 impl 一致（worker `f298330c…`、coordinator `47ec9037…`、manus_cue `f6e889e2…`）→ py_compile ok → `docker compose build amos-api worker` → `up -d`。
- 部署后验证：health/ready 200/200；Cue healthy revision 6；六容器 running restart 0；计数与部署前完全一致（tasks 24/dispatches 10/turns 16/delivered 7/succeeded 16/unknown 0/in_flight 0/alembic 005）；容器内三文件 sha256 与 impl 一致。证据 `evidence/cue_deploy_fix_baseline_before.json` / `..._after.json`。

## 2. 真实任务 1：child 零人工自动续驱成立，暴露 parent 合成缺口

工单 `AMOS-OPS-20261212-34846cce`，parent `865c7cfa…`，child `6f845f82…`，plan selected=["cue"]，**manual coordinator/run 调用 0 次**（编排器已删除 manual run 路径，unknown 持续 ≥240s 只停批不人工）。

child 事件链（16.4s 终局）：created→enqueued→lease→queued→submitted→dispatched→running→polled→**adapter_unknown**→polled→**adapter_running**→polled→adapter_succeeded→result_collected→result_applied→lease_released。即修复前必然冻结的 unknown 被 worker 自动续驱 poll/collect 收口，恰好一次：dispatch 1 completed、turn 1 delivered、provider 工单 user1+assistant1（13 页 638 事件全分页），credits 1300→1300。

缺口：parent 停在 `planned`——合成（synthesize）此前只由手动 `POST /coordinator/run` 触发，child 终局无人聚合父任务。编排器按停步条件停批如实记录（ledger stop），未人工收口。

## 3. 补修：parent 自动合成（impl `ad9f5e4`）并部署

- `app/worker.py` 新增 `synthesize_ready_parent`：child 终局（process_task 返回前及已终局入口）自动 `Coordinator.synthesize(parent)`；合成只读 provider（不派发不 poll）、幂等、失败不掩盖 child 结果。
- `synthesize_ready_parents` 启动扫除：requeue 时聚合所有「children 全终局但 parent 未合成」的滞留父任务。
- 回归：`tests/test_cue_unknown_recovery.py` 新增 2 tests（child 终局自动合成 parent succeeded；启动扫除关闭滞留 parent），套件 8 passed；相关套件（unknown 8 + manus_adapter + r2_worker_queue）此前 54 passed/1 failed（该 1 为新测试 adapter 工厂脚本重置的测试写法问题，改共享实例后全绿）。
- 部署：仅 worker.py 一文件（sha256 `ece96d99…`）→ build worker → up -d；health 200。启动扫除自动关闭 task1 parent（succeeded，completed_at 16:56:24Z）及另外 2 个历史滞留 planned parent（succeeded 计数 17→20，无新派发）。

## 4. 真实任务 2：parent+child 全程零人工收口

工单 `AMOS-OPS-20261212-0c963e9d`，parent `1ff5ab33…`，child `c016ab83…`，manual run 0 次，16.1s 终局，事件链同 task1（unknown→running→succeeded 自动续驱）。

三路对账全过（reconciliation_pass=True）：DB dispatch1 completed/turn1 delivered/children1/provider_ref 三处一致；全局增量 tasks+2/dispatches+1/turns+1/delivered+1/**succeeded+2**/unknown+0/in_flight+0，alembic 005 不变；provider user1+assistant1（13 页 642 事件）；credits 1300→1300；health/registry/容器重启计数全程正常。批前新冻结备份 `amos-db-cue-deploy-fix-20261211T165642Z.dump`（57210B）。

## 5. 结论与限定

- unknown 自动续驱已在生产生效并以 2 个真实任务零人工证据验证（batch2 r1 next_action 达成）；parent 自动合成补齐后全程零人工收口成立。
- 限定：样本 2 任务、单账号、Cue only；不构成第三批扩围/并发/其他 agent 批准；候选全量代码与 006–008 迁移仍未部署，生产 schema 005 不变；L4/L5、Gateway E2E 仍 PARTIAL。
- 回滚路径保留：rollback 镜像 tag + 三文件备份 + DB 冻结备份，异常可恢复部署前状态（本轮未触发）。

## 6. 证据

- `evidence/cue_deploy_fix_task1_ledger.json`（含 stop 记录与事件链）
- `evidence/cue_deploy_fix_task2_ledger.json`（三路对账全量）
- `evidence/cue_deploy_fix_baseline_before.json` / `evidence/cue_deploy_fix_baseline_after.json`
- `evidence/MANIFEST_CUE_DEPLOY_FIX.sha256` + hashcheck
- 快照 `impl-snapshot/app/worker.py`（ad9f5e4）、`impl-snapshot/tests/test_cue_unknown_recovery.py`

## Revision 2（R1 REVISE 处置）

R1（review `6405ee8`）唯一阻断：Task1 启动扫除后 parent 终态缺 ledger 级证据。补交只读核验原始记录（`evidence/cue_deploy_fix_task1_post_sweep_read.json`，读取时间 2026-12-11T17:00:28Z）与重算对账（`evidence/cue_deploy_fix_task1_post_sweep.json`）：parent `865c7cfa…` status=succeeded、completed_at 2026-12-11T16:56:24.895208+00:00；child `6f845f82…` succeeded，dispatch 1 completed、turn 1 delivered 未新增；manual_run_calls 仍为空。计数区分：扫除时 succeeded 17→20 = Task1 parent +1 与 2 个历史滞留 parent +2；Task1 本身 parent+child succeeded 合计 +2，与预期一致。首次停批记录保留在原 ledger 未抹去。终局基线 `evidence/cue_deploy_fix_baseline_final.json`：tasks 28/dispatches 12/turns 18/delivered 9/succeeded 22/unknown 0/in_flight 0/alembic 005，health/ready 200，Cue healthy rev6。manifest/hashcheck 已同步重算。
