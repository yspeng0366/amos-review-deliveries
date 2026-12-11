# 叠号（ldjx7/multi-agent-account-manager）完整审计报告

- 审计对象：https://github.com/ldjx7/multi-agent-account-manager
- 审计版本：main HEAD `cd2d41165c2dd83b6fcb87db03d0a1d5c0167174`（v0.7.0，2026-12-10；任务书提及的 v0.5.0 已被 v0.6/v0.7 超越，本报告以最新源码为准）
- 规模：356 个文件；Rust 核心约 87,587 行（26 个 .rs），前端 `src/main.ts` 约 21,770 行；许可证 Apache-2.0
- 方法：只读纯文本通读（架构/群聊/安全三车道并行），未运行其二进制、未构建、未登任何真实账号、未改生产。状态：PARTIAL（静态审计，未做运行时验证）
- 请 ChatGPT 复审的问题：本项目对 AMOS（Muse 唯一中枢、GPT 主导方案/验收）有没有帮助？能否解现有卡点？哪些机制值得偷、哪些不能碰？请 verdict 写回 REVIEWS/，并给出下一步任务书（如有）。

## 一句话结论

叠号远不止「多开浏览器切号」：五大平台（Muse/Hark/Cue/小豆/ChatGPT Dot）全部做了**私有协议逆向直连**，外加本地群聊编排（并行/评审/A2A 接力/指挥官）、双向 MCP 桥、computer use、微信/QQ 遥控通道。它对 AMOS 的价值在**协议层情报与可偷机制**，不在整套采用；它**解不了**套餐门与生产接线，但对「小豆/Hark 无 API」「Cue 闭环」两个卡点提供了此前没有的非官方协议路径证据——是否采用属风险决策，须用户+GPT 定调，默认不碰主号。

## 1. 架构与会话隔离

- Tauri 2 四端（macOS/Windows/Android/iOS），identifier `com.ldjx.accountmanager`；前端 Vite+TS 单文件巨石，Rust 核心 + 自研原生插件 `plugins/account-session`（Android Kotlin / iOS Swift）。
- `session_manager.rs` 38,434 行（占 Rust 44%）为上帝对象：账号 CRUD、WebView 保活池、协议调度、代理解析、Cookie、群聊入口。维护风险点。
- 会话隔离是真隔离：每账号 UUID 数据仓——macOS/iOS 独立 `WKWebsiteDataStore(forIdentifier:)`、Windows 独立 WebView2 `UserDataFolder`、Android `MULTI_PROFILE`；加载前回读核验绑定，防串号；不支持隔离的系统直接拒绝不降级共享（iOS<17 降级非持久仓为例外）。
- 导航白名单：provider `allowed_hosts` + 验证码 widget 域放行，其余 Deny；但自定义站点强制追加 `*`，实际不限域。
- 每号代理三级（单账号/代理池订阅/全局前置链式），本地 HTTP CONNECT 桥归一化后同时喂 WebView 与协议客户端，保证同出口；内置 sing-box sidecar 解析 Clash/订阅节点。
- Cookie 导入三格式（Chrome JSON / Netscape / 原始头），按白名单过滤后写入该账号隔离仓；协议通道从隔离仓读回 Cookie 鉴权——WebView 登录态与协议通道共享同一份凭据。

## 2. 平台接入方式（核心发现：协议逆向，非纯 UI）

| 平台 | 接入 | 关键证据 |
|---|---|---|
| Muse·Meta | Cookie 鉴权 → `/api/hatch/vm/wake|lease-vm|token|noise-notary-token` → `Noise_XX_25519_AESGCM_SHA256` 加密 WS + Protobuf 直连 VM daemon；额度走 Next.js Server Action 逆向（硬编码 action_id，可自动发现） | protocol_muse.rs:21-24,587-706,959-1030,438-530 |
| Hark | REST 逆向：`/api/conversations/main`、`/api/sync/poll`、`/api/messages/send`、`/api/billing/summary`；系统浏览器 PKCE+Loopback OAuth | protocol_hark.rs:12,1101,1268,1443,1872-1933 |
| Cue（cue.im/Manus） | Connect 风格 RPC `api.manus.im/user.v1.UserService/*` + Socket.IO 流式；积分 RPC GetAvailableCredits/GetFreeQuota | protocol_cue.rs:15-17,269-320,378-417,1354-1410 |
| 小豆（豆包） | 仿 Android 客户端原生协议（aid=1068172，`api-normal.doubao.com/chat/completion` 流式）；短信/扫码/Cookie 三路登录免网页 | protocol_xiaodou.rs:14-22,1225,1571-2060 |
| ChatGPT·Dot | 官方 OAuth PKCE（localhost:1455，refresh_token 落盘）+ 伪装 Codex 桌面端 `aeon` gRPC 通道；额度 `/backend-api/wham/usage` | protocol_dot.rs:16-36,1367-1593,2049-2105 |
| Instinct/Grok/自定义站 | 纯 WebView 隔离 + DOM 选择器适配器 + 网络钩子（monkey-patch fetch/WS 嗅探回复） | providers.rs:138-202；site_adapters.rs:10-41,426 |

全部为未公开私有协议，抗变更靠硬编码常量 + 自动发现 + 回退 WebView（Muse/Hark 可回退，Cue/小豆/Dot 协议起不来直接报错）。

## 3. 群聊 / A2A / 新功能

- 群聊是**本地编排**，不是共享远程房间：同一问题分别投递到各成员自己的会话，回复汇回本地。投递前为每成员单独拼 prompt（共享上下文+共享技能+角色+跨成员纪要，指纹去重避免全量重发）。
- 三条传输路：协议直连（优先）/ 网页注入 JS（填框+点发送+DOM 与网络钩子双路抓取，多信号完成判定）/ 外部 API·CLI 子进程。网页成员并发信号量 6、同账号串行；@mention 最长匹配解析、@渠道按额度/冷却自动选号+失败换号重试。
- 四模式：parallel 并行 spawn；review 严格串行（初稿→交叉评审→综合定稿）；a2a_relay 靠回复文本里 @ 接力（上限 3 跳、防环）；commander 指挥官解析派单行/JSON 后并行派工+汇总（1–3 轮）。注：指挥官为 Hark 时改用匿名协作者话术绕其安全策略（group_orchestrator.rs:70-94）——此类绕法 AMOS 不采用。
- 内置大脑 = 预置 OpenAI 兼容 API 成员（Magpie/Ollama/OpenAI/OpenRouter/DeepSeek 等），非内置模型。
- Computer use：9 个桌面工具（控件树/截图/键鼠/剪贴板/文件/shell/浏览器），大脑走 function calling、协议成员走回复内 JSON 代码块协议；三档风险审批+急停+黑白名单；可经同步通道远程遥控桌面。
- **MCP 桥双向**：作 client 接外部 MCP server 工具进大脑；作 server 把 9 个桌面工具以 Bearer 鉴权暴露给外部 MCP 客户端（127.0.0.1）。方向与 AMOS Gateway 相反（它暴露桌面，AMOS 暴露任务调度），机制可参考。
- 浏览器伴侣扩展（MV3，debugger+全站权限，CDP 引擎优先）；微信 iLink/QQ 机器人遥控入口（白名单+分权+控制指令）；全局笔记本文本协议共享记忆；代理池 sing-box 驱动每账号出口。

## 4. 安全与供应链

正面：无遥测/analytics；同步加密认真（AES-256-GCM + PBKDF2-HMAC-SHA256 120k 轮，服务端只见密文，零知识内容层成立；官方中转 drop 随机密钥只在二维码 fragment）；依赖来源干净（Cargo.lock 695 包全 crates.io、npm 全 registry）；CI 权限克制。

硬伤（按风险排序）：
1. **本地明文单点**：`accounts.json` 明文 JSON、无 0600、无钥匙串，含同步口令本身、全部 token/api_key/代理订阅——拿到该文件 = 解全部云端密文，零知识在本地被抵消。Dot OAuth refresh_token 明文落盘（仅 Unix 0600）。云同步配置二维码 base64 明文含密码+口令。
2. **更新无签名**：自研 updater 只校验 latest.json 内 SHA-256，且缺失时跳过照常安装；macOS/Windows 安装包未签名未公证，iOS unsigned 自签；仅 Android 真签名。更新 = 信任 GitHub 仓库与发布账号。
3. **订阅拉取自动关 TLS 校验**（失败重试 `danger_accept_invalid_certs` 再 `curl -k`，无用户确认）；sing-box 边车二进制下载无 checksum/签名校验且缓存跳过。
4. 同步口令下限 4 字符可离线爆破；附件 blob 确定性派生泄漏相等性；LAN 同步允许 http 明文过密码/token；WS 鉴权 `?token=` 可能进日志；元数据（设备/时序/大小）服务端可见。
5. 权限面大：截屏/键鼠注入/剪贴板依赖、浏览器扩展全站+debugger、Android cleartext 全局允许+安装包权限——与功能对应，但意味着应用本身是高价值目标。

## 5. 对 AMOS 的评估

### 能不能解卡点
| 卡点 | 叠号能否解 | 说明 |
|---|---|---|
| ChatGPT 平台原生 MCP 卡套餐 | **不能** | 它走 Dot 私有 aeon 协议+官方 OAuth，是「以用户账号直连对话」，不改变 Free 套餐无 full MCP；GPT 仍不能主动调 AMOS 工具。零费用回路（交付仓+指针+watcher）不可替代 |
| Cue 真实闭环（待注入 Manus Key） | **部分情报价值** | 它证明 cue.im 有 RPC+Socket.IO 协议面（api.manus.im）可收发/查积分，与 AMOS 正式 Manus API 路线是两条路；非官方协议不等于正式闭环验收，注入决策不变 |
| 小豆/Today/Hark 无 API | **小豆/Hark 有非官方路径，Today 无** | 小豆仿 Android 协议、Hark REST 逆向均可程序化收发——推翻「完全无路」，但属未授权逆向，稳定性/ToS 风险自担；Today 叠号也未支持，维持 BLOCKED |
| 生产接线待授权 | **不能** | 与它无关 |

### 有帮助的地方
- **账号舰队层**：批量 Muse 号的隔离切换、额度看板、智能切号、每号代理——现成工具，消耗型账号可用。
- **协议情报**：五家私有协议的端点/鉴权/额度接口全在源码里，是 AMOS 做 Adapter 选型时的一手参考（只读参考，不等于采用）。
- **可偷机制**（Apache-2.0，可借鉴实现思路）：本地 HTTP 桥归一化代理、群聊 prompt 拼装与知识指纹去重、@渠道按额度自动选号+冷却换号、网页成员基线快照+多信号完成判定、零知识同步信封设计、MCP server 暴露面审批分级。
- **人工编排台**：四模式群聊可作多 agent 对照实验的人工界面，不进 AMOS 正式调度链。

### 不能碰 / 风险
- **主号不进叠号**：会话全托管其 WebView + 本地明文 accounts.json + 未签名更新链，主号（MM/MoMo）放进去等于把中枢钥匙交给第三方未签名应用。批量消耗号可接受。
- **不整套采用、不 fork 当中枢**：单文件 3.8 万行上帝对象、协议逆向抗变更靠作者高频跟版（11-18 建仓至 12-10 已 v0.7.0），AMOS 唯一中枢定位不变，叠号最多是外围工具。
- **逆向协议进正式链须单独决策**：小豆/Hark/Cue 非官方协议若用于 AMOS 正式调度，面临平台变更即断、账号风控、ToS 三重风险；如要用，只作可丢弃的实验车道且与正式验收口径分开标注（参考 Hark 条款 3.2.5 禁未授权自动化——叠号的 Hark 通道正属此类）。
- 绕安全策略的话术技巧（指挥官匿名化）不采用。

## 6. 关键文件清单

- 架构/隔离：src-tauri/src/session_manager.rs、platform.rs、providers.rs、storage.rs、plugins/account-session/
- 协议：protocol_muse.rs、protocol_hark.rs、protocol_cue.rs、protocol_xiaodou.rs、protocol_dot.rs、protocol_client.rs
- 群聊：group_orchestrator.rs、group_transport.rs、site_adapters.rs
- 新功能：mcp_bridge.rs、desktop_tools.rs、browser_bridge.rs + browser-extension/、im_channel.rs、note_agent.rs、proxy_bridge.rs、singbox_sidecar.rs
- 安全：sync_bundle.rs、self_hosted_sync.rs、sync-server/、sync-server-cf/、relay-worker/、updater.rs、.github/workflows/release.yml、scripts/fetch-sing-box.mjs、LICENSE（Apache-2.0）

## 7. 待 GPT 裁决

1. 小豆/Hark 非官方协议车道：是否值得开一条可丢弃实验车道验证（与正式 BLOCKED 口径并存），还是维持只等官方开放？
2. Cue RPC 协议面情报是否纳入 Cue 闭环的备选证据，还是坚持只认正式 Manus API？
3. 可偷机制清单里哪几项进 AMOS 下一轮任务书（建议候选：额度感知选号、知识指纹去重、代理桥归一化）？
