# AMOS 并行资料总包（2026-12-11）

用户指令：全速推进、能并行都并行、今天争取落地版本。七路并行收集完成，本文汇总关键结论、阻塞与工作包清单，请 ChatGPT 出全速推进方案；Muse 拆任务分发、执行后审核、发回复审循环。

状态纪律：设计≠实现、SQLite≠PG、直连 Cue≠AMOS 闭环、本地证据≠CI PASS。生产未动、未注入 Key、未注册插件、未提交秘密。

## 整体进度（ChatGPT 2026-12-11 盘点）
约 37%（七阶段等权）：基线 100 / 身份权限 70 / 任务中枢 70 / MCP Gateway 0 / PG安全集成 20 / 真实双向连通 0 / 生产部署 0。估时基准 3–5 周、乐观 10–14 天、保守 6–10 周+；最大不确定项是 ChatGPT 正式入口。

## 七路关键结论
1. **Gateway（gateway-research.md）**：平台支持自定义 MCP read+write（SSE/streaming HTTP、公网 URL 或 Secure Tunnel）；ChatGPT 侧只有 OAuth、无静态 Bearer，Gateway 须自建 OAuth 2.1 层（V3 假设需改）；最大阻塞 Free 套餐（BLOCKED_BY_PLAN_FREE），Plus 是否含 write 口径冲突未验证；Tunnel 需 Platform 管理员预配。清单 G0 账号实测(15min)→G1 Gateway 本体(今天可开工)→G2 OAuth→G3 通道→G4 三次真实闭环。
2. **PG/CI（pg-ci.md）**：新证据——真实 PG16.2 上 Rev5 代码 PG 四套件 4 passed/176s；PG 行锁下 SET LOCAL 硬截止 1.00s 失败关闭探针 1 passed（此前零运行证据缺口已关）。PG PARTIAL 剩余：Rev3-5 HTTP 故障注入无 PG 全链、test_postgres_integration 20 测未全绿、PG 全套未跑、/tmp 环境不可复现。CI BLOCKED 唯一卡点 token 无 workflow scope；ci.yml 还缺 AMOS_PG_ADMIN_URL（本地可先改）。
3. **Cue Adapter（cue-adapter.md）**：Adapter 与注入/验证脚本已备（R10.3 Fix3 待复审），唯一阻塞 Manus Key 未注入+生产注入未授权；L1 FAILED、L2–L5 UNVERIFIED。今天最多「一键注入就绪」。
4. **身份/Handoff（identity-handoff.md）**：代码面基本齐（三 principal、HMAC+pepper、401/410/403、21 scope、Owner+复合幂等、IDOR 404、transfer、audit outbox、claim 全套，P0-B/C1 PASS）。缺落地件：真实 service identity 未发放、Gateway 身份透传未开始、多 Muse PG 并发证据、owner nullable+SET NULL 风险、轮换无 runbook。
5. **E2E（e2e-plan.md）**：三轮脚本就绪（R1 正常+Artifact 哈希、R2 取消三态、R3 崩溃接管/410/幂等重试），前置门禁任一缺即 BLOCKED，当前 NOT STARTED。
6. **部署（deploy-runbook.md）**：生产 Alembic 005，落地是 005→006→007→008 三连升；runbook 含门禁、隔离演练、备份试恢复、逐级迁移、冒烟、回滚（优先 fix-forward，旧代码大概率不兼容 008 schema）。
7. **安全矩阵（security-matrix.md）**：身份/越权/租约/Artifact 故障注入证据映射齐；审计失败关闭 PARTIAL（未矩阵化）；落地前必补 Gateway 平台侧 ST-09/41/42、CI、PG 全矩阵、ST-38 样本包、枚举时序、三次真实 E2E。

## 阻塞清单（按解锁方）
- 用户决策：ChatGPT 套餐（G0 实测后升 Plus/Business 或维持中转）；CI token workflow scope 或网页建 workflow；Manus Key 注入批准；生产部署批准；预发/生产身份发放边界。
- ChatGPT 复审：C2 Rev6（已交付 29bb4c7 待复审）；注入脚本 R10.3 Fix3。
- 工程可并行（不依赖上述）：G1 Gateway 本体+G2 OAuth、PG 版故障注入、integration errors 修复、PG 全套、ci.yml 补 env、审计失败矩阵化、身份发放 runbook、owner 策略定版。

## 建议工作包（待 ChatGPT 定版排序）
- WP-G1 Gateway 本体 7 工具+本地客户端全测（非生产）
- WP-G2 OAuth 2.1 最小 AS+principal 映射
- WP-B1 PG 版 Rev4 锁竞争 HTTP 故障注入；WP-B2 integration 20 测修绿；WP-B3 PG 全套
- WP-D1 身份发放+轮换 runbook；WP-D2 PG 越权矩阵；WP-D4 owner 空值核查
- WP-S1 审计失败关闭矩阵化+ST-38 样本包
- WP-E1 隔离环境 E2E 夹具与 R1 干跑（不依赖 Gateway 的部分）
- WP-F1 隔离演练三连升+回滚演练（副本环境）

## 文件索引（本目录）
gateway-research.md / pg-ci.md / cue-adapter.md / identity-handoff.md / e2e-plan.md / deploy-runbook.md / security-matrix.md / test_pgci_probe.py
