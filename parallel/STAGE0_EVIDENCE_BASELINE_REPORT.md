# Stage 0 证据基线与范围冻结报告（2026-12-11）

状态：PARTIAL 基线冻结完成（claim→evidence 台账逐项对账）；未改代码、未改生产、未注入密钥、未部署。Cue 保持 unverified；本车道未注入密钥，注入事项不在本台账证据范围、须单独明确授权记录。整体仍 PARTIAL，非生产。

任务书：`REVIEWS/NEXT_STAGE_TASKBOOK_20261211.md` Stage 0（不改代码）。
基线：交付仓 HEAD `a18eab7883ca1fb721baf5d9197c8b4b8b76fbc5`，工作树干净（porcelain 0）；Python 3.12.3（系统与 impl venv 一致）。实现仓 amos-hub-impl 当前 HEAD `4b3a4e9`（泳道提交，非本台账验收对象；各 claim 绑定各自固定实现 SHA，见下）。

对账方法（本轮实做，非摘要推定）：①每项交付/复审 SHA 在交付仓 `git cat-file` 实查存在且主题吻合；②实现 SHA 在 amos-hub-impl 实查存在；③抽查 manifest 哈希（固定 SHA 处与 HEAD 处分别核）；④报告内测试数字与 evidence 原始输出路径核对。本轮未独立复跑历史测试套件（Stage 0 不改代码；复跑属 Stage 1/2），故「独立复跑」列一律标否，测试数字为交付方报告+原始输出在仓。

## Claim → Evidence 台账

| # | Claim | 交付 SHA | 复审 verdict | 实现 SHA | 证据路径 | 测试（交付方报告） | 环境 | 独立复跑 | 已接受范围 |
|---|---|---|---|---|---|---|---|---|---|
| 1 | PG 当前版补跑 PASS | 12fa767 | d3b910e PASS 限定 | 617368a | parallel/PG_RERUN_REPORT.md；evidence/pg_rerun_matrix.txt、pg_rerun_integration.txt；MANIFEST_PG_RERUN | 矩阵 27 passed + 集成链 PG 版 2 passed | PG 16.2（pgserver 0.1.4 隔离实例 127.0.0.1:54334） | 否 | PG 持久化当前版；lane 套件未在 PG 下重跑（已标注） |
| 2 | 平台协议面 PASS / 原生 BLOCKED_BY_PLAN_FREE | 04e77f4 | c2731f9 PASS 限定（CI 复审 6a467fd，见附录 A Rev3 补） | 7bfcdce | parallel/PLATFORM_CONNECTIVITY_REPORT.md；evidence/platform_connectivity_tests.txt | 真实 TCP 全链 1 passed；Gateway+集成回归 66 passed | 本地 ASGI/TCP；官方文档当日抓取 | 否 | 我方协议面；平台原生 MCP 卡套餐，非协议缺口；端点暴露未实测 |
| 3 | Cue 前置核查 PASS（unverified 不变） | 87873ad | 95c77e7 PASS 限定 | 617368a | parallel/CUE_READINESS_REPORT.md；evidence/cue_readiness_tests.txt；lane-d/ 两脚本哈希锁定 | 130 passed / 1 skipped（真实 Manus harness 双门控跳过） | 本地/mock；未调用真实 API | 否 | Adapter+注入脚本 Rev6 复审 PASS；真实闭环未验，注入等单独授权 |
| 4 | CI 核验替代路径 PASS 限定 | 261921c | PASS 限定 | 733effe（CI run 48720321263） | parallel/CI_VERIFICATION_REPORT.md；parallel/ci_verify.py | 437 passed / 1 skipped（REPORTED SUCCESS） | 私有仓 Actions 对复审方不可见 | 否（ci_verify 可一键复核哈希链） | 证据包支持的 REPORTED SUCCESS，不升级为独立核验 |
| 5 | 小豆/Today/Hark 接入复核（官方口径 BLOCKED） | 4816a49 | b226f2b PASS 限定 | 7bfcdce | parallel/AGENT_ACCESS_RECHECK_REPORT.md；evidence/agent_access_recheck_tests.txt | 16 passed | 官方文档/条款当日实读 | 否 | 官方口径无 API；小豆/Hark 非官方协议路径见 #11，实验车道未开 |
| 6 | 多副本共享后端 PASS+合并 | c9fcbd8→ae06705→b55462b | 3962d1a / 665ca1c PASS | 58b4778→分支 7c8f260→合并 8c20d61 | parallel/MULTI_REPLICA_REPORT.md；evidence/multi_replica_rev2_tests.txt（manifest 绑定件，Rev5 R4-2 更正）；MANIFEST_MULTI_REPLICA_REV2 | 双实例真 TCP 2→4 passed；Gateway 回归 66 passed | 隔离 PG 16.2（db=amos_h3_test） | 否 | 非生产接线；gateway_main 传 shared_backend、DSN 注入、LB、TTL 清理待授权 |
| 7 | 全套回归 Rev3 PASS（FRR-R1-1 关闭） | 23f930b | ac3da9e PASS | 766a598 | parallel/FULL_REGRESSION_RERUN_REPORT.md；evidence/full_regression_* | 450 passed / 1 skipped EXIT=0 | 隔离 PG 16.2；REDIS_URL 未设（已标注） | 否 | 本地全套；CI 独立核验仍 BLOCKED |
| 8 | 全局集成验证 PASS 限定 | 07121df | ff63986 PASS 限定 | 617368a | parallel/INTEGRATION_VALIDATION_REPORT.md | 端到端真链 35 passed | 本地 ASGI transport | 否 | 本地集成；整体 PARTIAL |
| 9 | 零费用正式通道 E2E PASS | 81564de（final5 聚合交付）；final2/final3 证据 cbc1da3 | d0973ca PASS（验收 final2+final3） | —（channel/watcher） | parallel/ZERO_COST_E2E_R3_EVIDENCE.md；evidence/ZERO_COST_E2E_FINAL2_RUNNER_RAW.json、ZERO_COST_E2E_FINAL2_READBACK_RAW.json、ZERO_COST_E2E_FINAL3_RUNNER_RAW.json、ZERO_COST_E2E_FINAL3_READBACK_RAW.json（精确溯源见 Revision 5） | final2+final3 完成轮 runner done+readback committed+replay 抑制 | 云电脑常驻 runner+本机 readback | 否 | 限定已完成轮次；不含生产就绪/Cue |
| 10 | P1 指纹去重+额度选号 PASS | 119d22d（Rev6） | d1d3be4 PASS | —（orchestration/） | parallel/P1_DIEHAO_MECHANISMS_REPORT.md；MANIFEST_P1_DIEHAO_REV6 | orchestration 120 passed；全套 401 passed/1 skipped | Mock/离线 | 否 | Mock 范围；真实账号未接 |
| 11 | 叠号审计 PASS 限定 | 3c333c0 | 541582f PASS 限定 | —（只读静态审计 v0.7.0 cd2d411） | parallel/DIEHAO_AUDIT_REPORT.md；MANIFEST_DIEHAO_AUDIT | 356 文件静态审计，未运行二进制 | 只读 | 否 | 参考价值；不整套并入；Hark/小豆非官方路径暂不开 |
| 12 | P2 有界编排 PASS | 7516162（Rev2） | 29a1149 PASS | —（orchestration/） | parallel/P2_BOUNDED_ORCHESTRATION_REPORT.md；evidence/p2_rev2_tests.txt；MANIFEST_P2_BOUNDED_REV2 | 494 passed / 248 subtests EXIT=0 | Mock/离线 | 否 | Mock 范围；生产/真实账号/Cue 另行授权 |

## 对账发现（如实标注）

1. **Manifest HEAD 漂移（固定 SHA 处吻合）**：`MANIFEST_PG_RERUN` 中 `impl-snapshot/app/db.py`、`MANIFEST_MULTI_REPLICA_REV2` 中 `parallel/MULTI_REPLICA_REPORT.md` 在当前 HEAD 哈希不符，系后续轮次编辑同一文件所致；实测在各自交付 SHA（12fa767 / ae06705）处 `git show` 哈希与 manifest 逐字吻合。结论：证据绑定固定 SHA 有效，HEAD 工作树不可直接 `sha256sum -c` 全绿，复审须按固定 SHA 取件。
2. **CI 独立核验 UNVERIFIED**：CI run 48720321263 为私有仓，复审方不可见；维持 REPORTED SUCCESS，不推定独立 PASS。C-2 workflow 补丁 BLOCKED（token 无 workflow scope）。
3. **平台原生 MCP BLOCKED_BY_PLAN_FREE**：套餐门，非证据缺口；零费用通道为正式替代（#9）。
4. **Cue 真实闭环 UNVERIFIED**：130 passed 全为本地/mock，真实响应字段/cancel/continue/artifacts/SIGKILL 恢复未验；注入须单独明确授权记录，本台账不预判结果。
5. **实现仓 HEAD 已前进**：amos-hub-impl 现 HEAD 4b3a4e9 含台账外泳道提交；各 claim 只对表内固定实现 SHA 有效，不外推到当前 HEAD。
6. 本轮抽查 manifest 全绿项：CUE_READINESS、P2_BOUNDED_REV2、CI_VERIFICATION 在 HEAD 处 `sha256sum -c` 全 OK。

## 范围冻结

- 已接受范围以台账「已接受范围」列为准，不扩大解释；PASS 均为限定范围、非生产。
- Stage 1 基线分类：#10/#12 为 Mock/offline 实现基线；#9 为限定运营通道 E2E 证据（常驻 runner+readback，非 Mock）；#11 为只读静态审计参考材料；PG/共享后端（#1/#6）证据已绑定不可变 SHA+manifest，Stage 2 复现时按固定 SHA 取件。
- 边界：未改生产、未注入密钥（本车道）、未部署、未接真实账号。

## 附录 A：全 SHA 与仓库映射（Rev2，F2/F5）

| 角色 | 仓库 | 全 SHA | commit subject |
|---|---|---|---|
| PG delivery | amos-review-deliveries | `12fa767674c51c8eecbc2573c0e1346288072d06` | PG rerun on current impl 617368a: matrix 27 passed + integration chain PG 2 passed (PG 16.2 isolated) |
| PG review | amos-review-deliveries | `d3b910e5523059fa461749c4e645ee5ab12eb054` | Review PG current-version rerun evidence: PASS limited scope |
| platform delivery | amos-review-deliveries | `04e77f4a84b672391839d87c50db3c44e170f904` | Platform connectivity: gateway protocol face PASS (real-TCP 1+66 passed), native BLOCKED_BY_PLAN_FREE, impl 7bfcdce |
| cue delivery | amos-review-deliveries | `87873ada98d065ddac914bdc442832e1e88eeca4` | Cue readiness pre-injection check: adapter 130 passed mock/local, inject script Rev6 PASS hash-locked, L1-L5 criteria (non-prod, no key, no real API) |
| cue review | amos-review-deliveries | `95c77e7195fb4af773bf08bb5e092ea49c49b2a5` | Review Cue readiness pre-injection report 87873ad |
| ci delivery | amos-review-deliveries | `261921c6a025f99374624ebe0736bbb4ba7d44d2` | CI verification alternative: one-command evidence verifier + hash chain (REPORTED SUCCESS boundary kept) |
| agent-access delivery | amos-review-deliveries | `4816a496eaf0d2dcefee41d7a2aa7b1d5834707f` | Agent access recheck: Xiaodou/Today/Hark still BLOCKED, no official inbound API (read-only, impl 7bfcdce) |
| agent-access review | amos-review-deliveries | `b226f2b8b3825036d4f7b82f8db79bf26ef583ad` | Review Xiaodou Today Hark access recheck: PASS limited scope |
| multi-replica delivery | amos-review-deliveries | `c9fcbd84965cbb8dbe49348a670cc686efcd15e3` | Multi-replica shared backend: PG OAuth/limiter/session, two-replica proof 2 passed + 66 regression (non-prod, impl 58b4778) |
| multi-replica rev2 | amos-review-deliveries | `ae06705a708205bd0ebdc015383f489f54429372` | Multi-replica Rev2: namespace capacity gate closes MR-R1-1, PG race tests 4 passed + 66 regression (non-prod, impl 7c8f260) |
| multi-replica rev2 review | amos-review-deliveries | `3962d1aa022be41ef55f45c0a36aad7bbdb62d98` | Review multi-replica Rev2: PASS limited scope, close namespace capacity race |
| multi-replica merge record | amos-review-deliveries | `b55462b20540a4c0557b85a4bbcc47f3c306df6e` | Multi-replica merge record: branch 7c8f260 merged to impl master 8c20d61, post-merge 4+66 passed (non-prod, production wiring pending) |
| multi-replica merge review | amos-review-deliveries | `665ca1c295eb23efd45521244134d4938de1ad39` | Review multi-replica merge record b55462b |
| full-regression rev3 | amos-review-deliveries | `23f930bfb79d943f59264de5ae69314b8ad381eb` | Full regression rerun Rev3: middleware-layer OperationalError->503, ASGI regression + real-engine WAL tests, pressure 16/16, full suite 450 passed/1 skipped EXIT=0 (impl 766a598, non-prod) |
| full-regression review | amos-review-deliveries | `ac3da9e09e27753b30178556458ec281068e519c` | Review full regression rerun Rev3 23f930b: close FRR-R1-1 |
| integration delivery | amos-review-deliveries | `07121df9e81a87d4991aecf7859e85aca46ac270` | Integration validation: gateway->hub->artifact e2e 35 passed, PG rerun BLOCKED noted (impl 617368a) |
| integration review | amos-review-deliveries | `ff63986cbcfcdc8541f9f5ba5268c165fb1d2dee` | Review global integration validation — PASS limited scope |
| e2e final5 delivery | amos-review-deliveries | `81564de2fb65e3555abb4a92e558e3dfc2f4d968` | docs(zero-cost-e2e final5): final3 readback recovered committed + detail cap per verdict 68c9eea |
| e2e verdict | amos-review-deliveries | `d0973ca34ee2444e6a57474a283d464fea3d89a1` | review(zero-cost-e2e-final5-20261211): r1 PASS run run-zero-cost-e2e-final5-20261211-r1-1 |
| p1 rev6 delivery | amos-review-deliveries | `119d22d5e68d943fc35c6ef2f013dc6ce3535f27` | fix(orchestration): P1 Rev6 exact index set incl autoindexes (close 3b1e69b) |
| p1 verdict | amos-review-deliveries | `d1d3be459430a19eec3a6a2e43273dde99501615` | review: P1 diehao mechanisms Rev6 PASS |
| diehao delivery | amos-review-deliveries | `3c333c05416ac9e12e361b3c0526ad3d830c51ae` | Diehao audit: full source review of ldjx7/multi-agent-account-manager v0.7.0 (cd2d411) vs AMOS |
| diehao verdict | amos-review-deliveries | `541582fcdbd18afcd2038be2287b74c441f4bdc0` | review(diehao-amos): PASS scoped architecture assessment |
| p2 rev2 delivery | amos-review-deliveries | `7516162b8c097b0b5239955ec8e1eb3aaf93d4e8` | fix(p2): Rev2 bounded orchestration - no late starts after timeout, opinion identity validation, malformed findings isolation |
| p2 verdict | amos-review-deliveries | `29a1149fb738f7fe619bc2a6c769bfd54aeaef74` | review(p2-bounded-orchestration-rev2-20261211): r1 PASS run run-p2-bounded-orchestration-rev2-20261211-r1-1 |
| impl 617368a | amos-hub-impl | `617368a0d5fc0a0d89f5b97800ab65ddb3fc5031` | Integration validation: gateway->hub->artifact e2e chain + cancel/lease paths (non-prod) |
| impl 7bfcdce | amos-hub-impl | `7bfcdcec06a1019b0c8a8a4640d7587b064f3430` | Platform connectivity: tool descriptions/annotations + instructions, real-TCP wire test (non-prod) |
| impl multi branch | amos-hub-impl | `7c8f260964ed3631f66e39c2afe198a3e0afd3b2` | Multi-replica Rev2: namespace capacity gate for limiter max_keys (MR-R1-1) + PG race tests (non-prod) |
| impl multi merge | amos-hub-impl | `8c20d61f1079fec1aedc0ad06f0831174c7ca33e` | Merge multi-replica shared backend (Rev2 PASS 3962d1a, MR-R1-1 closed) into master (non-prod; production wiring pending authorization) |
| impl full-reg rev3 | amos-hub-impl | `766a598cc3c3027ad414552d191ba9decf5f680e` | FRR-R1-1 Rev3: UploadAuthMiddleware maps OperationalError to 503 database_unavailable (outer ASGI, FastAPI handler cannot catch); ASGI-layer regression test + real-engine WAL verification (non-prod) |
| impl ci | amos-hub-impl | `733effe449bd7824affab5eddb1bb1a82c2948ba` | R18-R1: strict server stage-timing assertions in 1s budget tests (Lane B pattern) |

## 附录 B：manifest 映射（Rev2，F4）

| Claim | manifest | 说明 |
|---|---|---|
| PG | evidence/MANIFEST_PG_RERUN.sha256 | 固定 SHA 处吻合，HEAD db.py 漂移（见正文） |
| 平台连通 | evidence/MANIFEST_PLATFORM_CONNECTIVITY.sha256 | 原始输出 evidence/platform_connectivity_tests.txt |
| Cue | evidence/MANIFEST_CUE_READINESS.sha256 | HEAD 全 OK |
| CI | evidence/MANIFEST_CI_VERIFICATION.sha256 | HEAD 全 OK；CI 本身 REPORTED SUCCESS |
| 三家复核 | evidence/MANIFEST_AGENT_ACCESS_RECHECK.sha256 | 原始输出 evidence/agent_access_recheck_tests.txt |
| 多副本 | evidence/MANIFEST_MULTI_REPLICA.sha256 / _REV2 / _MERGE | Rev2 固定 SHA 处吻合，HEAD 报告漂移 |
| 全套回归 | evidence/MANIFEST_FULL_REGRESSION_RERUN_REV3.sha256 | 原始输出 evidence/full_regression_* |
| 集成验证 | evidence/MANIFEST_INTEGRATION_VALIDATION.sha256 | — |
| 零费用 E2E | evidence/MANIFEST_ZERO_COST_E2E_FINAL2.sha256 + MANIFEST_ZERO_COST_E2E_FINAL3.sha256（固定 ref cbc1da3 校验 7/7，见 Revision 5）；final5 另有 MANIFEST_ZERO_COST_E2E_FINAL5.sha256 | final5 为聚合/文档交付，验收对象是 final2+final3 |
| P1 | evidence/MANIFEST_P1_DIEHAO_REV6.sha256 | — |
| 叠号审计 | evidence/MANIFEST_DIEHAO_AUDIT.sha256 | — |
| P2 | evidence/MANIFEST_P2_BOUNDED_REV2.sha256 | HEAD 全 OK |

Rev3 补：platform review | amos-review-deliveries | `c2731f91ec8747238a772fec525203888a66ed3f` | Review platform connectivity: PASS limited to real-TCP protocol surface

Rev3 补：ci review | amos-review-deliveries | `6a467fda01355b6d7ca7f463e60b580dbd5c3fa3` | Review CI verification alternative: PASS limited to offline evidence validation

Rev4 补：HEAD 漂移清单三项（PG impl-snapshot/app/db.py、平台 impl-snapshot/app/gateway.py、多副本 parallel/MULTI_REPLICA_REPORT.md）均为后续编辑所致；固定 ref 逐条 manifest 校验 62/62 OK（evidence/stage0_reconcile.txt），HEAD 检查仅作漂移诊断。

## Revision 5（关闭 Rev4 verdict 62e4c24 R4-1/R4-2/R4-3）

- **R4-1 提交清单实证**：`evidence/stage0_reconcile.txt` Rev5 节含本轮实跑的 40 条 commit inventory（台账全部交付/复审 SHA + 全部实现 SHA，含附录 A 遗漏的 impl `58b47789fbe34b536f812333fb79c63a50c20337` 与 final2/final3 证据/verdict 提交）：每条记录仓库（amos-review-deliveries 与 amos-hub-impl 分开）、确切命令 `git -C <checkout> log -1 --format=%H%x09%s <sha>^{commit}`、解析全 SHA、实测 subject、exit=0。40/40 解析成功。
- **R4-2 路径更正**：claim #6 证据路径改为 manifest 绑定件 `evidence/multi_replica_rev2_tests.txt`（固定 ref ae06705 校验见 reconcile check#35）。
- **R4-3 claim #9 精确溯源**（验收对象 = final2+final3 完成轮；final5 仅聚合/文档交付，不以 final2/final3 证明推定 final5 执行）：

| 轮次 | 精确证据路径 | 内容 sha256 | 证据提交（不可变） | verdict 提交 |
|---|---|---|---|---|
| final2 runner | evidence/ZERO_COST_E2E_FINAL2_RUNNER_RAW.json | e86fec78b9e5a988eda47a06ac73082e6965aa89cb41001ff96bf5237f536046 | cbc1da333f795efcf83c711f8f1928bf60bcfaea（首绑 7d34de225177015ca0df1fd6d48c30d774093af0，同哈希） | 0fa9089834880ede72f27e57bbe83369b46f6032 REVISE |
| final2 readback | evidence/ZERO_COST_E2E_FINAL2_READBACK_RAW.json | 4117fcc696de3c9882927deddbbe846ea66b97810f03542c9e50ad3a1374b9e0 | cbc1da333f795efcf83c711f8f1928bf60bcfaea | 同上 |
| final3 runner | evidence/ZERO_COST_E2E_FINAL3_RUNNER_RAW.json | 93fd2dd178df0f04518d747f57600537baaf3f127cb4f670c854f71a16762c14 | cbc1da333f795efcf83c711f8f1928bf60bcfaea（完成账本交付 c44fb68b678169539315d6b4e6c0da9001fd8284，同哈希） | c1151f5afe32ee89c8d63691739371099613780c REVISE |
| final3 readback | evidence/ZERO_COST_E2E_FINAL3_READBACK_RAW.json | 42663b6146cb610be30f2eda6412f8b8ab8cb4638681c0503856e90c3dc8ac28 | cbc1da333f795efcf83c711f8f1928bf60bcfaea（c44fb68 同哈希） | 同上 |
| 验收 | 上述四件 + replay 抑制记录（raw 内） | manifest MANIFEST_ZERO_COST_E2E_FINAL2/3.sha256 固定 ref cbc1da3 校验 7/7 OK（reconcile e2e-check#1–7） | final5 聚合交付 81564de2fb65e3555abb4a92e558e3dfc2f4d968 | d0973ca34ee2444e6a57474a283d464fea3d89a1 PASS（限定 final2+final3） |

边界不变：未改代码/生产、未注入密钥（本车道）、Cue unverified、CI REPORTED SUCCESS/UNVERIFIED、整体 PARTIAL 非生产。
