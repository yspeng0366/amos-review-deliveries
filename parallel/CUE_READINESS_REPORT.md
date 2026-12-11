# Cue 闭环前置核查报告（并行准备车道，非生产）

状态：**准备就绪到「注入前最后一步」**；Cue 仍 unverified，L1 FAILED、L2–L5 UNVERIFIED，整体 PARTIAL / Cue 真实闭环 BLOCKED（未注入 Manus Key，注入须用户点头）。本车道未注入密钥、未调用真实 Manus API、未建 Cue 任务、未改生产、未部署。
实现 SHA：`617368a0d5fc0a0d89f5b97800ab65ddb3fc5031`（amos-fix-wt 当前版，与 PG 补跑/集成验证同一版）。
证据：`evidence/cue_readiness_tests.txt`（原始输出）、`evidence/MANIFEST_CUE_READINESS.sha256`。

## 1) Manus Adapter 现状核查

代码完整度（实现仓当前版实读）：
- `app/adapters/manus_cue.py` 809 行，BaseAdapter 全接口已实现：discover_capabilities/agents、check_binding、authorize/revoke、health_check、submit、get_status、list_artifacts、collect_result、cancel、continue_task；`stream_events` 明确抛 UnsupportedCapability（无 webhook 接收端，走轮询，如实标注非假装）。
- 安全设计：只绑一个预绑定 Cue Agent（config `agent_task_id`，任务 dict 不能改派）；凭据只走 `secret_ref=env:MANUS_API_KEY` 请求时解析，`vault://` 无解析器明确拒绝不假装；Key 只进请求头、不入 URL/日志/错误信息；不跟随重定向；签名 URL 脱敏、附件只留文件名+类型、Agent persona 不外泄。
- 状态映射保守：`stopped` 不自动算成功/取消；succeeded 须生命周期事件闭合本轮+实际运行证据，无证据记 unknown 并保留回复不冒认；waiting 态保留 kind。
- submit 不自动重试：超时/断连记 `outcome_unknown`，靠回读对账不盲重发；turn 上下文落 DB turn_store，重启后归属不丢；派发幂等由 TaskService dispatch record 保证。已知限制（如实）：Adapter 本身无服务端幂等，重复 submit() 会重复发 sendMessage，恰好一次靠 dispatch record+verifier marker 对账，是 best-effort 非 exactly-once 保证。
- 注册表 seed：cue submit verified=false、status unverified；Coordinator 门控要求 verified+configured/healthy 才自动派发（先有鸡先有蛋由注入 verifier 的 provisional 流程解，见 §2）。

链路本地/mock 实测覆盖（本轮实跑，原始输出见 evidence）：
命令：pytest -q -rs tests/test_manus_adapter.py tests/test_coordinator.py tests/test_queue_worker.py tests/test_adapters.py tests/test_r2_worker_queue.py tests/test_m21de_credential_security.py tests/test_r1_regressions.py tests/test_m21dc_e2e.py tests/test_r11_faults.py tests/test_m21dd_real_api.py
结果：**130 passed, 1 skipped, EXIT=0**（37.32s）。skip 的 1 项即真实 Manus E2E harness（`test_m21dd_real_api.py`，双门控 AMOS_REAL_MANUS=1+环境有 Key 才跑，本轮正确跳过，未调用真实 API）。
覆盖面：Adapter 44 测（mock HTTP 全接口+错误映射+状态证据规则）、凭据安全 10 测、R1 回归 18 测、Coordinator 8 测（含 mock 端到端 plan→子任务→派发→汇总 aggregate_status/summary）、Worker/队列 7 测（poll/collect、requeue 恢复、outcome_unknown 不重派）、M2-1D-C E2E 9 测、R11 故障注入 12 测。任务 API→Coordinator→Adapter(mock)→Worker 回收→持久化→汇总全链在本地/mock 下有实测覆盖；PG 持久化当前版已由 PG 补跑 PASS（矩阵 27+集成链 2，复审 d3b910e）。

缺口清单（注入前关不掉的，如实）：
1. 真实 Manus API 从未经 AMOS Adapter 调用（连接器层 2026-12-10 直连成功≠AMOS 闭环）；真实响应字段/状态词与 mock 假设可能有偏差，L1 绑定证明就是为此设的第一道。
2. cancel / continue_task / list_artifacts 只有 mock 覆盖，真实行为未验（L4/L5 验）。
3. 派发消耗 Manus credits、是否同时扣 Cue App 周额度，官方未文档化（seed 已标注）；首次真实派发须记录 credits 前后值。
4. exactly-once 为 best-effort（见上），真实网络下 outcome_unknown 对账路径未实测。
5. Worker SIGKILL 后真实恢复未验（L4，仍 UNVERIFIED）。
6. `parallel/cue-adapter.md` 中「注入脚本复审未过」已过时（见 §2 Rev6 PASS），以本报告为准。

## 2) 注入脚本 R10.3 Fix3 状态核对

- 正本：交付仓 `lane-d/amos-cue-inject.sh`（sha256 `5d2253140cf5d84c88119332aa6c3d14e51146a8418b5f0f34d8ea778a271043`）、`lane-d/amos-cue-verify.py`（sha256 `c8e347eb2ff2fd26a6243df87617549e91bdf9cf416dc4c0d3e216bcad8b879c`），本轮实算与 Rev6 清单一致。本地隔离副本 `~/workspace/amos-r10.3-fix3/` SHA256SUMS 全 OK（旧版存档，正本以交付仓 lane-d 为准）。
- 复审状态：泳道 D 六轮迭代，**Rev6 复审 PASS（限定范围）**（`REVIEWS/LANE_D_CUE_REVISION6_REVIEW_20261211.md`）：provisional 期 verified=false 机器可读、Hub 原子 CAS transition+全写入口行锁 claim、模糊响应观察态对账、退出码精确传递（3 回滚/4 waiting/5 outcome_unknown/6 回滚失败）、脚本行为+故障注入测试齐。脚本独立复审这一前置**已满足**；剩唯一前置=用户批准注入。
- 设计要点（复审已核）：Key 隐藏输入只走 stdin 不进 argv/env/历史/日志；.env 类型/owner/mode/符号链接检查+O_NOFOLLOW；原子替换 600+fsync+备份 600；只重建 api+worker+健康检查；verifier 状态机 intent→provisional→submitting→planned→done|failed 原子落盘+flock，marker 先落盘，submitting 不确定永不自动重 POST；验收须 DB 恰好一次证据（1 delivered turn+1 completed dispatch+结果 marker）才翻 verified/healthy；终局失败 revert 注册表并回读。

注入后第一步验证动作清单（只列动作，本车道未执行）：
1. 用户在 Manus Developers 新建专用 Key（名 amos-vps，与连接器 Key 分开便于吊销，只显示一次）。
2. 用户本人 VPS root shell 跑 inject 脚本、隐藏输入粘贴（不经聊天/文件/历史）。
3. 脚本自动：备份→写 env(600)→只重建 api+worker→健康检查→只读绑定证明（user.me+agent.list，绑定 Agent 须在账号内，不匹配即中止）→provisional（verified=false）→派唯一 marker 低成本任务→Worker 自动 poll/collect→DB 恰好一次证据核验→全过才翻 verified=true/healthy。
4. 记录派发前后 credits 值（缺口 3）；保存 verifier 日志与状态文件路径作证据。
5. 任一步失败按退出码处置：3 自动回滚、4/5 保配置待恢复不重派、6 人工介入查回滚失败点。

## 3) Cue 真实闭环验收判据草案

什么算闭环（L1–L5，沿用 cue-adapter.md 口径，本报告细化证据要求）：
- L1 绑定：user.me+agent.list 通过、绑定 Agent 属该账号；证据=verifier 日志绑定段+注册表 provisional 快照（verified=false）。
- L2 派发：正式 /coordinator/plan 派唯一 marker 任务、重跑不重派；证据=parent/child task id、dispatch record 恰 1、AdapterTurn 恰 1 delivered。
- L3 回收：Worker 自动 poll/collect、结果含 marker、DB 与 API 读回一致；证据=GET /tasks/{id} 读回+turn/dispatch 计数+注册表翻 verified/healthy 的 CAS revision 记录。**L1–L3 全过=单账号真实闭环成立**，cue 才可标 verified。
- L4 异常：错 Key 拒绝、429 退避、cancel 真实生效、Worker SIGKILL 后恢复不重派；证据=逐项日志+状态读回。
- L5 E2E：与 ChatGPT Gateway 串联三次真实端到端（含 artifact 下载+取消）；证据=三次全链记录。L4/L5 为正式落地加固，不阻塞 L1–L3 闭环判定，但未过前整体仍标 PARTIAL。
- 失败回滚点：注入前 env/compose 备份（600）为回滚点一，恢复备份重建 api/worker；Manus 设置页吊销 amos-vps 为回滚点二；注册表 revert 回 unverified/verified=false 为回滚点三；outcome_unknown 时冻结重派、先回读对账，禁止盲重发。回滚后状态回到本报告基线（unverified、L1 FAILED 口径不变）。

结论：注入前能做的已做完——Adapter 代码完整、本地/mock 全链 130 passed、注入脚本复审 PASS 且哈希锁定、验收判据与回滚点成文。唯一阻塞=用户点头注入（+用户本人执行注入动作）。未改生产、未注入密钥、未调用真实 Manus、未建 Cue 任务。
