# AMOS 零新增费用正式通道 — 决策确认与下一步任务书

日期：2026-12-11  
适用仓库：`yspeng0366/amos-review-deliveries`  
性质：用户定调后的正式路线决策与非生产执行任务书  
状态：**路线确认；分阶段推进；Cue 注入与生产接线保留授权门**

## 1. 决策记录

用户已明确选择不花钱路线。自本任务书起：

1. **正式主通道**：交付仓（GitHub）+ 极简指针（固定 SHA / task id / artifact refs）+ 常驻云电脑（可见 ChatGPT Web UI 会话）。
2. **平台原生 MCP / 套餐门控 Work 事件**：从关键路径移除。可作为未来可选增强，不作为当前交付、验收或排期前置条件。
3. **费用约束**：新增费用目标为 $0。不得启用付费 API、付费自动化、套餐升级或新托管服务；若发现现有免费额度不足，先缩小/调整方案并报告，不得自行消费。
4. **Cue**：保持未注入、未验收状态。只有用户明确点头后才做真实密钥注入和 Provider 联通验收；可先做不含密钥的配置检查、接口契约、Mock/离线测试。
5. **生产接线**：保持未授权、未执行。可做代码审查、非生产测试、部署方案和回滚预案；不得改生产配置、生产数据、生产凭据或启用生产流量。
6. **诚实状态**：GitHub 轮询成功不等于 ChatGPT 已被自动唤醒；浏览器打开网页不等于已登录；收到 WAKE_ACK 只证明对应 run 的 UI 响应，不自动证明常驻无人值守、断线恢复或生产级闭环。

## 2. 当前证据基线与边界

- 交付仓：`yspeng0366/amos-review-deliveries`，当前以 master 为交付与复审基准。
- 自研通道 Revision 5 已有独立复审 PASS，但仅限非生产实现与该轮两项修复；不代表生产验收。仍需分别处理 CI 证据、PostgreSQL/多主机验证、远端 anchor 权限与新鲜度、密钥治理，以及真实 ChatGPT 无人值守唤醒。
- TEMP-AUTO-03 已明确：外部事件不能直接唤醒当前 ChatGPT 会话；平台事件触发不再作为本路线依赖。
- TEMP-AUTO-04 的历史手机浏览器 WAKE_TEST 通过，只证明当时指定 UI 会话能响应测试消息；不能外推到云电脑常驻。
- TEMP-AUTO-05 的云浏览器实测记录为 `BLOCKED_LOGIN_REQUIRES_USER`：当时云浏览器未登录，未发送任务。必须将这条证据与手机浏览器成功记录分开。
- 最近的全套回归 Rev3：交付证据 450 passed / 1 skipped，FRR-R1-1 已复审 PASS；CI 与生产状态仍不能据此标成 PASS。
- Cue 未注入密钥；生产接线未获授权。

## 3. 正式通道定义

### 3.1 数据流

```
Muse / 任务生产者
  -> GitHub 交付仓写入不可变交付（task_id + delivery_sha + artifacts）
  -> 更新极简指针（当前待处理 task_id、固定 SHA、review_round、refs）
  -> 常驻云电脑 watcher 检出新指针并去重
  -> 指定 ChatGPT Web UI 会话收到任务并执行
  -> ChatGPT 通过交付仓写回 verdict / review_ref / next_action
  -> Muse 轮询指针/结果并确认消费
```

任何一段失败都必须留下可读状态；禁止用“已通知”“已打开页面”冒充任务已执行或已回写。

### 3.2 极简指针字段

最小字段建议固定为：
- `schema_version`
- `task_id`：全局唯一且不可变
- `delivery_sha`：完整 Git commit SHA，不接受浮动分支名作为审查对象
- `review_round`
- `artifact_refs[]`：仓库内相对路径或可验证的固定 URL
- `requested_at`
- `status`：`pending | claimed | submitted | replied | committed | failed`
- `run_id`：每次 UI 执行唯一
- `result_ref` / `review_commit_sha`
- `attempt`、`last_error`、`updated_at`

指针只做索引和状态，不复制大报告、不放任何凭据。任务内容以固定 SHA 对应文件为准。指针更新应原子提交；消费端必须记录已处理 task_id + delivery_sha + review_round，避免重复执行。

## 4. 下一步任务清单（Cue 注入与生产接线除外）

### P0 — 正式通道合同冻结（可立即做，非生产）

**目标**：让 Muse、Watcher、ChatGPT 对“任务是什么、读哪里、写哪里、何时算完成”只有一种解释。

工作项：
1. 冻结指针 JSON Schema 和示例，定义必填字段、长度/类型、状态迁移及兼容策略。
2. 冻结目录约定：`chatgpt-inbox/` 只放指针/任务入口；交付正文与证据放固定目录；`REVIEWS/` 存审查结果；定义结果回链格式。
3. 明确固定 SHA 校验、文件路径白名单、最大文件体积、超时和错误分类。
4. 定义 Muse 的消费确认：只在 review commit 已回读验证后标记 committed；不得因 watcher 领取就确认完成。
5. 把协议同步到 `channel/CHANNEL_PROTOCOL.md`，避免实现、旧协议和任务书三者漂移。

验收：Schema 正反例测试通过；同一 task 指针重放不产生第二次执行；错误状态和恢复动作有明确合同。

### P0 — 云电脑常驻执行器与登录初始化（可准备；登录由用户完成）

**目标**：让现有云电脑成为可监督、可恢复的 Web UI 执行端，而不是临时手动浏览器。

工作项：
1. 盘点现有云电脑的 OS、浏览器、自动化运行时、进程守护方式、磁盘空间、内存与网络；只记录非敏感环境事实。
2. 设计独立浏览器 profile 与最小权限运行账户；严禁读取/导出 cookie、token、密码或 local storage。
3. 实现/整理 watcher：轮询指针、固定 SHA 拉取、去重、运行锁、单任务串行、超时、状态回写、崩溃后恢复。
4. 通过可见 UI 操作提交任务并读取响应；不使用私有 API、隐藏接口或绕过登录/MFA/CAPTCHA。
5. 云电脑若未登录，停在 `LOGIN_REQUIRED`，由用户本人完成一次登录；不要在仓库或日志保存会话材料。
6. 加入心跳与运行状态：`online / idle / busy / login_required / degraded / offline`；掉线不得丢任务。

验收：用户不手动打开 ChatGPT 的前提下，常驻 watcher 能发现新指针；在用户已完成登录初始化后，向指定会话提交一次唯一 WAKE_TEST、捕获可见响应、回写 GitHub；同一 SHA 不重复发送；重启后状态可恢复。验收前状态标记为 `NOT YET VERIFIED`。

### P0 — 最小闭环联调（非生产、无真实副作用）

**目标**：验证仓库 → 云电脑 → ChatGPT UI → 仓库 → Muse 轮询的真实一圈。

测试分三步：
1. **静态链路**：Muse 写入测试指针，云电脑发现并校验 SHA，状态写为 claimed；不提交 ChatGPT 消息。
2. **UI 链路**：用唯一 run_id 发送无害 WAKE_TEST，要求固定格式响应；捕获会话 URL、提交/响应时间、响应文本摘要与状态，不记录账号凭据。
3. **回写链路**：将响应写入结果文件并提交 review commit；Muse 轮询到结果后校验 SHA 与 run_id，并确认 committed。

验收：三段分别有时间戳日志、固定 commit、去重证明；至少做一次 watcher 重启/断网恢复测试。失败时给出精确 blocker，不得将部分成功写成 E2E PASS。

### P1 — 自研通道可靠性补齐（本地/隔离环境）

基于现有 Rev5，不推倒重做，优先补：
1. **执行端持久幂等**：将测试用内存去重替换为独立进程/持久存储验证；覆盖“副作用已发生但响应丢失”、执行端重启、并发同 key。
2. **fencing 端到端**：验证旧 owner 在租约过期后不能提交状态或产生可重复副作用；执行端持久拒绝低 fencing。
3. **任务身份**：task_id 与 delivery_sha/review_round 共同定义不可变任务版本；同名文件替换不得被误判为旧任务。
4. **Git anchor**：读取前 fetch 最新远端 ref；验证单调递增；并发 push/non-fast-forward 有明确重试；确保 anchor 写入不会顺带推送任意本地提交。
5. **协议/schema**：补齐类型、长度、时间戳、nonce、签名格式验证；同步文档与测试。
6. **PostgreSQL**：用现有可用隔离环境补测；无可用环境则记录 BLOCKED，不引入付费数据库。
7. **CI**：检查免费 GitHub Actions 配额/工作流触发条件，修复仓库内可控的 workflow scope/config 问题；若权限或额度阻断，保留本地可复现测试证据，不宣称 CI PASS。

验收：每个子项独立 verdict；测试输出、固定 SHA、manifest 与复审引用齐全。exactly-once 只在真实执行端事务/原生幂等可证明的范围内声明。

### P1 — 交付与运行运维（零新增服务）

1. 为指针与交付建立简明状态看板文件：当前待处理、执行中、最近成功、最近失败、云电脑心跳。
2. 建立失败分类与重试规则：登录失效、UI 超时、页面结构变化、GitHub 写入失败、SHA 不匹配、重复任务、云电脑离线。
3. 为每个 run 保存最小审计记录：run_id、task_id、delivery_sha、时间戳、结果 commit、错误码；不保存个人会话内容或认证材料。
4. 定义人工恢复操作：重新登录、重启 watcher、重放同一 task、创建新 run_id；每种操作都要保证幂等。
5. 定义备份/恢复：交付仓是审计记录，云电脑本地状态可重建；不得让本地 SQLite/缓存成为唯一任务真相。

验收：模拟 watcher 崩溃、GitHub 暂时不可用、ChatGPT 登录失效和重复指针，均能恢复或进入明确人工处理状态。

### P2 — 文档、演练与验收包

1. 更新系统架构图，把 MCP/Work 标为 optional/future，不画进关键路径。
2. 更新集成盘点、交付门禁、验收计划与运行手册，所有状态以本任务书为准。
3. 制作一份一页式“新任务如何进入、如何审查、如何回写、如何恢复”的操作说明。
4. 完成一次从空闲状态到完成回写的演练，并一次故障恢复演练。
5. 形成零费用核对表：无新付费 API、无套餐升级、无新托管服务、无意外资源消费。

## 5. 明确冻结 / 不得越权事项

| 事项 | 当前状态 | 允许推进的范围 |
|---|---|---|
| Cue Provider | WAITING_USER_APPROVAL | 文档、接口、离线/Mock 测试；不得注入真实 Key 或发起真实 Provider 请求 |
| 生产 Hub / VPS 接线 | WAITING_PRODUCTION_AUTHORIZATION | 代码审查、非生产验证、部署/回滚方案；不得改生产配置、数据、密钥或流量 |
| 平台原生 MCP / Work 事件触发 | OPTIONAL / OUT OF CRITICAL PATH | 不作为阻塞项；不为此升级套餐或购买服务 |
| 付费 API / 新服务 | PROHIBITED BY $0 DECISION | 不启用、不试扣费 |
| 云电脑登录 | USER INITIALIZATION REQUIRED（若当前 profile 未登录） | 可准备 runner；认证步骤由用户在指定 profile 亲自完成 |
| 真实外部副作用 | NOT AUTHORIZED BY THIS TASK | 仅无害测试与隔离环境 |

## 6. 执行顺序与停点

推荐顺序：
1. P0 指针/目录/状态合同冻结；
2. P0 云电脑 watcher 与可见 UI runner 盘点、修整；
3. P0 最小闭环联调；
4. P1 Rev5 持久幂等、fencing、anchor、schema、PG/CI 证据补齐；
5. P1 运维恢复与 P2 演练/文档；
6. Cue 注入和生产接线分别等待用户授权，不与上述任务捆绑。

**默认推进原则**：所有不触碰真实密钥、生产配置/数据、付费服务、真实外部副作用的文档、代码、测试和非生产演练，均可继续推进；发现需要越过上述边界时，先把该子任务标记为 BLOCKED，并继续其他独立工作。

## 7. 完成定义

本路线只有在以下条件全部满足时，才可标记为“零费用正式通道 E2E PASS”：
- 固定 SHA 的指针可被常驻 watcher 自动发现；
- watcher 在去重和恢复约束下只提交一次任务；
- 指定 ChatGPT Web UI 已登录并真实接收任务；
- 可见响应被捕获并以固定 commit 写回交付仓；
- Muse 自动读回并验证结果；
- 重启/短暂断网恢复测试通过；
- 日志不含凭据，且零新增费用核对通过。

在此之前，状态统一为 **路线已确认 / 分段建设中 / E2E 未验收**。
