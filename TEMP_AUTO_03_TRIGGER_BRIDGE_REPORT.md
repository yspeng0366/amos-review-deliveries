# TEMP-AUTO-03 最小触发桥 Spike 报告
结论：结果 2。当前 ChatGPT 会话无受支持的入站事件触发接口：GitHub Connector 仅在用户发起会话时读写仓，VPS/GitHub 事件不能唤醒会话；无免费官方 webhook-to-ChatGPT-conversation 入口。付费 OpenAI API 是独立 Agent，不等于当前会话，按任务书不启用。
已实证链路：VPS 每分钟检出新 commit 并生成事件包（日志含 20592e6/487535d 检出+无重复）；Muse 每分钟轮询自动读任务书执行并回写 GitHub（本轮即实例）。缺口仅 ChatGPT 侧自动唤醒，须用户发起一轮或未来官方入口。
临时替代（$0）：维持现状双轮询+用户一句话触发 GPT 复审。不声称自动闭环。暂停等复审。
