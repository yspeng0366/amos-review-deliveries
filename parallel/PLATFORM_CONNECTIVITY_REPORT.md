# ChatGPT 平台真实双向连通报告（非生产）

状态：我方协议面 PASS；平台原生连通 BLOCKED_BY_PLAN_FREE；项目整体仍 PARTIAL。未改生产、未注入密钥、未部署、套餐不升级（用户定调）。

## 背景
顺序第二步：PG 补跑 PASS（复审 d3b910e）后攻真实 ChatGPT 平台连通。终极目标不变：Muse 唯一中枢，ChatGPT 被调度。本轮只做协议面补齐+实测与门槛核清；端点暴露/隧道验证未做（选型评估见下，未实测标注）。

## 实现
- 实现 SHA：7bfcdcec06a1019b0c8a8a4640d7587b064f3430（amos-hub-impl master，父 617368a）
- 改动：app/gateway.py 七工具补真实描述（"Use this when..."）+ annotations（5 读工具 readOnlyHint=true，create/cancel 为写，cancel destructiveHint=true）+ initialize 返回 instructions；新增 tests/test_platform_connectivity.py。
- 快照：impl-snapshot/app/gateway.py、impl-snapshot/tests/test_platform_connectivity.py

## 结论分段

### PASS：我方协议面（真实 TCP 全链实测）
模拟平台添加自定义 MCP 后的全链，uvicorn hub+gateway 分端口真实 socket（无 ASGI transport、无 mock hub）：
OAuth discovery（protected-resource + authorization-server，S256）→ /authorize 同意 → /token PKCE → MCP initialize（2025-06-18，含 instructions）→ notifications/initialized 202 → tools/list（7 工具，描述真实、readOnlyHint 与读写语义一致、additionalProperties=false）→ tools/call create/get/cancel → ping → DELETE 会话 204 → 旧会话 404；未授权 401 带 www-authenticate 指向元数据。
- 新测试：1 passed, EXIT=0（evidence/platform_connectivity_tests.txt）
- Gateway+集成回归（lane A/A rev2-4/F/G、audit fixes、integration validation、platform）：66 passed, EXIT=0（evidence/platform_connectivity_regression.txt）

### BLOCKED_BY_PLAN_FREE：平台原生连通
官方路径复核结论：自定义 MCP 经网页 Plugins 添加；full MCP（读写工具）限 Business/Enterprise/Edu；Pro 仅 read/fetch；Free 未列。现套餐下平台侧原生 MCP 连通不可达——这是平台套餐门，不是 我方协议缺口：即使端点公网可达，平台也不会在现套餐启用写工具（amos_create_task/amos_cancel_task 正是派活必需）。套餐不升级为用户定调，故本项维持 BLOCKED，不硬凑。

### 替代通道：现行自动化程度（如实）
现行通道 = 交付仓 + 极简指针：Muse 推交付仓固定 SHA → 云电脑常驻浏览器（已登录，首选）/手机浏览器（兜底）发指针到 ChatGPT 复审对话 → GPT 读仓复审写回 REVIEWS/ → 每分钟 watcher 巡检新 verdict/任务书并自动执行。已实测多轮闭环（集成验证 ff63986、PG d3b910e 均由此通道完成）。
与原生 MCP 的差距：非平台内工具调用，依赖浏览器会话与轮询；GPT 不能主动调 amos_create_task 派活，派活方向仍由 Muse 发起。功能等价于「复审回路」，不等价于「平台内双向工具连通」。

### 端点暴露选型评估（未实测）
原生连通若将来解锁，需要 Gateway 公网 HTTPS 端点。候选：现有 VPS 反代（需部署授权）、免费隧道（临时域名不稳定、OAuth redirect/issuer 须固定）。本轮未做暴露/隧道验证，标注未实测；且在套餐门解除前暴露端点无收益，反增攻击面，故不做。

## 套餐变化时平台侧配置清单（预备）
1. Gateway 以固定公网 HTTPS 域名部署（issuer/resource 固定，OAuth 元数据可达）。
2. ChatGPT 网页 Plugins 添加自定义 MCP，填 MCP server URL（https://<域名>/mcp），OAuth 客户端回调 https://chatgpt.com/connector/oauth/callback 已在 Gateway 客户端配置中预留。
3. 平台完成 OAuth 同意后验收：tools/list 7 工具可见 → amos_create_task 建任务 → Muse claim 执行 → amos_get_task_result 读回 → artifact 哈希一致。
4. 写工具确认提示为平台默认行为（readOnlyHint 已如实标注，不可伪装只读绕过）。

## 整体状态
PARTIAL 不变：平台原生连通 BLOCKED_BY_PLAN_FREE、Cue 真实闭环 BLOCKED（未注入 Key，下一步）、跨主机多副本 BLOCKED、CI 独立核验 PARTIAL。非生产：未改生产、未注入密钥、未部署。
