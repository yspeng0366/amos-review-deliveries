# Manus / Cue Adapter — 状态映射表与安全边界（M2-1D-B）

适配器：`app/adapters/manus_cue.py`（`ManusCueAdapter`，adapter_type = `rest`）。
依据：Manus API v2 官方文档（task.detail / task.listMessages / task.stop /
task.confirmAction / artifact.list，2026-12-10 查阅）与 2026-12-10 的真实
调用观察（M2-1D-A）。本适配器的全部测试使用 Mock HTTP，未发出真实调用。

## 1. Manus 状态 → AMOS 状态映射

输入信号：`task.detail` 的 `task.status`（官方枚举：running / stopped /
waiting / error / deleted）+ `task.listMessages` 最新 `status_update` 事件的
`agent_status` 与 `status_detail`（waiting_for_event_type /
waiting_for_event_id）+ 本轮提交标记之后的最新 assistant_message /
error_message 事件。

| Manus 证据 | AMOS status | stop_reason / 附加字段 | 说明 |
|---|---|---|---|
| detail.status = running | running | — | 正在执行 |
| detail.status = waiting，且 waiting_for_event_type 含 AskUser（messageAskUser / cascadeAskUser） | waiting_user | waiting_kind=ask，waiting_for_event_id 透传 | 等待用户回答；用 task.sendMessage 回复，不用 confirmAction |
| detail.status = waiting，且事件带 confirm 语义（waiting_for_event_type 含 confirm 或带 confirm_input_schema） | waiting_user | waiting_kind=confirm_action，waiting_for_event_id 透传 | 等待上层决策；只能由调用方显式构造 confirm_action 输入经 task.confirmAction 确认，适配器不自动确认 |
| detail.status = waiting，但等待类型无法识别 | waiting_user | waiting_kind=unknown_waiting | 安全降级：明确是等待，绝不猜成功 |
| detail.status = stopped，且最新 status_update 为 waiting | waiting_user | 同上 | 以事件为准 |
| detail.status = stopped，本轮窗口内最新事件是 error_message | failed | stop_reason=error_message | 有明确失败证据才判 failed |
| detail.status = stopped，本轮窗口内最新事件是「关闭本轮的生命周期事件」（status_update 且 agent_status=stopped），且窗口内有本轮活动证据（running 生命周期事件或 assistant 回复） | succeeded | stop_reason=finished，completion_evidence 注明依据 | 这是唯一的成功判定路径（R1 修正，见下方「完成证据」节） |
| detail.status = stopped，只有 assistant_message 而无关闭本轮的生命周期事件 | unknown | stop_reason=stopped_unclassified | 回复不等于完成；回复内容由 collect_result 以 available_result（verified=false）保留，不丢失、不冒充信封 |
| detail.status = stopped，有关闭事件但窗口内无本轮活动 | unknown | stop_reason=stopped_unclassified | 空闲停止不是本轮的成功 |
| detail.status = stopped，本轮窗口内最新事件是 user_stop | unknown | stop_reason=user_stop_event | 无法区分用户 UI 停止与 API 停止，不报 cancelled |
| detail.status = stopped，本轮窗口内最新事件是未知类型 | unknown | stop_reason=stopped_unclassified | 未知事件不推断完成 |
| detail.status = stopped，且本进程没有该任务的提交标记（无本轮上下文） | unknown | stop_reason=stopped_no_turn_context | 旧轮次的事件不得归因到本轮；无标记即不归因 |
| detail.status = stopped，窗口内无任何本轮事件 | unknown | stop_reason=stopped_unclassified | 同上 |
| detail.status = error | failed | stop_reason=manus_error | 官方明确错误态 |
| detail.status = deleted | unknown | stop_reason=deleted | 任务已删除：不是取消也不是失败，原始状态保留 |
| detail.status 为其他未知值 | unknown | note 中保留原始值 | 未识别即未知 |
| task.detail 返回 404 | unknown | note 说明 | 任务不存在/不可见 |
| cancel 成功（task.stop 被接受） | cancelled | manus_status=stopped | 仅表示「当前轮次被我方停止」；Manus 侧主任务不删除、可被 continue_task 恢复，note 中明示 |
| task.stop 返回 failed_precondition（未在运行） | 不判 cancelled | 返回当前 get_status 结果 + note | 以现状为准，不伪造取消成功 |
| submit 遇超时/连接中断/5xx | outcome_unknown（SubmitResult.status） | note 给出恢复路径 | 消息可能已送达：禁止自动重发，先用 task.detail / task.listMessages 核查 |

原则：`cancelled` 只在我方 task.stop 被明确接受时成立；`failed` 只在
Manus 给出 error 状态或 error_message 事件时成立；`stopped` 本身不蕴含
任何终局结论。所有映射结果都保留 `manus_status` 原始值，避免信息丢失。

**完成证据（R1 修正）**：succeeded 只认一个证据组合——本轮窗口（提交标记
之后）内，最新事件是 Agent 自身的生命周期关闭事件（status_update 且
agent_status=stopped），并且窗口内存在本轮确实运行过的证据（running
生命周期事件或 assistant 回复）。brief 文本（如 "finished working"）
从不作为证据，只认 agent_status 字段本身。assistant_message 单独出现、
任务级 stopped 状态、旧轮次事件都不构成完成证据。官方 API 没有提供
更强的可验证完成字段（task.detail 只有任务级 status），这是当前协议
下的能力上限；证据不足时一律 unknown，回复内容以未验证形态保留。

**outcome_unknown 统一契约（R1 修正）**：该状态已纳入 SDK 统一提交
契约（app/adapters/base.py 的 SUBMIT_STATUSES 与模块契约说明）：请求
可能已经送达但结果无法确认（传输中断、超时、服务端 5xx），禁止自动
重试、禁止冒充 failed 或 running，必须先经 get_status / collect_result
核查。API 层以普通 dict 序列化 SubmitResult（app/api.py），该状态可
直接透传；任务级（schemas/task-envelope.schema.json）对应既有的
"unknown" 状态，故未修改原始 kit schema。submit 与 continue_task 的
sendMessage 路径、confirmAction 路径统一执行此规则；HTTP 200 但业务
状态无法识别的响应同样返回 outcome_unknown。401/403、429 与明确业务
错误保持各自的错误类型。

**产物：发现 ≠ 验证（R1 修正）**：artifact.list 只能「发现」产物。
Manus 不提供 sha256 与文件大小，适配器也不下载内容，因此产物状态
恒为 discovered_unverified（list_artifacts 输出显式带
verification_status / sha256=null / size_bytes=null）。collect_result
的正式 Result Envelope 不收未验证产物（artifacts 为空），但绝不静默
丢弃：warnings 中逐个列出产物 id 与文件名，并指明经 list_artifacts
进入后续正式 Artifact 验证流程。确实没有产物时 warnings 为空——
「没有产物」与「发现但未验证」由此可区分。

**revoke 语义（R1 修正）**：revoke() 只解除本适配器的本地授权，结果
固定为 status="revoked_local" 且 remote_credential_revoked=false，
明示远端 API Key 未被撤销、须在 Manus 设置中删除。revoke 后所有请求
路径拒绝解析凭证（health_check 返回 unknown），authorize() 成功后
才恢复；authorize 失败会恢复 revoked 标记。

## 2. 凭证解析与安全边界

- 适配器配置只接受 `secret_ref`（经 `app/secret_ref.py` 统一校验）：
  - `env:NAME`：请求时从 AMOS 进程环境变量读取。变量未设置 → ManusConfigError，
    错误信息不含任何值。
  - `vault://...`：**AMOS 当前没有 vault 解析实现**，适配器明确报
    ManusConfigError("not implemented")，不伪造支持。
  - Muse 连接器的 dynamic_credentials 代理属于 Muse 运行时，AMOS 不使用。
- 密钥只出现在发往 `https://api.manus.ai` 的 `x-manus-api-key` 请求头中；
  不进 URL、不进日志（适配器不记录请求头）、不进异常消息、不进审计字段。
- HTTP 客户端显式 `follow_redirects=False`，防止凭证被带往跨域地址。
- 响应过滤：
  - `discover_agents()` 只返回 agent_task_id / nickname / email，丢弃 `about`
    （Agent 完整人格设定）；
  - 消息附件只保留 filename + content_type，签名 URL 整体丢弃（collect_result
    的信封不含附件 URL）；
  - artifact URL 一律剥除 query string（签名部分）后才返回，并注明需重新
    经 artifact.list 获取可用链接；
  - HTTP 错误信息只含状态码、Manus 错误 code 与截断后的 message，不含请求内容。
- artifact.list 无 task 过滤参数：适配器按 artifact 自带的 task_id 在
  客户端过滤，只返回绑定 Agent 主任务的产物。
- Manus artifact 不提供 sha256，而 AMOS Result Envelope 要求 artifacts 项
  必带 sha256：适配器**不伪造哈希**，信封 artifacts 返回空数组，并在
  warnings 中说明产物存在及经 list_artifacts() 获取的路径。

## 3. 重试与幂等（如实声明）

- task.sendMessage **不自动重试**（含超时、连接中断、5xx → outcome_unknown）。
- GET 类请求失败直接抛错（ManusAuthError / ManusRateLimitError /
  ManusAPIError / ManusTransportError），由调用方决定是否重试——读取重试无副作用。
- 429 不自动退避重试，ManusRateLimitError 携带 Retry-After（若服务端提供）。
- **没有持久化幂等**：适配器只有内存中的本轮标记（提交时间 + AMOS task_id），
  进程重启即失；重复 submit 就是重复真实派发。跨进程幂等留待 Task Engine
  接入时实现，扩展点即 submit 的 idempotency_key 读取位置（当前不声称支持）。

## 4. 已知限制

- provider_ref 恒为绑定 Agent 的主任务 task_id：Cue Agent 是持续会话，
  没有「每任务一个独立 Manus task」的概念；多轮 submit 是同一主任务的多个轮次。
- get_status 只读一页消息做分类；collect_result 会深扫至多 5 页。
- task.stop、task.confirmAction、artifact.list 已按官方文档实现并通过 Mock
  测试，但**尚未经真实调用验证**（本阶段禁止真实调用）。
- Webhook 未实现（AMOS 无接收端）；stream_events 按 SDK 约定返回 unsupported。
- 适配器未接入 API 路由（本阶段不新增 Task API）；注册表 cue 条目保持
  unverified / manual_handoff，未做任何修改。
