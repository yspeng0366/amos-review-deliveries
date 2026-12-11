# AMOS ChatGPT MCP Gateway 接入清单与阻塞证据

> 日期：2026-12-11。范围：资料收集，未改生产、未注册插件、未创建隧道、未提交秘密。
> 状态纪律：官方文档证明「平台有此能力」≠「用户当前账号可用」；后者一律 BLOCKED 待账号内实测。

## 结论先行

1. **平台能力已存在**：ChatGPT 官方文档明确支持自定义 MCP server 的 read+write 工具，经 Plugins → Add custom MCP server 接入，协议 SSE / streaming HTTP，连接方式公网 HTTPS URL 或 Secure MCP Tunnel。
2. **认证形态与 V3 方案有差距**：ChatGPT 侧认证选项是 OAuth / No authentication / OAuth-or-none，**没有静态 Bearer 填空项**。V3 §11.1 假设的「应用层 Bearer」在 ChatGPT→Gateway 这一跳不成立；Gateway 必须实现 OAuth 2.1（MCP authorization spec），Gateway→Hub 仍可用 ChatGPT Service Identity Bearer（内部跳，不受影响）。
3. **最大阻塞仍是账号套餐**：用户当前 ChatGPT 为 Free（证据：2026-12-11 TEMP-AUTO-03 复审 fa5e18e 标 BLOCKED_BY_PLAN_FREE、(12) 对话弹「升级至 Plus」）。官方 Help 口径：full MCP（含 write）限 Business / Enterprise / Edu，Pro 仅 read/fetch；第三方 2026-11 核查称定价页把 Developer mode (beta) 列在 Plus/Pro，与 Help 口径不一致。**Plus 是否能加 write 工具未验证**，须账号内实测，不能推测。
4. Secure MCP Tunnel 官方已发布：tunnel-client 在私网内出站 HTTPS 长轮询，无需公网入口；但需 Platform 管理员预配 hosted tunnel、关联 OpenAI org 与 ChatGPT workspace、发 runtime key（Tunnels Read+Use）。个人 Free 账号是否有 Platform org/tunnel 权限未验证。

## 一、交付仓方案要点（V3 §10–§11）

来源：`~/workspace/amos-review-deliveries/AMOS_CHATGPT_MUSE_INTEGRATION_TECHNICAL_PLAN_V3.md`

- Gateway 独立进程/容器，无 ADMIN 权限；职责：MCP 协议、工具白名单、入参校验、调 Hub REST、限流、超时、correlation_id；授权结论只在 Hub，Gateway 预检不算数，Hub 全量复检。
- 工具白名单 7 个（全部 NOT STARTED）：`amos_create_task`(15s, tasks:create)、`amos_get_task`、`amos_get_task_events`、`amos_get_task_result`(tasks:read-own)、`amos_list_task_artifacts`、`amos_download_artifact`(30s, artifacts:read-own，内联上限设计 10MB 待平台验证)、`amos_cancel_task`(tasks:cancel-own)。
- 禁止工具：任意 HTTP/Shell/DB、ADMIN 代理、凭据管理、文件系统、Redis、身份管理。
- 网络首选 A Secure MCP Tunnel，备选 B 公网 HTTPS Gateway（独立部署、只持 ChatGPT 身份、TLS+限流）；禁止直开 Hub 127.0.0.1:8080、禁止 ADMIN 路由挂 Gateway。
- §11.3 平台验证 7 项全部 BLOCKED：自定义 MCP、write 工具、认证模式、Tunnel、管理员批准/套餐、超时/响应大小、频率/并发。

## 二、官方文档现状（2026-12-11 核查）

### 2.1 自定义 MCP / write 能力
- OpenAI 开发者文档「Add custom MCP server」：ChatGPT 支持 server 的 read 与 write 工具；入口 chatgpt.com/plugins → + → Add custom MCP server；连接填 Server URL 或选 Tunnel；协议 SSE 与 streaming HTTP；工作空间权限与 Lockdown 等安全限制适用。
  - https://developers.openai.com/api/llms-full.txt（该页收录 Add custom MCP server 全文）
  - https://developers.openai.com/plugins/deploy/connect-chatgpt
- Help Center「Apps in ChatGPT」：write actions 依 app 与配置可用，外部动作须用户确认；Business/Enterprise/Edu 管理员可配置允许动作；自定义 app 经 MCP 构建，工作空间管理员可控制是否允许。
  - https://help.openai.com/en/articles/11487775-connectors-in-chatgpt
- 套餐口径冲突（第三方 2026-11-12 核查，非官方）：Help 称 full MCP 仅 Business/Enterprise/Edu、Pro read/fetch；定价页称 Developer mode (beta) 在 Plus/Pro。Free 两边均无。
  - https://fastero.com/blog/chatgpt-mcp

### 2.2 认证（关键差距）
- 官方选项：OAuth、No authentication、OAuth or no authentication。OAuth 支持静态凭据（预置 client）、CIMD（public-client `none` / `private_key_jwt`）、DCR、PKCE。
- 插件认证指南：暴露用户数据或 write 的 server 应认证；须实现 OAuth 2.1（MCP authorization spec）：resource server 托管 `/.well-known/oauth-protected-resource`（或 401 的 WWW-Authenticate 指向），authorization server 发布 `/.well-known/oauth-authorization-server`，全程回显 `resource` 参数。
  - https://developers.openai.com/plugins/build/auth
- 对 AMOS 的含义：Gateway 需自建最小 OAuth AS（或接现成 IdP），把 OAuth token 映射到 ChatGPT principal；Hub 侧 scope/owner 复检不变。No-auth 仅适合公开只读，**不可用于 amos_create_task**。

### 2.3 Secure MCP Tunnel
- 官方博客/指南：tunnel-client 在私网内出站 HTTPS 连 OpenAI hosted endpoint，长轮询取 MCP 请求、转发本地 server、回传响应，支持 streaming/SSE；server 不开入站端口、不暴露公网；OAuth discovery 经隧道传递；可配自定义 CA/代理/MCP 侧 mTLS；私网授权服务器仍须对执行 OAuth 的组件可达（隧道不是通用网桥）。
  - https://learn.chatgpt.com/blog/connect-private-mcp-servers-to-openai-products
- 前置（官方 cookbook）：Platform 管理员预配 hosted tunnel 并关联 OpenAI org + ChatGPT workspace；提供 tunnel_id 与 runtime key（Tunnels Read + Use）；本地 `tunnel-client doctor/run`，健康端点 /readyz。
  - https://developers.openai.com/cookbook/examples/partners/aws/chatgpt_agents_sdk_aws_agentcore_cookbook/notebooks/chatgpt_agents_sdk_aws_agentcore_cookbook
- 限制：隧道不支持 public plugin submission/distribution（公开插件须公网 HTTPS）；平台 tunnel 权限与 ChatGPT 自定义 MCP 权限是两套，须分别开通。

## 三、可执行接入清单（按依赖排序）

### 阶段 G0 账号资格实测（阻塞项，先做，约 15 分钟，需用户手机/网页）
- [ ] 用户账号打开 chatgpt.com/plugins，确认有无「Add custom MCP server」入口（截图留证）
- [ ] 确认当前套餐与工作空间类型；若 Free 无入口 → 决策点：升 Plus（先验证 Plus 是否含 write）/ Business / 维持 GitHub 中转
- [ ] Platform 侧确认有无 org 与 tunnel settings 入口（决定 Tunnel 路是否成立）
- 产出：§11.3 第 1/2/4/5 项结论 + 截图证据；无此步后面全是猜

### 阶段 G1 Gateway 本体（非生产，可今天并行开工，不依赖套餐）
- [ ] 独立服务：streaming HTTP MCP server，路径 /mcp，7 工具白名单与 V3 §10.2 schema 一一对应
- [ ] 工具→Hub REST 映射、error envelope 透传、Gateway 超时 gateway_timeout、create 超时同 idempotency_key 重试提示
- [ ] 审计 mcp.tool.<name>（principal/ids/correlation_id/outcome/耗时，不记 payload 全文）
- [ ] 禁止工具不存在性测试；限流与请求体上限；download 内联上限先按 10MB、超限回元数据+错误
- [ ] 本地 MCP Inspector / 隔离客户端全工具测试（阶段 4 验收口径）

### 阶段 G2 OAuth 层（替代 V3 的 Bearer 假设）
- [ ] 最小 OAuth 2.1 AS：discovery 元数据、PKCE、resource 参数回显、token→ChatGPT principal 映射
- [ ] 选 CIMD 或预置静态 client（DCR 仅在确需时开）
- [ ] Gateway→Hub 用独立 ChatGPT Service Identity Bearer（audience=amos-hub、最小 scope、可独立撤销）
- [ ] refresh token（offline_access）策略，避免 token 过期后反复登录

### 阶段 G3 接入通道（二选一，G0 结论决定）
- A Tunnel：Platform 建 tunnel → 关联 workspace → tunnel-client 与 Gateway 同机部署（非生产先行）→ doctor/readyz → Plugins 选 Tunnel+tunnel_id 注册
- B 公网 HTTPS：独立主机/容器、域名+TLS、WAF/限流、防爆破；Hub 仍只绑 127.0.0.1:8080

### 阶段 G4 平台连通验收（阶段 6 口径）
- [ ] ChatGPT 内真实调用 create→Muse claim 执行→get_result→download_artifact→cancel，至少 3 次（含 1 次 Artifact、1 次取消）
- [ ] correlation_id 与 Hub 审计逐条对应留证；write 动作用户确认弹窗行为记录
- [ ] 实测工具超时/响应大小/并发上限，回填 §11.3 第 6/7 项并定版 download 策略

## 四、阻塞证据汇总

| # | 阻塞 | 证据 | 解锁条件 |
|---|---|---|---|
| 1 | 当前账号 Free，自定义 MCP/write 大概率不可用 | TEMP-AUTO-03 复审 BLOCKED_BY_PLAN_FREE（fa5e18e）；(12) 弹升级 Plus | G0 实测；必要时用户批准付费套餐（Plus write 资格先验证，Business 口径最稳） |
| 2 | ChatGPT 侧无静态 Bearer，V3 认证假设需改 OAuth | 官方 Add custom MCP server / Authentication 文档 | G2 实施 OAuth 2.1（工程活，不阻塞开工） |
| 3 | Tunnel 需 Platform org 管理员预配，个人账号资格未知 | 官方 cookbook 前置条件 | G0 查 Platform 入口；无则走 B 公网方案 |
| 4 | 工具超时/响应大小/并发上限官方未给数值 | §11.3 第 6/7 项仍 BLOCKED | G4 实测回填 |
| 5 | Gateway 本体 NOT STARTED | V3 §10.2 | G1 可立即并行开工（非生产） |

## 五、今天落地版建议

今天能交付的是 **G1+G2 的隔离环境 Gateway**（7 工具+OAuth+本地客户端全测），加 G0 账号实测结论。真实 ChatGPT 连通取决于套餐决策，属用户付费批准事项，不在自动推进范围。Gateway 先行不浪费：无论 A/B 通道、无论套餐档位，本体与 OAuth 层都必需。
