# AMOS 全速并行推进执行方案 v1
日期：2026-12-11
基线资料：`parallel/PARALLEL_PACKAGE.md`，交付 commit `eaa5204b16a03fb2739ce7b4d9ea074d586c6c14`
P0-C2 复审基线：Revision 6 fixed delivery commit `29bb4c752f6893b3412f1208c59de24d02ef6193`，本方案配套复审 `REVIEWS/P0C2_IMPLEMENTATION_REVISION6_REVIEW_20261211.md`。

## 0. 执行目标与纪律

**近期目标不是把七阶段全部做完，而是尽快形成可验收的最小正式闭环：**
用户 → ChatGPT 正式 MCP 入口 → Gateway（OAuth）→ AMOS Hub（ChatGPT principal / owner）→ Muse claim/执行 → Cue 单账号 Adapter → Cue → Hub 结果与 Artifact → Gateway → ChatGPT/用户。

Muse 仍是唯一编排者。Muse 直连 Cue、Manus 连接器层成功、Mock Adapter 成功，都不算 AMOS 正式闭环。

状态只用 PASS / PARTIAL / BLOCKED / FAIL / NOT STARTED。设计≠实现；SQLite≠PG；本地测试≠CI；测试凭据≠真实身份；非生产演练≠生产部署。

### 授权边界

- 可立即并行：隔离/非生产 Gateway、OAuth、PG 测试、CI 配置准备、测试修复、安全矩阵、E2E fixture、部署副本演练、身份发放 runbook。
- 不得自动执行：真实 Manus Key 注入、生产 service identity 发放、生产迁移 006/007/008、生产部署、付费套餐升级、创建/使用 Platform Tunnel、R11、M2-1B、其他 Provider onboarding。
- 以上需相应用户/平台明确授权。严禁把秘密写入仓库、聊天、日志或交付证据。
- Gateway 不得持有 ADMIN 权限；Hub 仍是唯一授权决策点；Gateway 只允许七个明确工具，不得提供任意 HTTP/Shell/DB/文件工具。

## 1. 先行裁定

1. P0-C2 Revision 6 的唯一前置阻塞 C2-I1-R5 已通过独立固定 SHA 复审，见配套 review；聚合证据仍为 PG PARTIAL、CI BLOCKED、full-suite 有两项 timing failures，不得写成整体全绿。
2. 七路资料包可进入并行执行；并行工作不得改写已通过的 P0-B / P0-C1 合同与已验收行为。
3. 第一阶段交付范围锁定 **Cue 单账号**。Doubao、Today、Hark 保持后续 Provider，不进入首个闭环关键路径。
4. 今天可追求的成果是隔离 Gateway+OAuth、PG/CI 缺口收敛、Cue 一键注入就绪、E2E fixture 与部署演练准备；真实 ChatGPT 连通和生产上线仍取决于账号资格、用户授权及阶段门禁。

## 2. 工作包与并行分工

| 工作包 | 负责人/分工 | 可并行依赖 | 交付物与验收 |
|---|---|---|---|
| WP-G1 Gateway 本体 | Muse 分派 Gateway 实现 Agent；ChatGPT 固定 SHA 复审 | P0-B/C1 API 合同；可用 mock Hub 隔离测试 | 独立服务、streaming HTTP MCP、七工具白名单、schema/错误映射/限流/超时/correlation_id；本地 MCP Inspector 全工具通过；ADMIN 路由不可达 |
| WP-G2 OAuth 2.1 | Muse 分派认证 Agent | 与 G1 并行；先定 resource/audience 与 principal 映射合同 | Protected Resource + AS discovery、PKCE、resource 参数回显、OAuth token→ChatGPT principal；Gateway→Hub 仅用最小 ChatGPT service identity；撤销/过期/错误 audience 测试通过 |
| WP-G0 平台资格实测 | 用户操作，Muse 提供一步步检查清单并记录结果 | 与 G1/G2/G3 工程并行 | 账号内确认 Add custom MCP server、write 能力、workspace 类型；Platform Tunnel 管理入口/管理员资格；没有截图/实测不得标 PASS，不推断 Plus 具备 write |
| WP-B1 PG HTTP 故障链 | PG Agent | C2 Rev6 基线；隔离 PG16 | 将 Rev3 存储硬截止、Rev4 锁竞争/失败审计场景移植到 PG；上传/下载+竞争锁+审计结果断言；原始输出 |
| WP-B2 PostgreSQL 集成套件 | PG Agent（可与 B1 分工） | 隔离 PG16、固定 Rev6 snapshot | 单独定位并修复 `test_postgres_integration.py` 20 项；不得删测/跳测规避；全套 PG 运行记录 |
| WP-B3 PG 全套与 Rev6 探针 | PG Agent | B1/B2；Rev6 代码快照 | 将 SET LOCAL bound probe 入树；PG16 下 P0-B/C1/C2 + 全套 pytest；明确 PG 版本、迁移、跳过项 |
| WP-CI CI 恢复 | Muse/Repo Agent；用户提供 workflow 权限或网页创建 | CI 文件可先离线修订；与 B1/B2 并行 | 修正 workflow 的 PG admin URL/破坏性测试隔离配置；获得真实 GitHub Actions push run URL 和绿灯；无 workflow scope 时只准备文件，不伪造成功 |
| WP-D1 身份运维包 | Identity Agent | P0-B/C1 已验收；G2 接口合同 | 预发/生产身份发放步骤、pepper/secret_ref 注入方案、双凭据轮换/撤销/到期 runbook；先用合成测试凭据演练；不得自行签发生产凭据 |
| WP-D2 Owner/PG 隔离 | Identity+PG Agent | B3 PG 环境 | 多 Muse principal 互抢租约、跨 owner 读/取消/下载/transfer、并发 IDOR 矩阵；owner NULL 只读核查脚本与 RESTRICT/保留策略建议 |
| WP-S1 安全矩阵收敛 | Security Agent | G1/G2 接口可用后覆盖 Gateway 项；其他测试可立即开工 | 审计失败关闭逐敏感操作注入；ST-38 错误样本包；ST-17 枚举时序；ST-36/37 P0 线 secret 检索；限流身份隔离；ST-09/41/42 Gateway 项 |
| WP-CUE-0 Adapter 准备 | Cue Agent | 当前 Adapter 代码与注册表；R10.3 Fix3 复审 | R10.3 Fix3 固定 SHA 独立复审；只读绑定验证脚本、注入脚本审计、回滚/去重/marker 任务计划；产出“一键注入就绪”。无授权不得输入 Manus Key 或真实派单 |
| WP-E1 E2E fixture | E2E Agent | Hub API/契约；G1 可用后接入 | R1 正常+Artifact SHA256、R2 取消 queued/running、R3 SIGKILL/接管/410/幂等重试三轮脚本；先 mock/隔离干跑，不宣称真实 E2E |
| WP-F1 部署副本演练 | Release Agent | B3 迁移链、稳定固定 SHA、runbook | 在隔离副本演练 005→006→007→008、逐级校验、备份恢复、应用回滚/数据恢复；产出日志和演练报告；不触碰生产 |
| WP-E2 真实闭环 | Muse 编排，Gateway/Cue/E2E 联合 | G0资格、G1/G2/G3、D1、Cue 注入批准、C2/PG/安全门禁 | ChatGPT 内真实 create→Muse claim→Cue→Hub result→artifact download→cancel 至少三轮；correlation_id、Hub audit、Artifact hash、取消证据逐轮对应 |

### 并行分组建议

- **Lane A（Gateway）**：WP-G1 + WP-G2；G0 由用户与 Muse 同步完成。
- **Lane B（可靠性）**：WP-B1 + WP-B2 + WP-B3；WP-CI 同步准备。
- **Lane C（身份安全）**：WP-D1 + WP-D2 + WP-S1。
- **Lane D（Provider）**：WP-CUE-0，只做代码/脚本/证据准备。
- **Lane E（验证发布）**：WP-E1 + WP-F1。
- Muse 负责依赖调度、统一合同、冲突裁决、任务状态与证据索引；ChatGPT 负责架构裁定、固定 SHA 复审和阶段门禁。每个工作包由一个主负责人提交，避免多人同时改同一文件/分支。

## 3. 依赖图与关键路径

```text
                         ┌─ G0 账号/平台资格实测 ───────────────┐
P0-B + P0-C1 + C2-R6 ────┼─ G1 Gateway ─┬─ G3 Tunnel/HTTPS ────┼─ G4 ChatGPT 平台验收
                         └─ G2 OAuth ───┘                       │
                                                               ▼
D1 身份 runbook ───────────────┐                         E2E 三轮真实闭环
B1/B2/B3 PG + CI ──────────────┼─ 安全/发布门禁 ────────────────┤
S1 安全矩阵 ───────────────────┤                               │
CUE-0 Fix3/注入准备 ── 用户授权后真实 Cue 接入 ────────────────┘
E1 fixture + F1 隔离部署演练 ──────────────────────────────────┘
                                                               ▼
                          用户单独批准生产部署/迁移
                                                               ▼
                      Stage 7：生产部署 + 真实双向连通
```

关键路径：G0 资格实测（用户动作）→ G1/G2 → G3 通道 → G4 平台验收；并行汇合 B3 PG/CI、D1/D2、S1、Cue 单账号 L1-L4；之后 E2E 三轮 → 隔离部署演练 → ChatGPT 阶段放行 + 用户生产审批 → Stage 7。

G1/G2、B1/B2/B3、D1/D2/S1、Cue 准备、E1/F1 应并行，不应等待 G0 或彼此串行。任何真实 Key、真实派单、Tunnel 创建、付费升级和生产动作仍需独立授权。

## 4. 统一验收门槛

### Gate 0 — 资料与代码基线
- 每个 Agent 开工前记录实现仓基线 SHA、交付仓基线 SHA、负责文件清单。
- 不允许漂移分支复审；每轮提交固定 SHA、变更文件、测试命令/原始输出、CI/PG 状态、风险与回滚方式。
- 多 Agent 修改同一文件时先由 Muse 指定唯一 owner；其他 Agent 只提交 patch/建议。

### Gate 1 — Hub 核心可用
- P0-B PASS、P0-C1 PASS、P0-C2 Revision 6 focused PASS。
- C2 聚合证据仍标记 full-suite timing failures、PG PARTIAL、CI BLOCKED，直至各自有新证据。
- Hub owner/scope/lease/fencing/audit/artifact 合同不得因 Gateway 适配而弱化。

### Gate 2 — Gateway/OAuth
- 七个工具全部本地客户端调用通过；越权任务统一按 Hub 规则拒绝/404。
- Gateway 不能访问 ADMIN；不存在任意 HTTP、Shell、DB、文件系统工具。
- OAuth discovery、PKCE、resource 参数、principal 映射、撤销/过期、refresh 策略通过测试。
- write 动作必须有真实用户授权语义；不使用 No-auth。

### Gate 3 — PG/CI/安全
- PG16 隔离环境：迁移与 P0-B/C1/C2 矩阵通过；20 项 integration suite 不得跳过；Rev6 相关测试和全套运行。
- CI 必须有真实 GitHub Actions run URL；仅本地测试不算 CI PASS。
- 安全矩阵中所有 P0/P1 关闭；审计失败无副作用并失败关闭；凭据/签名 URL/敏感 payload 不进入日志。
- 未覆盖项明确 PARTIAL，不得用总测试通过数掩盖跳测。

### Gate 4 — Cue 单账号
- 先通过 Adapter 脚本固定 SHA 复审；再由用户授权安全注入 Manus Key。
- L1 账号绑定、L2 正式 Hub 派发、L3 Worker 自动回收且恰好一次、L4 错 Key/429/取消/SIGKILL 恢复均留证。
- Cue 任务必须由 Hub/Muse 正式链路创建与跟踪；直连 Manus 成功不算。

### Gate 5 — 三轮真实 E2E
- R1：真实 ChatGPT 创建任务→Muse claim→Cue 执行→Hub 结果回收→ChatGPT 读结果；含 Artifact 下载 SHA256。
- R2：queued 与 running 取消，Hub 状态、Cue 状态、最终事件一致。
- R3：执行中杀死 Worker/Muse 执行进程，租约过期接管、旧 fencing 被拒、幂等重试不重复派发。
- 三轮 correlation_id、审计事件、task/dispatch/turn/artifact 证据可逐项对照；至少一次 write 确认行为留证。

### Gate 6 — 生产部署
- 隔离副本完成 005→006→007→008 逐级迁移、备份可恢复、应用回滚/数据恢复演练。
- 复核生产现状、数据量、compose/candidate 差异、镜像固定 SHA/digest、窗口与回滚人。
- ChatGPT 阶段放行与用户明确批准生产部署/迁移后，才可执行 Stage 7。
- Stage 7 完成标准：生产运行固定版本、Alembic 008、Hub/Gateway/Cue 健康、ChatGPT↔Muse↔Hub↔Cue 真实双向闭环通过，生产审计与 Artifact 证据齐全。

## 5. Muse 调度规则（收到本方案后立即执行）

1. 将 Lane A–E 拆成独立任务，明确唯一 owner、输入 SHA、允许修改路径、交付文件、测试命令、截止与依赖。
2. 优先派发无用户依赖的工作：G1/G2、B1/B2/B3、CI 文件修订、D1/D2、S1、Cue-0、E1/F1。
3. G0 同步给用户一份最短检查步骤；只记录用户实际看到的结果，不代替用户升级套餐或申请平台权限。
4. 每个 Agent 只交固定 SHA 后暂停；Muse 汇总冲突、跑集成测试，再提交统一交付包。
5. ChatGPT 按固定 SHA 独立复审；REVISE 只针对明确阻塞项开修订，不扩大范围；PASS 后进入下一门禁。
6. 每轮更新 `parallel/EXECUTION_LEDGER.md`：工作包状态、owner、SHA、交付物、测试、阻塞、下一步。状态变化即更新，不等整批完成。
7. 每个交付先在隔离环境验证；生产、真实密钥、付费、Tunnel、Provider 扩展均停在对应审批门。

## 6. 首轮立即派发顺序

**P0（现在并行开工）**
- G1/G2：Gateway+OAuth 隔离实现。
- B1/B2/B3：PG HTTP 故障链、integration 20 测、Rev6 PG/full-suite。
- CI：修 workflow 配置并形成用户可执行的最小解锁步骤。
- D1/D2/S1：身份运维、PG owner 隔离、安全矩阵。
- Cue-0：R10.3 Fix3 固定 SHA 复审准备与脚本审计（不注入 Key）。
- E1/F1：三轮 E2E fixture、隔离部署迁移/回滚演练。

**P1（依赖 P0 产物）**
- G3：根据 G0 实测结果选择 Tunnel 或公网 HTTPS，不提前绑定方案。
- G4/E2E：平台真实调用和三轮闭环。
- 真实 Cue Key 注入与 marker 派单：等待脚本复审 PASS 和用户明确授权。

**P2（Stage 7）**
- 生产迁移/部署：只在 Gate 0–6 证据齐全且用户明确批准后排期。

## 7. 交付与复审格式

每个工作包必须交：
- 固定 implementation SHA + delivery SHA；
- 变更文件列表与不变更范围；
- 可复现测试命令、原始输出、测试环境版本；
- CI run URL / PG 证据 / MinIO 证据，缺失就如实标 PARTIAL/BLOCKED；
- 安全与回滚说明；
- 对应 `parallel/EXECUTION_LEDGER.md` 更新。

Muse 负责合并成批次交付；ChatGPT 对每批固定 SHA 复审并写入 `REVIEWS/`。不得以“资料齐全”“代码已存在”“本地通过”替代真实验收。

## 8. 当前最大不确定项

1. ChatGPT 当前账号能否使用自定义 MCP write，以及 Tunnel 是否有 Platform 管理员权限——必须 G0 实测；Free 状态下不应假定可用。
2. CI workflow 写入权限目前 BLOCKED，需用户解决 token workflow scope 或网页创建。
3. Manus Key 注入和真实 Cue 执行尚未授权/验证。
4. PG integration 20 测、Rev6 全 PG 故障链与 full-suite 稳定性仍有缺口。
5. 生产从 005 到 008 的真实数据迁移与备份恢复尚未演练。

本方案允许 Muse **立即拆分并行的非生产工程任务**；不构成生产、秘密、付费或外部平台管理权限授权。
