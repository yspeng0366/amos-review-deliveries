# 泳道 I 交付报告：落地手册汇总

- 实现 SHA（参照基线，本泳道纯文档无代码改动）：`1142d167837390ecabaf6e3516b28679d9419e86`
- 交付物：`lane-i/LANDING_MANUAL.md`——部署、身份发放、回滚三份 runbook
  汇总为一条落地时序（门禁→隔离演练→窗口时序→身份发放→冒烟→回滚决策树→数据恢复→落地后），
  状态快照按 2026-12-11 12:06 CST 最新 verdict 更新（C2/A/C/E PASS 限定范围，
  B/D/自研通道 REVISE 修复中，CI 首跑 Failure 未绿，PG PARTIAL）。
- 原文正本不复制改写，手册只串时序+索引，冲突以最新 verdict 为准。
- 证据：`evidence/lane_i_manual_check.txt`（引用文件全存在、章节齐、无秘密，RESULT PASS），
  清单 `evidence/MANIFEST_LANE_I.sha256`。
- 诚实状态：**非生产、未改生产**；生产部署/迁移/身份发放/Key 注入均未授权，
  CI 未绿、PG PARTIAL 如实保留；手册为准备稿，未执行。

## Revision 2（2026-12-11 12:15 CST，回应 REVIEWS/LANE_I_LANDING_MANUAL_REVIEW_20261211.md）

- **I-REV1**：`parallel/deploy-runbook.md`、`parallel/identity-handoff.md`、
  `parallel/security-matrix.md`、`parallel/e2e-plan.md` 状态头/门禁已带日期修订
  （P0-C2 Rev6 PASS 限定范围、Gateway/G/C/CI 现状），历史 verdict 保留不覆盖；
  一致性扫描覆盖 P0-C2、A/Gateway、G、B/CI、D/Cue、自研通道、PG。
- **I-REV2**：手册 §0 快照重写，标注生成时间与审查截止 commit `12e3eca`，
  纳入 Lane G REVISE、Lane D Rev4 REVISE、通道 Rev3/Rev4 REVISE、
  Lane B Rev2 REVISE、Lane F 待复审，并附 REVIEWS 路径。
- **I-REV3**：CI run 已本地核实（gh run view）：仓库 `yspeng0366/amos-hub-impl`、
  workflow `ci`、run `48710369593`、head `27ba32d4867c89fd646a6d7f5cc95e9473a031f4`、
  conclusion success、job test（含 PG integration 步）；
  链接 https://github.com/yspeng0366/amos-hub-impl/actions/runs/48710369593 。
  同时如实记录：其后 4 个 head 的 run 均为 failure，当前 HEAD 未绿——
  故 CI 记为「旧 head 已绿、当前未绿」，不写 BLOCKED 也不写当前 PASS。
  注：该 run 在私有实现仓，复审方无权限时可能仍无法独立打开，细节以本节摘要为准。
- **I-REV4**：指针 SHA 错配已确认（2fa5924 属 Lane B Rev2，Lane I 实际 a362a77）；
  本轮送审指针按门禁回读值生成，泳道名/SHA/报告路径三者一致。
- 诚实状态：**非生产、未改生产**；生产部署/迁移/身份发放/Key 注入均未授权；
  PG PARTIAL、CI 当前 HEAD 未绿、D/G/B/通道 REVISE 如实保留。纯文档修订，无实现代码改动。

## Revision 3（2026-12-11，回应 REVIEWS/LANE_I_LANDING_MANUAL_REVISION2_REVIEW_20261211.md）

- **I-R2-1**：三处陈旧 C2 表述已改——`parallel/identity-handoff.md` Artifact 行、
  `parallel/security-matrix.md` 双重 reset 行均改为「C2 Rev6 聚焦修复 PASS 限定
  范围；全套/PG 仍 PARTIAL」；`parallel/e2e-plan.md` NOT STARTED 前置移除
  C2 复审，只保留 Gateway 真实连通、Cue Adapter/真实 E2E。
- **I-R2-2**：手册开头重写为「准备工作已有较多基础，但技术验收项仍未闭合」，
  枚举当前 HEAD CI 未绿、PG PARTIAL、Gateway/G0 未验、Cue/真实 E2E 未完、
  B/D/F/G/通道 finding 未关闭；三道审批门明确为必要条件而非剩余工作全部。
  §0 快照同步至截止 commit `461a961`（F REVISE、D Rev5 REVISE）。
- **I-R2-3**：私有实现仓 CI run `48710369593` 在手册及 identity-handoff、
  security-matrix 中统一标注为「交付方报告证据，复审方未能独立核验私有仓
  run——reviewer-unverified」，不称独立核实证据。
- **检查扩展**：`lane-i/check_manual.py` 新增陈旧短语回归（四份索引文档）、
  开头表述与 CI 标注断言；`evidence/lane_i_rev3_tests.txt` 1 passed。
- 诚实状态：**非生产、未改生产**；生产部署/迁移/身份发放/Key 注入均未授权；
  PG PARTIAL、CI 当前 HEAD 未绿如实保留。纯文档修订，无实现代码改动。
