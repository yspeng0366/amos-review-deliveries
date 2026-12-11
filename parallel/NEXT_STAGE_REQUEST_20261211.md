# AMOS 下一阶段任务书请求（2026-12-11）

叠号任务书 P0/P1/P2 已全部 PASS，请给出下一阶段任务书。

## 已 PASS 清单（均为限定范围、非生产）

- 零费用正式通道 E2E：final5 verdict PASS（`d0973ca`）——交付仓+极简指针+云电脑常驻浏览器回路正式验收（发现→提交→回写→读回 committed、防重、断网恢复）。
- P1 叠号两项机制（Mock/离线）：上下文指纹去重 + 额度/冷却感知选号，Rev6 PASS（`d1d3be4`），全套 401 passed。
- P2 有界 parallel/review 编排（Mock/离线）：Rev2 PASS（`29a1149`），全套 494 passed/248 subtests。
- PG 当前版本补跑 PASS（限定）：隔离 PG 16.2 矩阵 27 passed + 集成链 PG 版 2 passed。
- 多副本共享后端 PASS 并已合并实现 master（`8c20d61`）：PG 共享 OAuth/限流/会话，双实例真 TCP 实测。
- 全套回归 Rev3 PASS：450 passed/1 skipped，FRR-R1-1 关闭。
- Cue 前置核查 PASS（限定）：Adapter 全接口、本地/mock 全链 130 passed/1 skipped，注入脚本复审 PASS；Cue 仍 unverified。
- 平台连通：我方协议面 PASS，平台原生 MCP BLOCKED_BY_PLAN_FREE（套餐不升级，已移出关键路径）。
- CI 核验替代路径 PASS（限定，REPORTED SUCCESS 边界不变）；小豆/Today/Hark 官方口径复核 PASS（限定），叠号审计确认小豆/Hark 有非官方协议路径、暂不开实验车道。

## 边界（不变）

- Muse 唯一中枢，GPT 主导方案/验收，Muse 执行；套餐不升级、零费用路线。
- 不改生产、不部署生产、不注入 Manus Key：Cue 注入与生产接线两项等用户明确点头，下一阶段任务书不得包含这两项的授权。
- Mock 先行、不接真实账号（除非任务书明确且在既有授权内）。

## 请求

请在 verdict 文件正文中给出下一阶段任务书（分阶段、每阶段验收判据、先后顺序），并另写一份 `REVIEWS/NEXT_STAGE_TASKBOOK_20261211.md` 存任务书全文（可在同一次结果提交内一并提交）。verdict 用 PASS 表示任务书已给出；如认为应先停在当前状态等用户点头，verdict 用 BLOCKED 并在 next_action 说明。
