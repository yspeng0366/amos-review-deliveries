# 叠号（Multi-Agent Account Manager）对 AMOS 的架构复审

- Review target delivery commit: `3c333c05416ac9e12e361b3c0526ad3d830c51ae`
- Audit report: `parallel/DIEHAO_AUDIT_REPORT.md`
- Audit report blob: `7b80267efc501cfb6c0bfbd22b71a5a058338735`
- Inventory: `evidence/diehao_audit_inventory.txt`
- Project: `ldjx7/multi-agent-account-manager`
- Project source commit: `cd2d41165c2dd83b6fcb87db03d0a1d5c0167174` (v0.7.0)
- Review type: fixed-commit report review plus targeted source inspection; static only, no binary execution, build, account login, or live protocol test.
- Verdict: **PASS — useful architecture intelligence and selective patterns; no current AMOS blocker is thereby closed.**
- Formal AMOS blocker status: **UNCHANGED**.

## 1. Executive decision

叠号不是一个可以直接替换 AMOS 的多 Agent 中枢。它是一个成熟度较高、功能面很宽的多账号客户端：Tauri/Rust 桌面与移动端、隔离会话、私有协议适配、群聊编排、MCP 桥、computer use、消息通道和代理池。它的价值主要是提供了可观察的实现样本和工程模式，而不是提供 AMOS 缺失的授权、平台能力或生产闭环。

**建议：只吸收少数与 AMOS 现有方向一致的机制；不引入叠号作为运行时依赖，不 fork，不把它提升为第二中枢。** AMOS 的控制面仍由 Muse 负责，GPT 仍是方案、分析和验收主导者。多 Agent 是受控执行/评审成员，不得形成互相竞争的调度权威。

## 2. 复审范围与证据等级

本次固定审阅了交付报告和 inventory，并在叠号 v0.7.0 固定 commit 上抽查了 README、群聊编排、MCP bridge、storage、updater、Cue/Hark/小豆协议实现。源代码检查确认了若干架构事实，例如：
- Cue adapter 明确使用 `https://api.manus.im` 与 `wss://api.manus.im/socket.io/`，并调用 `UserService/GetAvailableCredits` 等 RPC；这是叠号实现的私有协议路径，不是 Manus 官方 API 接入证明。
- 小豆 adapter 使用 Doubao Android 客户端标识及 `api-normal.doubao.com/chat/completion` 流式端点，说明存在可编程协议面，但不证明平台授权、长期稳定或条款允许。
- 本地 MCP server 绑定 `127.0.0.1`，提供 Bearer token；它是把叠号桌面工具暴露给外部 MCP 客户端，不是给 ChatGPT Free 解锁原生 MCP 或反向唤醒 ChatGPT 的机制。
- `group_orchestrator.rs` 实现本地多成员编排；README 描述 parallel、review、A2A relay、commander 等模式。
- `storage.rs`、`updater.rs` 与审计报告揭示了本地凭据存储和更新信任链风险，必须纳入采用决策。

报告自述为 356 文件、约 87,587 行 Rust 的只读静态审计，未构建、未运行、未登录真实账号。此次复审同样没有运行二进制、构建项目、连接账号或验证任何协议端点。因此，下文的 PASS 仅表示**架构评估和采用边界判断通过**，不代表叠号运行时安全、协议可用性、平台合规性或 AMOS 集成通过。

## 3. 对 AMOS 当前卡点的逐项裁决

| AMOS 卡点 | 叠号能否解决 | 复审裁决 |
|---|---|---|
| ChatGPT Free 套餐门 / 原生 MCP 工具调用限制 | **不能** | Dot 走 OAuth + 私有 aeon 通道，提供的是以账号身份对话的另一种客户端路径；不会改变 ChatGPT 当前会话的套餐能力，也不会让 GPT 主动调用 AMOS Gateway。继续沿用已确认的零费用路径：交付仓 + 固定 SHA 指针 + 常驻云电脑 + 可见 Web UI。 |
| 当前 watcher / readback / commit 的 E2E 缺口 | **不能直接解决** | 叠号的多信号 UI 完成判定、单账号串行和任务编排可供参考，但不是对 AMOS 当前 F1–F3 缺陷的修复。先修当前正式通道的 dispatch crash recovery、完整指针校验、submission proof 校验；不能以叠号功能替代 E2E 验收。 |
| Cue / Manus 真实闭环 | **提供协议情报，不关闭卡点** | Cue RPC + Socket.IO 是非官方客户端协议路径。可以作为隔离实验的技术情报，但不能替代正式 Manus API 契约、用户授权的真实 Key 注入或端到端验收。现有 Cue WAITING_USER_APPROVAL 保持不变。 |
| Hark 无正式 API / 小豆无正式 API | **提供非官方候选路径，不应进入正式链** | 源码中确有 Hark REST 与小豆 Android 风格协议实现，但属于未公开协议逆向。可能随服务端变更失效，也带来账号风控、条款和凭据处理风险。当前不把它们纳入 AMOS 正式 Adapter；Today 未见叠号适配，仍按 BLOCKED 处理。 |
| 生产 Hub/VPS 接线未授权 | **不能** | 与叠号无关。继续保持 WAITING_PRODUCTION_AUTHORIZATION。 |
| 多 Agent 协作质量、上下文重复和账号选择 | **有帮助** | 这是最值得吸收的部分：逐成员 prompt/context 组装、上下文指纹去重、额度/冷却感知选号、同账号串行、并行与评审阶段分离、UI 完成多信号判定。应以小范围可测的模式迁移，而不是复制整个产品。 |

## 4. 建议吸收的机制（按优先级）

### P0：先用于现有通道可靠性，不另造一套执行链

1. **多信号完成判定。** 将 UI 提交动作、页面状态变化、响应内容出现、最终结果写回分开记录；单一 DOM 文本或 runner 退出码不能独自证明完成。该模式可作为当前 watcher/runner/readback 的测试设计参考，但必须直接修复当前 F1–F3。
2. **按成员组装上下文并做指纹去重。** 对共享上下文、角色、技能、任务摘要形成规范化表示与稳定 hash；只在成员看到的上下文发生变化时发送增量，避免每轮重复灌入整份材料。
3. **同账号串行、跨账号有限并行。** 保留同一账号的会话互斥，跨账号并行设置明确上限、超时和取消策略。不要让并发扩展破坏当前可靠性。

### P1：有条件纳入 AMOS 的调度层

4. **额度/冷却感知选号。** 建立 provider-neutral 的 quota snapshot（剩余额度、重置时间、冷却截止、最近成功时间、错误分类），用于选择可用的消耗型成员。额度未知时不得假装有额度；不得抢占正在执行的账号；不得自动切换主号或改变主号凭据。
5. **受控的并行与评审流。** 可借鉴“独立初稿 → 独立评审 → GPT/Muse 汇总裁决”的阶段结构。每阶段有 task/run identity、输入快照、输出引用和超时。最终裁决权仍归 AMOS 既定控制面，不让某个外部成员通过自然语言自行扩权。
6. **传输适配器分层。** 把官方 API、可见 UI、外部 CLI 的发送/接收契约统一成 adapter interface，显式返回 sent / response_observed / completed / failed / unknown。只接入已授权、公开或用户明确批准的通道。

### P2：仅在明确需求出现时再评估

7. 代理桥归一化、代理池与动态轮换：当前 AMOS 零费用 E2E 的主阻塞并非代理编排，不应引入额外网络变量。
8. Computer use、微信/QQ 遥控、远程桌面控制：扩大本地权限面，不是当前核心缺口。
9. 双向 MCP bridge：方向与 AMOS Gateway 不同，可参考鉴权、工具命名空间和风险审批，但不能解决 ChatGPT Free 原生 MCP 门。

## 5. 明确不采用的部分

- **不整套采用、不 fork 作为 AMOS 中枢。** 叠号将多账号管理、WebView 生命周期、代理、协议和群聊编排集中在大型 session manager；其产品目标与 AMOS 的 Muse 唯一中枢定位不同。
- **不将非公开私有协议用于 AMOS 正式生产链。** 当前不移植 Muse/Hark/Cue/小豆/Dot 的逆向端点、伪装客户端标识、私有认证流程或额度接口。协议存在不等于获得授权，也不等于稳定。
- **不将叠号本地明文账号库作为凭据仓。** 审计报告指出 `accounts.json` 含 token/API key/代理订阅和同步口令，且缺少足够的本地密钥保护；主号凭据不得进入该应用。
- **不信任仅由更新清单自报的哈希作为发布者签名。** SHA-256 能检测下载文件与清单是否一致，不能独立证明清单来自可信发布者。报告指出部分更新路径缺少签名验证；不能把该更新链用于 AMOS 主机或主凭据环境。
- **不接受自动关闭 TLS 验证、未校验 sidecar 下载、明文同步敏感配置等模式。**
- **不采用通过匿名化协作者来规避模型安全策略的编排技巧。** 成员身份和任务意图必须透明。
- **不把叠号的功能表述、README 或静态源码当作运行时验证。** 协议可用、登录可用、隔离有效、恢复可靠，均需各自证据。

Apache-2.0 允许按其许可条件使用和修改代码；本轮建议优先复用设计思想。若未来复制具体源码，必须先核对许可证义务并保留版权、许可证和 NOTICE 要求，不能把“开源”理解成无条件无归属复制。

## 6. 三项待裁决问题的最终决定

1. **小豆/Hark 非官方协议实验车道：暂不开。** 先完成当前零费用正式通道 E2E 修复和验收。若之后有明确业务收益，再另立隔离、可丢弃、非生产实验任务，单独审查服务条款、账号风险、凭据隔离和退出条件；不得接主号、不得将实验结果标成正式能力。
2. **Cue RPC 情报：保留为备选技术情报，不作为正式闭环证据。** 当前仍只按已批准的正式 Manus API 路线验收；真实 Key 注入仍需用户单独明确授权。
3. **下一轮吸收项：上下文指纹去重、额度/冷却感知选号、UI 多信号完成判定。** 代理桥和 computer use 暂缓；先解决 E2E F1–F3，不开第二套运行链。

## 7. 下一步任务书

执行顺序和验收项写入：
`REVIEWS/DIEHAO_AMOS_NEXT_TASKBOOK_20261211.md`

本次复审不构成 Cue Key 注入授权、生产接线授权、生产流量授权、主号导入叠号授权或付费服务授权。

## 8. 最终 verdict

**PASS — 叠号审计足以支持 AMOS 的架构取舍和有限机制借鉴；但它没有解决 ChatGPT 套餐门、AMOS E2E 缺陷、Cue 正式闭环或生产授权卡点。**

AMOS 应吸收其编排工程经验，而不是依赖其私有协议或迁移其整套产品。当前优先级仍是修复 AMOS 自身正式通道的 F1–F3，并完成固定 SHA 的真实 E2E 验收。
