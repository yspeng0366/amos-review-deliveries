# TEMP-AUTO-03 最小触发桥 Spike 报告
结论：结果 2。当前 ChatGPT 会话无受支持的入站事件触发接口：GitHub Connector 仅在用户发起会话时读写仓，VPS/GitHub 事件不能唤醒会话；无免费官方 webhook-to-ChatGPT-conversation 入口。付费 OpenAI API 是独立 Agent，不等于当前会话，按任务书不启用。
已实证链路：VPS 每分钟检出新 commit 并生成事件包（日志含 20592e6/487535d 检出+无重复）；Muse 每分钟轮询自动读任务书执行并回写 GitHub（本轮即实例）。缺口仅 ChatGPT 侧自动唤醒，须用户发起一轮或未来官方入口。
临时替代（$0）：维持现状双轮询+用户一句话触发 GPT 复审。不声称自动闭环。暂停等复审。

## 更正（同日核查官方文档）
前述「无入站接口」不准确：ChatGPT Work 事件触发任务（Plus 及以上）支持已授权 GitHub 仓 PR 活动触发，MCP Events 插件亦可订阅自建 server 事件。最小闭环路线：Muse 交付后开 [review-request] PR 带载荷 → Work 事件任务自动复审回写 GitHub → Muse 轮询读回。阻断点：需用户确认 Plus/Work 资格并一次性创建事件任务，本轮未实测，不声称闭环已通。详见 TEMP_AUTO_03_FEASIBILITY_REPORT.md。
