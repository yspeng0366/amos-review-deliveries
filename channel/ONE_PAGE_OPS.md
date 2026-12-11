# 一页式操作说明：新任务如何进入、审查、回写、恢复

**进入**：生产者把交付提交进交付仓 → 在 `chatgpt-inbox/` 写极简指针（task_id / delivery_sha 固定 40 位 / review_round / artifact_refs / status=pending）→ 原子提交。指针只做索引，不放正文、不放凭据。

**审查**：云电脑 watcher 轮询发现指针 → 校验 SHA 与路径白名单 → 按 task_id+delivery_sha+review_round 去重 → 领取（status=claimed，生成唯一 run_id）→ 在可见 ChatGPT Web UI 指定会话提交任务（只给固定 SHA+路径指针）→ ChatGPT 按固定 SHA 文件审查。

**回写**：ChatGPT 把 verdict 写回 `REVIEWS/` 并提交 review commit → 指针更新 result_ref/review_commit_sha、status=replied → Muse 轮询到回写、回读验证 commit 与 run_id 后才标 committed。watcher 领取 ≠ 完成。

**恢复**（详见 `channel/OPS_RUNBOOK.md`）：登录失效→任务排队、心跳 login_required、用户本人重登录后续跑；watcher 崩溃→重启先恢复已处理集再领取，in-flight 不自动重发；重复指针→忽略记审计；SHA 不符→fail closed 不提交；GitHub 不可用→有界退避重试，状态不冒充推进；重放必须新 run_id、attempt+1，消费端只认第一条 committed。

**看状态**：`channel/STATUS_BOARD.md`（待处理/执行中/最近成功失败/心跳口径）。**费用**：全程 $0 新增，核对表 `channel/ZERO_COST_CHECKLIST.md`。
