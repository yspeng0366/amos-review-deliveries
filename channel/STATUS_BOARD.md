# 零费用正式通道状态看板（STATUS_BOARD）

依据：`REVIEWS/ZERO_COST_FORMAL_CHANNEL_TASKBOOK_20261211.md` §4 P1 运维。
本文件是**口径定义 + 当前快照**；机器可读真相是指针文件与交付仓 commit，本看板不得反过来当任务真相（见 OPS_RUNBOOK 备份口径）。
诚实状态：路线已确认 / 分段建设中 / **E2E 未验收**（常驻云电脑登录与真实闭环未验，见任务书 §7）。

## 看板四区（定义）

| 区 | 内容 | 数据来源 | 更新时机 |
|---|---|---|---|
| 待处理 pending | 已写入指针、未被 watcher 领取的 task（task_id / delivery_sha / review_round / requested_at） | `chatgpt-inbox/` 指针 status=pending | 指针提交时 |
| 执行中 running | 已领取未回写：task_id / run_id / attempt / claimed_at / 状态 claimed\|submitted | watcher 回写指针 status | claim / submit 时 |
| 最近成功 recent_ok | 最近 N=10 条 committed：task_id / delivery_sha / result_ref(review_commit_sha) / committed_at | REVIEWS/ 回写 commit 经 Muse 回读验证后 | Muse 标记 committed 时（不是 watcher 领取时） |
| 最近失败 recent_fail | 最近 N=10 条 failed/人工处理：task_id / run_id / error_code / attempt / last_error 摘要 / next_action | watcher/Muse 回写 | 失败定级时 |

规则：
- 同一 task 身份 = `task_id + delivery_sha + review_round`；同名文件替换不算旧任务。
- 看板条目只放索引字段，不复制报告正文、不放凭据、不放会话内容。
- pending 超过 30 分钟未领取 → 标 `STALE_PENDING` 并查心跳；running 超过单任务超时（默认 30 分钟）→ 按 OPS_RUNBOOK 故障分类处理，不自动重发。

## 心跳口径（云电脑 watcher）

状态枚举（任务书 §4 P0）：`online / idle / busy / login_required / degraded / offline`

| 心跳 | 含义 | 判定 |
|---|---|---|
| online | watcher 进程活、能读仓 | 最近一次轮询成功 ≤2 个轮询周期（默认周期 1 分钟） |
| idle | online 且无 running、pending 为空或已领取完毕 | 同上 + running 为空 |
| busy | 正在执行一个 run（单任务串行） | running 非空 |
| login_required | ChatGPT Web UI 未登录/登录失效，任务只排队不发送 | UI 可见登录页/会话失效提示；**禁止**用「页面打开了」冒充已登录 |
| degraded | 能跑但有降级：GitHub 读/写间歇失败、UI 超时重试中 | 最近 10 分钟内有可重试错误且未恢复 |
| offline | 超过 3 个轮询周期无心跳 | 心跳时间戳过期；掉线不得丢任务，pending 保留在仓里 |

心跳记录最小字段：`ts / state / watcher_version / last_poll_ok_at / running_task_id?`。只记非敏感环境事实，不记 cookie/token/会话内容。

## 当前快照（2026-12-11，车道 D 交付时）

- 待处理：以 `chatgpt-inbox/` 指针为准（本看板不逐条复制，避免双真相）。
- 执行中：无常驻 watcher 闭环在跑（云电脑登录初始化待用户，`NOT YET VERIFIED`）。
- 最近成功/失败：以 REVIEWS/ 最新 verdict 与 parallel/ 报告为准；本轮隔离演练结果见 `channel/DRILL_PLAN.md` 与 `evidence/ZERO_COST_OPS_DRILL.txt`（13 passed，模拟非真实 E2E）。
- 心跳：`offline / NOT YET VERIFIED`——不得据此宣称通道已无人值守。
