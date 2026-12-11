# 零费用正式通道运维手册（OPS_RUNBOOK）

依据任务书 §4 P1「交付与运行运维」。边界：不改生产、不注入密钥、不付费、不保存会话内容/认证材料。

## 1. 失败分类与重试规则

| error_code | 场景 | 自动重试 | 上限/退避 | 终局动作 |
|---|---|---|---|---|
| `LOGIN_REQUIRED` | ChatGPT 登录失效/未登录 | 否（不绕登录/MFA/CAPTCHA） | — | 任务留 pending，心跳=login_required，通知用户本人重登录后自动续跑 |
| `UI_TIMEOUT` | 提交后无可见响应 | 是，同 run 不重发消息；先查会话是否已有响应 | 查 3 次，间隔 1/2/4 分钟 | 仍无 → failed，人工决定新 run_id 重放 |
| `UI_STRUCTURE_CHANGED` | 页面结构变化，定位不到输入/发送 | 否 | — | failed + 截图/结构摘要（不含会话内容）留证，修 runner 后新 run_id 重放 |
| `GITHUB_UNAVAILABLE` | 读指针/写回写失败、push non-fast-forward | 是 | 最多 5 次，退避 30s→60s→120s→240s；non-ff 先 fetch/rebase 只重放本车道文件 | 仍失败 → degraded，任务状态不推进，不冒充已回写 |
| `SHA_MISMATCH` | 指针 delivery_sha 与拉取内容不一致/文件缺失 | 否，fail closed | — | failed，不提交 ChatGPT；由生产者发新指针（新 review_round） |
| `DUPLICATE_TASK` | 同 task_id+delivery_sha+review_round 重放 | 否 | — | 忽略并记审计 `duplicate_ignored`，不产生第二次执行 |
| `WATCHER_OFFLINE` | 云电脑离线/进程死 | 进程守护自动拉起 | 拉起后先恢复状态再领取新任务 | 超 15 分钟未恢复 → 人工重启（见 §3） |
| `RESULT_UNVERIFIABLE` | 回写 commit 回读不到/run_id 对不上 | 是（只读回读） | 3 次，间隔 1 分钟 | 不标 committed，标 failed 待人工核对 |

通则：重试只对**无副作用或幂等**动作自动做；已提交 UI 的消息永不自动重发（防重复执行），重发必须走新 run_id 人工重放。每次重试 attempt+1 并写审计。

## 2. run 最小审计记录格式

每个 run 一条（JSON Lines 或指针字段，二选一保持一致），只记索引不记内容：

```json
{"run_id":"run-0001","task_id":"drill-001","delivery_sha":"<40hex>","review_round":1,
 "attempt":1,"claimed_at":"ISO8601","submitted_at":"ISO8601|null",
 "finished_at":"ISO8601|null","status":"claimed|submitted|replied|committed|failed",
 "result_ref":"<review_commit_sha|null>","error_code":"<上表|null>"}
```

禁止字段：会话正文、cookie、token、密码、local storage、账号凭据。响应只记状态与 result_ref，摘要如需留存只留固定格式 WAKE_ACK 类无害响应。

## 3. 人工恢复操作手册（每种都保证幂等）

1. **重新登录**：用户本人在云电脑指定浏览器 profile 完成登录（助手不经手凭据）。恢复判据：心跳由 login_required → idle，且 pending 中最旧任务被领取。幂等性：登录本身无副作用；排队任务按 task 身份去重，只执行一次。
2. **重启 watcher**：停进程 → 确认无 running 或 running 已落盘 → 拉起 → watcher 先读仓内指针+本地已处理集恢复，再领取新任务。幂等性：已 committed 的 task 在已处理集内，重启不重执行；崩溃时 in-flight 的 run 不自动重发，进人工判定（查会话有无响应 → 补回写，或新 run_id 重放）。
3. **重放同一 task**：仅当确认上一 run 未产生可见响应/未回写时允许；用**新 run_id**、attempt+1，task_id/delivery_sha/review_round 不变。幂等性：消费端按 task 身份只认第一条 committed，后到结果记 `duplicate_ignored`。
4. **创建新 run_id**：格式全局唯一（时间+随机或递增序号均可），旧 run 审计记录保留不删；新 run 引用同一 task 身份。禁止复用旧 run_id 改写历史。
5. **GitHub 写冲突**：fetch → 只 rebase/重放本车道文件 → 回读远端 SHA 确认；禁止强推、禁止顺带推他人未推提交。

## 4. 备份 / 恢复口径

- **审计真相 = 交付仓**（指针、交付、REVIEWS 回写、审计记录都在仓里，Git 历史即备份）。
- 云电脑本地状态（SQLite/缓存/已处理集）是**可重建缓存**，不得成为唯一任务真相；重建方法：从仓内指针+REVIEWS 回写重算已处理集。
- 本地状态丢失的恢复：重建已处理集后 watcher 才可领取新任务；重建完成前心跳=degraded，不领取（防重复执行）。
- 浏览器 profile 只由用户登录维护，不备份/导出会话材料；profile 损坏 = 重新登录流程。
- 恢复验收：模拟本地状态全删 → 重建 → 已 committed 任务不重执行、pending 任务不丢（演练见 DRILL_PLAN）。
