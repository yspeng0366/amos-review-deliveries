# Stage 4 — 预生产加固总验收与决策包（2026-12-11）

**授权**：用户 2026-12-11 22:26:28 Asia/Shanghai（China Standard Time, UTC+8；本文 CST 指中国标准时间，非北美 CST UTC−6）授权进 Stage 4，即 2026-12-11T14:26:28Z。时序：授权 14:26:28Z → 回归 14:26:57Z → hashcheck 14:28:07Z → 交付 commit 14:28:10Z → inbox 14:28:24Z，授权在先。**边界**：只做决策包；不部署生产、不接线、不注入、不改生产。生产接线/部署/其他 agent 仍未授权，须用户另行明确点头并制定独立任务书。

**冻结 candidate commit**：`f0a6fc576d544e3cc8bf596ab0fee6735e45c70c`（Stage3 r1 PASS verdict + inbox 回写后 HEAD）。本包交付 commit 在其上新增本报告与证据，不改 candidate 代码。

## 1. 完整回归（candidate 冻结快照实跑）

- 方法：`git archive f0a6fc5` 解到临时目录，用实现仓 venv 解释器（Python 3.12.3 / pytest 9.2.0，仅作测试运行器）跑 watcher/tests + channel/tests + validate_pointer 四文件。
- 结果：**305 passed, 137 subtests passed, EXIT=0**（交付方实跑，原始输出 `evidence/stage4_regression.txt`，含日期/candidate/命令/EXIT 绑定）。
- 已知 caveat：`test_concurrent_first_upgrade_no_race` 历史 1 次 `database is locked` 并发 flake（Stage3 报告已披露，单跑 3 次 OK）；本轮全套未复现。列入风险登记 R-1，不掩盖。

## 2. 验收矩阵（Stage 0–3 + Cue）

| 阶段 | 交付 SHA | Verdict | 验收范围（限定） | 限制/未验 |
|---|---|---|---|---|
| Stage 0 证据基线 Rev5 | `6394702f77b598fa72102ec26644ffd647c9bd80` | PASS（`REVIEWS/stage0-evidence-baseline-rev5-20261211-r1-…md`） | 12 项 claim→evidence 台账、40 commit inventory、manifest 62/62 | CI UNVERIFIED、平台原生 BLOCKED_BY_PLAN_FREE 保留 |
| Stage 1 离线契约 Rev7 | `083ff11ba2d020392b2ce052a9903308627e8d1b` | PASS（`REVIEWS/stage1-offline-contract-rev7-20261211-r1-…md`） | P1+P2 既有接口集成、fake adapter 零网络、schema 迁移/回滚；combined 601 passed/276 subtests | Mock/offline only；restart-idempotency 不持久已钉住 |
| Stage 2 PG/多实例 r4 | `932e2de65c0d99dfd508ae4b24bd47dcea42cd7a`（源码快照 `8eb0c9f7…`） | PASS（`REVIEWS/stage2-pg-multi-instance-20261211-r4-…md`） | 隔离 PG 16.2 矩阵 27+集成 2、双实例真 TCP 17、68/68 哈希核验、teardown 已证 | 隔离/合成身份；非生产 endpoint |
| Stage 3 故障演练 r1 | `2011b6f2024d13e84a1eb7e85db191b3c227c9fe` | PASS（`REVIEWS/stage3-zero-cost-fault-drill-20261211-r1-…md`） | 七项确定性演练 23 passed、回归 305 passed、旧轮次 replay 真缺陷修复 | 离线 fake 源；真 SIGKILL/真断网/UI 实景未声称 |
| Cue 真实闭环 Rev14 | `67986e7fe22a0e34ddf4f8826f5427fe48332537` | PASS（`REVIEWS/cue-real-closed-loop-rev14-20261211-r1-…md`） | 单账号 L1–L3：注入/绑定/marker 真实派发/回收/恰好一次，registry healthy submit_verified，manifest 17/17 | L4/L5、Gateway E2E 未验收；补丁追认保留 |
| 零费用正式通道 E2E final5 | 见 Stage0 台账 claim #9 | PASS（限定 final2+final3） | 交付仓+极简指针+云电脑常驻浏览器：发现→提交→回写→读回、防重、断网恢复 | 平台原生 MCP 不在内 |

**阶段门结论**：Stage 0–3 每阶段均有证据 PASS（限定范围如上），已测试范围内无未解决 P0/P1 正确性缺陷（R-1 flake 为稳定性 caveat，非正确性阻断）。据任务书判据，可标注 **pre-production hardening accepted（限定上述范围）**；该状态**不等于生产授权**。

## 3. 剩余 PARTIAL / BLOCKED 清单

| 项 | 状态 | 责任/下一动作 |
|---|---|---|
| Cue L4/L5、Gateway E2E | PARTIAL 未验收 | 须独立任务书+用户授权后定义 L4/L5 判据再验 |
| 生产接线/部署 | 未授权 | 用户点头后按 §5 方案分步，每步独立验收 |
| 其他 agent（小豆/Today/Hark） | 官方 BLOCKED / 实验车道未开 | Today 等官方开放；Hark/小豆 GPT 裁决暂不开实验车道 |
| ChatGPT 平台原生 MCP | BLOCKED_BY_PLAN_FREE | 套餐不升级（用户定）；零费用正式通道替代已验收 |
| CI 独立核验 | UNVERIFIED（REPORTED SUCCESS 不升级） | token 无 workflow scope；替代路径已 PASS 限定 |
| restart-idempotency 持久化 | 已知限制 | Stage1 钉住；生产接线前评估是否补持久去重 |
| 真实故障注入（SIGKILL/真断网/UI 宕） | 未声称 | 可在预生产窗口做受控演练，另行授权 |

## 4. 非生产车道风险登记与 rollback/recovery

- **R-1 并发 flake**（database is locked）：影响 watcher 并发首升测试稳定性；缓解：单跑复核+全套门；生产前建议给该路径加 busy_timeout/重试并补压力测试。
- **R-2 通道单点**：云电脑常驻 Chrome + 单 ChatGPT 对话，上下文满需接续（已有 operator-reset 机制与 verdict 年龄巡检）；手机浏览器兜底。恢复：接续新对话带摘要补发未回指针，run identity 不变防重复。
- **R-3 指针/回执身份错位**：已由 validate_pointer 身份绑定+旧轮次单调 SKIP_REPLAY+畸形 receipt 终局 mismatch 防护（Stage3 演练覆盖）。
- **R-4 证据滞后循环**：final2–final5 已打破；固定 SHA+manifest+log binding 为常态，禁止移动分支替代。
- **Rollback（非生产车道）**：交付仓只增不改历史，坏交付以新 Rev 取代不回滚仓；watcher/runner 代码回滚到上一 PASS candidate 并重跑回归 305 门；状态 DB 备份后恢复，discovery ledger 保留防 replay。
- **Recovery**：runner 重启/断网/超时均 pending_retry 不推断成功（Stage3 演练 1/2/5/7 覆盖），恢复后精确 identity commit 一次。

## 5. 生产接线方案（决策用，未授权执行）

前置：用户明确授权 + 独立任务书 + GPT 复审每步。建议分步、每步可回滚：

1. **冻结与备份**：生产六容器现状快照（.env 指纹、registry 读回、DB 备份、补丁清单 Rev14 追认版），回滚点先行。
2. **影子接线**：新代码以只读/影子模式接生产 DB 副本，跑全套回归+Stage2 矩阵对生产 schema 的兼容核验，不写生产。
3. **单 agent 灰度**：仅 Cue（已 L1–L3 PASS）走正式 coordinator 派发真实任务（非 marker），限额+人工确认首批，恰好一次对账沿用分页游标链证据法。
4. **扩围决策**：L4/L5 判据、Gateway E2E、其他 agent 逐个独立授权验收，不打包。
5. **回滚**：任一步异常切回备份快照+旧镜像，registry 状态以 DB 备份为准，钥匙不轮换除非泄露（吊销 `amos-vps` 会断 Cue，须先备新钥匙走 secret-injection 技能流程）。

风险：生产 schema 与隔离验证差异、真实负载并发（R-1）、provider 限流/计费（credits 监控）、单点通道（R-2）。每步验收证据沿用固定 SHA+manifest+verdict 模式。

## 6. 剩余外部依赖与零费用替代

- ChatGPT 原生 MCP（付费套餐）→ 零费用正式通道（已验收）替代，维持。
- CI 独立核验（workflow scope）→ 本地固定 SHA 复跑+manifest 核验替代，维持 UNVERIFIED 标注不升级。
- Today/Hark/小豆官方开放 → 无替代，等待；不走非官方实验车道（GPT 裁决）。
- 临时隧道（cloudflared/localhost.run 不稳）→ 自有域名稳定通道（用户提议，secret-injection 技能已记），下次注入类活前落地。

## 7. 决策选项（请 GPT 复审本包，用户拍板后续）

- A：接受 pre-production hardening accepted（限定范围），生产接线另行授权时按 §5 执行。
- B：先补 L4/L5/Gateway 判据与验收，再谈生产接线。
- C：维持现状（Cue 已落地、通道常态运行），不推进生产接线。

本包不预设选择；verdict 只评本决策包证据与范围准确性，不构成生产授权。
