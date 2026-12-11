# Stage 0 证据基线与范围冻结报告（2026-12-11）

状态：PARTIAL 基线冻结完成（claim→evidence 台账逐项对账）；未改代码、未改生产、未注入密钥、未部署。Cue 注入用户已单独授权、由另一车道处理，本车道不碰。整体仍 PARTIAL，非生产。

任务书：`REVIEWS/NEXT_STAGE_TASKBOOK_20261211.md` Stage 0（不改代码）。
基线：交付仓 HEAD `a18eab7883ca1fb721baf5d9197c8b4b8b76fbc5`，工作树干净（porcelain 0）；Python 3.12.3（系统与 impl venv 一致）。实现仓 amos-hub-impl 当前 HEAD `4b3a4e9`（泳道提交，非本台账验收对象；各 claim 绑定各自固定实现 SHA，见下）。

对账方法（本轮实做，非摘要推定）：①每项交付/复审 SHA 在交付仓 `git cat-file` 实查存在且主题吻合；②实现 SHA 在 amos-hub-impl 实查存在；③抽查 manifest 哈希（固定 SHA 处与 HEAD 处分别核）；④报告内测试数字与 evidence 原始输出路径核对。本轮未独立复跑历史测试套件（Stage 0 不改代码；复跑属 Stage 1/2），故「独立复跑」列一律标否，测试数字为交付方报告+原始输出在仓。

## Claim → Evidence 台账

| # | Claim | 交付 SHA | 复审 verdict | 实现 SHA | 证据路径 | 测试（交付方报告） | 环境 | 独立复跑 | 已接受范围 |
|---|---|---|---|---|---|---|---|---|---|
| 1 | PG 当前版补跑 PASS | 12fa767 | d3b910e PASS 限定 | 617368a | parallel/PG_RERUN_REPORT.md；evidence/pg_rerun_matrix.txt、pg_rerun_integration.txt；MANIFEST_PG_RERUN | 矩阵 27 passed + 集成链 PG 版 2 passed | PG 16.2（pgserver 0.1.4 隔离实例 127.0.0.1:54334） | 否 | PG 持久化当前版；lane 套件未在 PG 下重跑（已标注） |
| 2 | 平台协议面 PASS / 原生 BLOCKED_BY_PLAN_FREE | 04e77f4 | 6a467fd 一带 PASS 限定 | 7bfcdce | parallel/PLATFORM_CONNECTIVITY_REPORT.md；evidence/platform_connectivity_tests.txt | 真实 TCP 全链 1 passed；Gateway+集成回归 66 passed | 本地 ASGI/TCP；官方文档当日抓取 | 否 | 我方协议面；平台原生 MCP 卡套餐，非协议缺口；端点暴露未实测 |
| 3 | Cue 前置核查 PASS（unverified 不变） | 87873ad | 95c77e7 PASS 限定 | 617368a | parallel/CUE_READINESS_REPORT.md；evidence/cue_readiness_tests.txt；lane-d/ 两脚本哈希锁定 | 130 passed / 1 skipped（真实 Manus harness 双门控跳过） | 本地/mock；未调用真实 API | 否 | Adapter+注入脚本 Rev6 复审 PASS；真实闭环未验，注入等单独授权 |
| 4 | CI 核验替代路径 PASS 限定 | 261921c | PASS 限定 | 733effe（CI run 48720321263） | parallel/CI_VERIFICATION_REPORT.md；parallel/ci_verify.py | 437 passed / 1 skipped（REPORTED SUCCESS） | 私有仓 Actions 对复审方不可见 | 否（ci_verify 可一键复核哈希链） | 证据包支持的 REPORTED SUCCESS，不升级为独立核验 |
| 5 | 小豆/Today/Hark 接入复核（官方口径 BLOCKED） | 4816a49 | b226f2b PASS 限定 | 7bfcdce | parallel/AGENT_ACCESS_RECHECK_REPORT.md；evidence/agent_access_recheck_tests.txt | 16 passed | 官方文档/条款当日实读 | 否 | 官方口径无 API；小豆/Hark 非官方协议路径见 #11，实验车道未开 |
| 6 | 多副本共享后端 PASS+合并 | c9fcbd8→ae06705→b55462b | 3962d1a / 665ca1c PASS | 58b4778→分支 7c8f260→合并 8c20d61 | parallel/MULTI_REPLICA_REPORT.md；evidence/multi_replica_tests.txt；MANIFEST_MULTI_REPLICA_REV2 | 双实例真 TCP 2→4 passed；Gateway 回归 66 passed | 隔离 PG 16.2（db=amos_h3_test） | 否 | 非生产接线；gateway_main 传 shared_backend、DSN 注入、LB、TTL 清理待授权 |
| 7 | 全套回归 Rev3 PASS（FRR-R1-1 关闭） | 23f930b | ac3da9e PASS | 766a598 | parallel/FULL_REGRESSION_RERUN_REPORT.md；evidence/full_regression_* | 450 passed / 1 skipped EXIT=0 | 隔离 PG 16.2；REDIS_URL 未设（已标注） | 否 | 本地全套；CI 独立核验仍 BLOCKED |
| 8 | 全局集成验证 PASS 限定 | 07121df | ff63986 PASS 限定 | 617368a | parallel/INTEGRATION_VALIDATION_REPORT.md | 端到端真链 35 passed | 本地 ASGI transport | 否 | 本地集成；整体 PARTIAL |
| 9 | 零费用正式通道 E2E PASS | 81564de（final5） | d0973ca PASS | —（channel/watcher） | parallel/ZERO_COST_E2E_REPORT.md、ZERO_COST_E2E_R3_EVIDENCE.md；evidence/ZERO_COST_E2E_FINAL*_RAW.json | final2+final3 完成轮 runner done+readback committed+replay 抑制 | 云电脑常驻 runner+本机 readback | 否 | 限定已完成轮次；不含生产就绪/Cue |
| 10 | P1 指纹去重+额度选号 PASS | 119d22d（Rev6） | d1d3be4 PASS | —（orchestration/） | parallel/P1_DIEHAO_MECHANISMS_REPORT.md；MANIFEST_P1_DIEHAO_REV6 | orchestration 120 passed；全套 401 passed/1 skipped | Mock/离线 | 否 | Mock 范围；真实账号未接 |
| 11 | 叠号审计 PASS 限定 | 3c333c0 | 541582f PASS 限定 | —（只读静态审计 v0.7.0 cd2d411） | parallel/DIEHAO_AUDIT_REPORT.md；MANIFEST_DIEHAO_AUDIT | 356 文件静态审计，未运行二进制 | 只读 | 否 | 参考价值；不整套并入；Hark/小豆非官方路径暂不开 |
| 12 | P2 有界编排 PASS | 7516162（Rev2） | 29a1149 PASS | —（orchestration/） | parallel/P2_BOUNDED_ORCHESTRATION_REPORT.md；evidence/p2_rev2_tests.txt；MANIFEST_P2_BOUNDED_REV2 | 494 passed / 248 subtests EXIT=0 | Mock/离线 | 否 | Mock 范围；生产/真实账号/Cue 另行授权 |

## 对账发现（如实标注）

1. **Manifest HEAD 漂移（固定 SHA 处吻合）**：`MANIFEST_PG_RERUN` 中 `impl-snapshot/app/db.py`、`MANIFEST_MULTI_REPLICA_REV2` 中 `parallel/MULTI_REPLICA_REPORT.md` 在当前 HEAD 哈希不符，系后续轮次编辑同一文件所致；实测在各自交付 SHA（12fa767 / ae06705）处 `git show` 哈希与 manifest 逐字吻合。结论：证据绑定固定 SHA 有效，HEAD 工作树不可直接 `sha256sum -c` 全绿，复审须按固定 SHA 取件。
2. **CI 独立核验 UNVERIFIED**：CI run 48720321263 为私有仓，复审方不可见；维持 REPORTED SUCCESS，不推定独立 PASS。C-2 workflow 补丁 BLOCKED（token 无 workflow scope）。
3. **平台原生 MCP BLOCKED_BY_PLAN_FREE**：套餐门，非证据缺口；零费用通道为正式替代（#9）。
4. **Cue 真实闭环 UNVERIFIED**：130 passed 全为本地/mock，真实响应字段/cancel/continue/artifacts/SIGKILL 恢复未验；注入已由用户单独授权、另一车道处理，本台账不预判结果。
5. **实现仓 HEAD 已前进**：amos-hub-impl 现 HEAD 4b3a4e9 含台账外泳道提交；各 claim 只对表内固定实现 SHA 有效，不外推到当前 HEAD。
6. 本轮抽查 manifest 全绿项：CUE_READINESS、P2_BOUNDED_REV2、CI_VERIFICATION 在 HEAD 处 `sha256sum -c` 全 OK。

## 范围冻结

- 已接受范围以台账「已接受范围」列为准，不扩大解释；PASS 均为限定范围、非生产。
- Stage 1 可基于 Mock/offline 基线（#9–#12）继续；PG/共享后端（#1/#6）证据已绑定不可变 SHA+manifest，Stage 2 复现时按固定 SHA 取件。
- 边界：未改生产、未注入密钥（本车道）、未部署、未接真实账号。
