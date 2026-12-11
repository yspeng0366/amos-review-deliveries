# 演练计划与本轮隔离演练结果

依据任务书 §4 P2-4：一次「空闲→完成回写」演练 + 一次故障恢复演练。
本轮在**隔离模拟**中执行能做的部分（`channel/ops_drill_sim.py`，无网络/无凭据/不碰生产/不保存会话内容）；真实云电脑+ChatGPT UI 演练依赖用户登录初始化，状态 `NOT YET VERIFIED`，不得以模拟冒充 E2E PASS。

## 演练一：空闲 → 回写（模拟已跑）
idle 心跳 → 指针领取 claim → 唯一 run_id 提交一次 → 结果回读 → committed → running 清空。
真实版步骤（待登录后）：静态链路（只 claim 不发消息）→ UI 链路（唯一 run_id 发无害 WAKE_TEST、捕获可见响应）→ 回写链路（review commit + Muse 回读标 committed），三段各留时间戳与固定 commit。

## 演练二：故障恢复（模拟已跑，覆盖任务书 P1 验收四场景）
| 场景 | 模拟动作 | 预期 | 结果 |
|---|---|---|---|
| 重复指针 | 同 task 身份重放 | duplicate_ignored，不二次执行 | PASS |
| watcher 崩溃 | 提交后丢弃进程状态、从落盘看板恢复 | running 任务可见、已处理集不丢、已完成不重执行 | PASS |
| 人工重放 | 新 run_id、attempt+1 重放 in-flight | 只提交一次、只 commit 一次 | PASS |
| ChatGPT 登录失效 | 心跳 login_required 时来任务 | 任务排队不丢、不发送；重登录后继续 | PASS |
| SHA 不匹配 | 指针 SHA 与交付不符 | fail closed、不提交、记 SHA_MISMATCH | PASS |
| GitHub 暂时不可用 | push 前两次失败 | 有界重试（≤5）后成功 | PASS |

## 原始证据
`evidence/ZERO_COST_OPS_DRILL.txt`：13 passed, 0 failed（Python 3.12.3，`python3 channel/ops_drill_sim.py` 可复现）。

## 未演练（诚实标注）
- 真实云电脑 watcher 常驻发现指针、真实 ChatGPT UI 提交/响应捕获、真实断网恢复：均待用户登录初始化后按任务书 §4 P0 最小闭环三步执行，本轮未做、不宣称通过。
