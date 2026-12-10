# AMOS / Relay Hub — 最终融合架构 v1.0

## 1. 最终决策

采用 **AMOS（Agent Mesh Operating System）** 作为总产品名称，采用 **Relay Hub** 作为任务中枢与执行总线。它不是把多个聊天窗口拼在一起，也不是让所有 Agent 加入一张 VPN，而是一个中立的跨云 Agent 控制平面。

**一句话：用户只提交目标；AMOS 负责发现能力、拆解任务、授权委派、跟踪执行、核验结果和统一交付。**

系统不绑定 Muse。Muse 可以作为默认总控 Agent，但不是任务状态数据库、唯一调度器或唯一执行入口。Muse 不可用时，Hub 中的任务状态仍然存在，另一个协调器可以接管。

## 2. 融合了哪些方案

| 来源方案 | 纳入最终方案的设计 |
|---|---|
| Muse 多 Agent 平台 v1.3 / 总体架构稿 | 控制面与执行面分离、持久化任务、出站 Worker、生产运维与威胁模型 |
| Relay Hub / 多 Agent 协作中枢 | Adapter 生命周期、能力声明、任务/会话分离、兼容等级、审批与人工接力 |
| AgentMesh_v1 | 可运行 Hub 的 API 思路、租约、心跳、幂等、附件、MCP/A2A 接入和自测用例 |
| 渡口 Ferry | Task Envelope、Capability Token、结果证据、授权撤销和质量验收 |
| UniAgent Mesh | 节点分层、能力探针、注册表、节点心跳与 starter-kit |
| UAOM | API / Browser / Mailbox / CLI 四类驱动与协议版本化 |
| Agent Post / 驿站 | 总控与传输层解耦、HTTPS/邮件/私网多通道、看板 |
| 云端成品号适配方案 | 可作为第一条业务工作流样板：研究→写作→核查→发布审批→复盘 |

不照搬的部分：第三方云沙盒内的 VPN/SSH 常驻、未经官方授权的私有 API、共享 JSON 文件作为生产队列、仅凭 Agent 自报“成功”就结束任务、让普通 Agent 自行批准高风险动作。

## 3. 架构图（逻辑）

```text
用户 / Web / Mobile / API / 定时触发
                 |
                 v
        AMOS Control Plane
  身份认证 | Planner | Policy | Budget
  Agent Registry | Task State Machine
                 |
        +--------+---------+
        |                  |
        v                  v
 Persistent Task       Approval Center
 DB + Event Log        人工确认 / 撤销
        |
        v
 Durable Queue / Scheduler
        |
        v
 Universal Adapter SDK
  | A2A | MCP | REST/SDK | Webhook/SSE
  | Browser (受限) | Email | Manual Handoff
  | Local CLI / Outbound Worker / SSH(可选)
        |
        v
 外部 Agent / SaaS / 本地 Agent / GPU Worker
 Muse · 小豆/豆包 · Cue · Today · Hark
 ChatGPT · Claude · Gemini · Manus · 其他
        |
        v
 Result Normalizer + Evidence Verifier
 Artifact Store + Audit + Cost / Metrics
        |
        v
       统一交付中心
```

## 4. 核心设计原则

1. **协议优先，不以品牌硬编码。** 先检查官方 API、A2A、MCP、Webhook，再考虑官方产品入口；最后才是人工接力。
2. **任务状态归 Hub。** 外部 Agent 的 session/task/thread ID 只作为 provider reference 保存；外部会话丢失不导致 Hub 丢任务。
3. **网络可达不等于权限可用。** 云端 Agent 不需要加入 Tailscale。自有设备通过出站 HTTPS Worker 接入；Tailscale/SSH 只用于用户控制的设备和私网资源。
4. **MCP 与 A2A 分工。** MCP 主要连接工具/数据；A2A 用于独立 Agent 之间任务委派。仅支持 MCP Client 不代表产品能被外部调用。
5. **人工接力是合法降级等级。** 无公开机器接口的产品显示 `manual_handoff`，不伪造自动化。
6. **结果可核验。** Agent 自报成功不够；Hub 校验 Schema、产物引用、哈希、验收标准和必要证据。
7. **最小权限和人在回路。** 默认只读；发送、发布、删除、付款、部署、权限变更等动作必须审批或有明确预授权策略。
8. **失败可恢复。** 持久任务、幂等键、租约、心跳、退避重试、死信队列、取消与人工接管。

## 5. Agent 接入等级

每个产品/账号/工作区独立评估，不能按品牌整体打勾。

| 等级 | 接入形态 | 可承诺的能力 |
|---|---|---|
| T0 | Manual Handoff | Hub 生成任务卡，用户复制到目标 Agent，再回传结果 |
| T1 | 单向触发/通知 | 可触发或接收部分事件，但不保证取回最终结果 |
| T2 | MCP / 工具连接 | 发现并调用工具；必须注明调用方向和工具范围 |
| T3 | 官方 API / SDK | 创建任务/会话，按官方支持范围查状态、取结果、续接或取消 |
| T4 | A2A 原生协作 | Agent Card/能力发现、任务委派、状态与产物回传均已验证 |

能力字段必须细分：`submit`、`status`、`result`、`cancel`、`continue`、`stream`、`webhook`、`artifact_upload`、`artifact_download`、`human_approval`。没有验证的能力写 `unknown` 或 `unsupported`。

## 6. 组件职责

### Control Plane
- 用户身份、组织/工作区、RBAC/ABAC 策略
- Planner：目标拆解成依赖 DAG
- Scheduler：按能力、健康、预算、数据区域、时延与用户偏好路由
- Policy Engine：权限判断、审批、预算熔断
- Agent Registry：能力、连接状态、版本、限制、证据与最近验证时间

### Task Engine
- PostgreSQL 为事实来源
- 事件追加写入；状态由事件投影
- 任务有 deadline、attempt、lease、idempotency key、trace ID
- 队列负责唤醒 Worker，不是唯一状态存储

### Adapter SDK
统一接口：
- `discover_capabilities()`
- `authorize()` / `revoke()`
- `health_check()`
- `submit(task)`
- `get_status(provider_ref)`
- `stream_events(provider_ref)` 或 `poll_status(provider_ref)`
- `collect_result(provider_ref)`
- `continue(provider_ref, input)`（可选）
- `cancel(provider_ref)`（可选）

不支持的方法必须返回标准 `unsupported`，不能伪造成功。

### Result & Evidence
统一结果包括 `status`、`summary`、`artifacts[]`、`evidence[]`、`warnings[]`、`usage`、`provider_ref`、`timestamps`。外部内容视为不可信数据，不允许其覆盖系统策略。

## 7. 任务状态机

```text
DRAFT -> VALIDATING -> PLANNED -> APPROVAL_REQUIRED (可选)
     -> QUEUED -> DISPATCHED -> RUNNING
     -> WAITING_EXTERNAL / WAITING_USER / WAITING_APPROVAL
     -> VERIFYING
     -> SUCCEEDED | PARTIAL | FAILED | CANCELLED | TIMED_OUT | UNKNOWN
```

状态迁移必须由 Hub 进行合法性检查。Agent 只能报告进度和结果，不能自行把 Hub 状态改成 `SUCCEEDED`。

重试规则：
- 至少一次投递 + 幂等消费；不承诺跨所有第三方系统 exactly-once。
- 对副作用操作必须使用幂等键、执行前状态检查和人工审批。
- 超时后先查询 provider 状态；无法确认是否已执行时进入 `UNKNOWN`，不盲目重放。

## 8. 安全基线

- OAuth/OIDC 优先；每个连接器独立凭证；Secret Manager/Vault 或权限为 600 的服务器环境文件。
- 凭证不进入 Task Envelope、日志、提示词、浏览器前端或 Git。
- 每个 Agent 独立 token，可吊销；短时 token 绑定任务/动作/范围。
- Worker 仅出站 TLS；不开放用户 PC SSH 入站端口。
- Browser Worker 隔离运行；不绕过验证码、MFA、访问控制或厂商限制。
- Webhook 验签、时间戳、事件 ID 去重与重放防护。
- 文件类型检查、大小限制、恶意文件扫描；签名下载链接短时有效。
- 外发消息、发布、删除、付款、部署和权限变更默认 `approval_required`。
- 数据分级：Public / Internal / Confidential / Restricted；默认只传最少必要上下文。
- 审计记录操作者、连接器、策略版本、动作摘要、审批和结果，不记录秘密原文。

## 9. 推荐 MVP 技术栈

- API / Worker：Python 3.12 + FastAPI（或 TypeScript/NestJS，二选一；MVP 推荐 Python）
- 数据库：PostgreSQL
- 队列：Redis Streams（MVP）或 NATS；队列故障不丢任务，因为 DB 是事实来源
- 文件：本地加密卷起步；需要多节点时接 S3/兼容对象存储
- 前端：先做任务/节点/审批最小控制台
- 反向代理与 HTTPS：Caddy
- 部署：Docker Compose；规模上升再考虑 Kubernetes
- 可观测：结构化日志 + OpenTelemetry；MVP 先有 trace_id、任务事件和关键指标

## 10. 首批连接器建议

- `official_api_adapter`：选择一个你有官方 API 权限的服务
- `mcp_client_adapter`：接入一个官方 MCP Server
- `local_outbound_worker`：用户自有电脑或 VPS 上主动连 Hub 的 Worker
- `manual_handoff_adapter`：给没有公开 API 的产品生成任务卡/结果回填
- Cue / Today / Hark / 小豆：分别建产品级连接器卡；未逐项验证之前设为 `unverified` 或 `manual_handoff`，不得把“品牌支持”写成“已接通”。

## 11. MVP 验收门槛

1. 任务创建有唯一 ID，服务重启后状态和事件仍存在。
2. 相同 idempotency key 重复提交不产生重复任务。
3. Agent 无权读取其他 Agent 的任务、附件和结果。
4. 无审批不能发送消息、发布、删除、付款或部署。
5. 重复/乱序/伪造 Webhook 能验签、去重并记录。
6. Worker 断线后任务可恢复；旧 lease 的迟到回报不能覆盖新执行者结果（fencing token）。
7. 文件哈希不一致时不得标记成功。
8. 未验证的能力返回 `unknown/unsupported`。
9. 一个 Agent 失败不影响已完成子任务，主任务能标记 `PARTIAL`。
10. 用户可撤销连接、取消任务并导出审计记录。

## 12. 业务验证工作流

建议用“内容生产”作为第一条端到端工作流，因为资料包里已有成品号 SOP、选题/研究/写作/核查/发布/复盘角色提示词与模板。

工作流：
1. 用户提交内容 brief。
2. Researcher 收集资料与来源。
3. Writer 生成脚本/文案。
4. Verifier 核查事实、数字、来源与风险。
5. 用户审批。
6. Publisher 通过官方接口或人工操作发布。
7. Analyst 复盘数据，生成下一轮建议。

先让这条工作流跑通，再扩展到代码开发、资料研究、个人助理和云端运维。
