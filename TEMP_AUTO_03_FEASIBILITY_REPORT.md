# TEMP-AUTO-03 — 最小端到端触发桥可行性报告（草稿，未交付）

- 任务书固定 SHA：487535d20fe38d3e6800058e25f2c5c9e11fdf30
- 任务书文件：TEMP_AUTO_03_MINIMAL_TRIGGER_BRIDGE_TASK.md（blob d438db11db64587edcf8e01d8957b384720f2571）
- 状态：可行性核查完成；端到端实测未跑；固定 SHA 交付未做（见阻断点 2）

## 结论

当前 ChatGPT 本体并非完全无法被外部事件唤醒：官方已提供两条受支持的入站触发路线，
但都以用户账号资格与一次性配置为前提，本轮无法代为完成配置与实测，
因此尚不能宣称自动闭环已打通，也不能宣称本体无法唤醒。

## 官方证据（2026-12-11 核查）

1. ChatGPT Work 事件触发任务（webhook-based）：
   - 合格 Plus/Pro/Business/Enterprise/Edu 等用户可在 Work 中创建事件触发任务，
     支持 Gmail 新邮件、Slack 频道新消息、已授权 GitHub 仓库的 pull request 活动。
   - Free/Go 不能创建事件触发任务。
   - GitHub 触发限于已授权 github.com 仓库的 PR 活动（可按 PR/作者/标题/标签过滤，
     可选 reviews/comments/commit updates/merges）；自托管 GitHub Enterprise 不支持。
   - 来源：https://help.openai.com/articles/11752874 ；
     https://help.openAI.com/en/articles/11145903-connecting-github-to-chatgpt-deep-research-and-chatgpt-agent
2. MCP Events（插件）：
   - ChatGPT 可订阅自建 MCP server 的事件；server 需实现 events/list、
     events/subscribe、events/unsubscribe，持久化订阅并向 ChatGPT 提供的
     callback URL 发送签名 webhook；事件到达已订阅的 Work chat 后按用户指令响应。
   - 可用面：ChatGPT web 的 Work chats、桌面端 Work（Cloud）、dots；
     工作区插件与事件任务控制适用。
   - 来源：https://developers.openai.com/plugins/build/mcp-events

## 最小 Spike 设计（优先路线 1，零新增费用）

不建新平台，复用现有 GitHub 交付仓与 Muse 每分钟轮询：

1. Muse 交付后在 yspeng0366/amos-review-deliveries 开一个 review PR
   （或更新固定 review PR），PR 标题/正文携带触发载荷：
   task_id、delivery_sha、review_round、artifact_refs（固定 SHA 链接）。
2. 用户在 ChatGPT Work 一次性创建事件触发任务：触发=该仓 PR 活动
   （标题过滤如 [review-request]），指令=读 PR 载荷、按固定 SHA 复审、
   将 verdict/review_ref/next_action 写回 GitHub（PR 评论或 chatgpt/* 分支文件）。
3. Muse 下一轮轮询读回结果，记录一次端到端运行（PR 号、触发时间、
   回写 commit/评论链接、读取时间）。
4. 只验一次成功往返；失败则记录停在哪一步，不追加通用健壮性工作。

备选路线 2（MCP Events）：VPS 上跑最小 MCP server 暴露 delivery.created 事件，
用户在 Work chat 订阅；实现量大于路线 1，仅当 PR 触发不满足时再做。

## 阻断点

1. 账号资格未核实：用户 ChatGPT 套餐是否为 Plus 及以上、是否有 Work 与
   事件触发任务入口、GitHub 连接应用是否已授权该仓，均需用户侧确认/一次性配置；
   助手无 ChatGPT 账号操作通道，不能代建事件任务。Free/Go 则路线 1/2 均不可用，
   只能退回定时轮询任务（非事件唤醒）或人工发起会话，不得冒充自动闭环。
2. 本轮交付受限：首个工具结果触发执行风险检查，禁止在交付仓内容内运行
   git/执行/改代码交付；本报告仅为本地草稿，未提交固定 SHA，
   待用户确认放行后提交交付仓并暂停等复审。
3. TEMP-AUTO-02 Revision 5 按任务书明确不做（03:54 审查要求已被本任务书取代）。

## 验收对照

- 结果 1（自动闭环可行）：路线与官方证据已确认，实测待用户完成一次性配置后跑一次。
- 结果 2（本体无法唤醒）：不成立为普遍结论；仅当账号为 Free/Go 或无 Work 时成立，
  届时临时替代为 ChatGPT 定时任务轮询 GitHub（分钟级不保证）+ Muse 侧轮询，
  并如实标注非事件触发。
