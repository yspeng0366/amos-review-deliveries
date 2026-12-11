# AMOS 下一步任务书：叠号机制选择性吸收与正式通道收口

- 基于复审：`REVIEWS/DIEHAO_AMOS_ARCHITECTURE_REVIEW_20261211.md`
- 复审 commit：`541582fcdbd18afcd2038be2287b74c441f4bdc0`
- 叠号参考版本：`ldjx7/multi-agent-account-manager@cd2d41165c2dd83b6fcb87db03d0a1d5c0167174`（v0.7.0）
- AMOS 交付基线：`yspeng0366/amos-review-deliveries@3c333c05416ac9e12e361b3c0526ad3d830c51ae`
- 目标：不引入新费用、不引入叠号运行时依赖，先完成 AMOS 正式通道可靠性，再吸收三项低耦合编排机制。
- 状态：**READY — 非生产任务可推进；Cue 注入和生产接线仍独立等待授权。**

## 0. 冻结决策

1. Muse 仍是 AMOS 唯一控制中枢；GPT 负责方案、分析、审查与验收主导。多 Agent 是受控执行/评审成员，不创建第二套控制平面。
2. 不 fork 或部署叠号作为 AMOS 依赖。优先借鉴设计，不复制私有协议实现。
3. 不将叠号 v0.7.0 的 Hark、Cue、Doubao、小豆、Dot 私有协议端点、伪装客户端标识或非公开鉴权移植进 AMOS 正式链。
4. Cue RPC 只保留为技术情报；Cue 正式验收仍以已批准的正式 Manus API 契约为准。真实 Key 注入需用户另行明确授权。
5. 小豆/Hark 非官方协议实验车道暂不开。若未来重新提议，必须单独给出收益、条款审查、账号/凭据隔离、非生产范围和退出条件。
6. 不把主号导入叠号；不把叠号的 `accounts.json`、同步配置、代理配置或更新链作为 AMOS 凭据/基础设施。
7. 零新增费用：不启用付费 API、套餐升级、新托管服务或付费自动化。不能在免费额度内完成时，缩小范围并报告。
8. 生产 Hub/VPS 接线、生产数据/凭据/流量仍未授权；所有任务限定代码审查、文档、Mock、离线测试和隔离非生产验证。

## 1. P0 — 先修当前正式通道 E2E 阻塞（最高优先级）

不要先做新 Agent 功能。先关闭上一轮固定 SHA 复审指出的 F1–F3；F4 同步补齐分类和运维状态。

### 1.1 F1：Watcher dispatch crash recovery / recoverable outbox

**问题：** discovery ledger 在 runner claim 前先写入 dispatched/dispatching；之后 unconditional seen-key skip。Watcher 若在 ledger commit 后、runner claim 前崩溃，任务可能永久丢失。spawn failure、timeout 也可能被当成已消费。

**实现要求：**
- discovery 状态改为可恢复状态机，例如 `queued → dispatching → runner_claimed → terminal`，并记录 lease/时间/attempt/last_error。
- 重启时与 runner persistent ledger 对账；对不确定状态使用同一 immutable task key/run identity 安全重派，重复 UI 副作用必须由 runner 持久幂等层阻止。
- 明确区分 pre-claim retryable、submission_unknown、submitted/replied/done terminal；任何可能已触发 UI 发送的状态不得盲目重发。
- watcher 退出、子进程 spawn 错误、超时、runner 未 claim、runner 已 claim 后 watcher 崩溃均留下可诊断状态。

**必测：**
- discovery commit 后立即 kill watcher，重启后任务仍能推进；
- spawn failure 后安全重试；
- runner claim 前 timeout 后可恢复；
- runner claim 后 watcher 死亡，重启不会重复 UI send；
- 同 key 并发 poll 只产生一个有效 claim；
- submission_started / unknown 状态 fail-closed，不自动重新发送。

### 1.2 F2：Dispatch 前执行完整 pointer v1.1 validation

**问题：** selector `decide_action()` 不是完整 schema validator；短/非 hex SHA、缺字段、额外字段、非法 artifact refs、时间戳或凭据形状数据可能在正式校验前进入 dispatch 路径。

**实现要求：**
- 每次 fetch pointer 后，先执行权威完整 `validate_pointer()`，再执行独立 `decide_action()`，最后才能 dispatch。
- 原始文件大小限制必须在解析/派发前执行。
- validator import 缺失、加载失败、异常、schema 不匹配，一律 fail-closed；不得降级为仅 selector 检查。
- 固定 SHA 读取、路径 allowlist、未知字段策略、credential exclusion 与 schema 版本兼容规则保持一致。

**必测：**
- short/non-hex delivery SHA；
- missing required / extra unknown fields；
- artifact_refs 越权路径、绝对路径、路径穿越；
- malformed / timezone-naive timestamps；
- 超限 pointer；
- credential-shaped content；
- validator import/validation failure；
- 以上均不得启动 runner 或产生 UI side effect。

### 1.3 F3：Readback 和 committer 独立验证 submitted UI proof

**问题：** 当前 readback 可验证 review commit ancestry 和结果文件/header，却没有强制验证旧 pointer 的 submission 证明；committer 的 transition helper 不能替代完整 schema 验证。

**实现要求：**
- readback 和 committer 各自调用完整权威 v1.1 validator；不能依赖上游调用者已经校验。
- 对 `replied → committed` 强制：
  - `submission.phase == "submitted"`
  - `submission.attempt_id == run_id`
  - `submission.evidence.kind == "ui_confirmed"`
  - `submission.evidence.at` 是有效 UTC 时间戳
  - `submission.evidence.detail` 非空且有长度上限
  - attempt/status/schema_version 组合合法
- result artifact/header/commit ancestry 仍需验证，但不能替代 UI submission proof。
- validator 缺失、导入失败或 proof 不匹配时，不调用 committer、不更新为 committed。

**必测：**
- submission missing / malformed；
- attempt_id 与 run_id 不同；
- evidence kind 错误；
- invalid/non-UTC timestamp；
- 空 detail / 超长 detail；
- attempt/status/schema 不匹配；
- 每个负例都断言 committer 未被调用且 pointer 保持原状态。

### 1.4 F4：Runner outcome 分类、degraded 状态和恢复责任

**实现要求：**
- 对 done、safe duplicate、failed、lock_held、milestone_write_failed、timeout、submission_unknown 等结果建立显式分类。
- watcher heartbeat/poll result 能表达 degraded/failure，而不是仅记录 outcome 后继续报告 online。
- 每个失败类型明确 retryable、manual intervention 或 terminal，并记录 recovery owner/action。
- 与 F1 的状态机统一，不允许 failed dispatch 被永久 seen-key 消费。

**验收：**
- 各类 runner exit/result 均有单元测试；
- 失败可观测、可恢复；不发生不安全重发；
- 失败状态在日志和状态查询中可见。

### P0 完成定义

- F1–F4 对应测试全部通过，并提供测试命令、完整输出、exit code。
- 固定交付 commit；测试报告和 manifest 与该 commit 对应。
- 请求独立固定 SHA 复审。不得仅凭交付者声称测试通过标记关闭。
- 真实 UI E2E 仍需单独演练：resident watcher 自动发现、dispatch crash/restart、真实可见 UI send/reply、自动 readback/commit、同 pointer replay、短暂断网/恢复。未完成前仍标记 **E2E NOT ACCEPTED**。

## 2. P1 — 叠号机制迁移：上下文指纹去重

仅在 P0 代码修复和复审后开展。先盘点 AMOS 现有 prompt/context assembly，不假定需要重写。

**目标：** 避免每次向同一 Agent 重复发送完全相同的共享上下文，同时保证角色/技能/任务变化不会被误判为相同输入。

**实现要求：**
- 规范化共享上下文、角色、技能、任务摘要及版本元数据；生成稳定 fingerprint。
- fingerprint 按 task + agent identity + context revision 记录，不跨任务误复用。
- 内容未变时可引用已交付上下文，不重复发送；任何相关内容变化必须生成新 fingerprint 并发送增量/新快照。
- 对缺失历史、损坏状态、hash 不匹配采用安全全量发送，而不是猜测已同步。
- 不把敏感凭据放进 prompt、fingerprint 日志或审计记录。

**测试：**
- 相同输入得到相同 fingerprint；
- 改变 role / skills / context / task revision 会改变 fingerprint；
- 相同上下文重试不重复注入；
- 历史记录丢失时安全回退；
- 并发同 task/agent 不产生冲突状态。

## 3. P1 — 额度/冷却感知选号（先设计和 Mock）

**目标：** 为消耗型 Agent 提供可解释的选择策略，不把额度探测变成隐式风险操作。

**数据模型建议：**
- provider、account identity（非凭据）、remaining/quota unit、reset_at、cooldown_until、last_success_at、last_error_class、observed_at、source/confidence。
- 区分 known / unknown / stale quota；不能把缺失值解释为 unlimited。
- 同账号任务串行；跨账号并行有上限；已开始任务不迁移。
- 失败分类驱动冷却与候选剔除；unknown/ambiguous submission 不触发自动换号重发。
- 主号默认固定、不参与自动轮换；只对明确标记为 disposable/worker 的账号启用策略。
- 不新增私有协议额度抓取；先使用已有授权来源、公开 API 或人工录入的 Mock 数据。

**测试：**
- quota 过期、unknown、zero、reset 边界；
- cooldown 生效/到期；
- provider 错误分类；
- 主号固定不轮换；
- 同账号并发互斥；
- submission_unknown 不触发换号重发；
- 选择结果可解释、可审计。

## 4. P2 — 有界多 Agent 编排（只保留 AMOS 的单一控制面）

**目标：** 从叠号 parallel/review 模式吸收编排结构，但不复制 commander 权限模型或开放式 A2A 循环。

**建议模式：**
1. parallel：多个成员独立产出，统一带 task_id/run_id/input snapshot。
2. review：初稿 → 独立审查 → GPT 汇总，审查成员不能自行改写任务权限或验收标准。
3. bounded relay（可选）：最多固定 hop 数，检测重复参与者/循环，达到上限交回 GPT。
4. 最终结果由 GPT/Muse 既定流程收敛；不让 Agent 自行创建生产任务或提升权限。

**验收：**
- 并行上限、超时、取消、失败隔离；
- 同一成员同一会话串行；
- 输出包含成员身份、输入版本、run identity；
- 评审意见与最终裁决分离；
- relay hop/cycle 上限可测；
- 单个 Agent 失败不会伪装成全体成功。

## 5. P2 — Transport adapter 统一状态契约

先盘点现有 AMOS adapters，再定义接口，不立即增加 provider。

建议状态：
`not_started | submitted | response_observed | completed | failed | submission_unknown`

每个 adapter 返回：
- provider/account key（不含凭据）
- task_id/run_id
- transport kind（official_api / visible_ui / cli）
- submission evidence
- response evidence
- completion signal(s)
- error class / retryability
- observed timestamps

只允许已授权、公开或用户明确批准的通道。UI automation 必须可见、可审计；不使用隐藏 API、私有逆向协议或绕过登录/MFA/CAPTCHA 的方式。

## 6. 暂缓项

- 叠号私有协议 adapter（Hark/Cue/小豆/Dot/Muse）：不进入正式实现。
- 代理池、sing-box、全局前置代理桥：当前不是 E2E 阻塞，暂缓。
- Computer use、远程控制、微信/QQ 控制入口：权限面和维护成本过大，暂缓。
- 双向 MCP bridge：仅保留设计参考，不作为 ChatGPT Free 套餐门解决方案。
- 将叠号作为 AMOS UI 或账号中枢：不做。

## 7. 分阶段交付物

| 阶段 | 交付物 | 通过标准 |
|---|---|---|
| P0-A | watcher recoverable outbox + F1 测试 | crash/spawn/timeout/claim 窗口可恢复且不重复 UI send |
| P0-B | full pointer validation + F2 测试 | malformed pointer 一律不 dispatch |
| P0-C | readback/committer proof validation + F3 测试 | 无 UI proof 永不 committed |
| P0-D | outcome taxonomy + F4 测试 | failure/degraded 可见且有恢复策略 |
| P0-E | 固定 SHA 复审与运行时 E2E 证据 | 真实 watcher/UI/readback/replay/network recovery 均有证据 |
| P1-A | context fingerprint design + tests | 增量上下文正确、丢状态安全回退 |
| P1-B | quota-aware selection Mock | 主号固定、未知额度安全、选择可解释 |
| P2 | bounded orchestration + adapter contract | 单控制面、可追踪、有限并发与重试 |

## 8. 授权与边界

| 项目 | 当前状态 |
|---|---|
| 代码审查、文档、Mock、离线测试、非生产验证 | ALLOWED |
| 上下文指纹与额度选号的设计/Mock | ALLOWED |
| Cue 真实 Key 注入 / 真实 Provider 联通 | WAITING_USER_APPROVAL |
| 生产 Hub/VPS 接线、生产数据/凭据/流量 | WAITING_PRODUCTION_AUTHORIZATION |
| 主号导入叠号 / 主号凭据迁移 | NOT APPROVED |
| 叠号私有协议用于 AMOS 正式调度 | NOT APPROVED |
| 付费 API、套餐升级、新托管服务 | PROHIBITED BY $0 DECISION |

**执行原则：先收口当前正式通道，再迁移机制；每阶段独立交付、固定 SHA、测试证据和独立复审。任何一项未通过，不得用后续功能完成度掩盖 P0 未关闭。**
