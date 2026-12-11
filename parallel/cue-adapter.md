# Cue 单账号 Adapter 正式接入准备（2026-12-11）

状态：准备清单，未注入 Key、未调用真实 Manus、未改生产。Cue 仍 unverified，L1 FAILED、L2–L5 UNVERIFIED；连接器层直连成功 ≠ AMOS 正式闭环。

## 现有资产
- Adapter 已实现：`amos-hub-impl/app/adapters/manus_cue.py`（ManusCueAdapter，BaseAdapter 接口：discover_capabilities/agents、check_binding、authorize/revoke、health_check、submit、get_status、list_artifacts、collect_result、cancel、continue_task、stream_events；错误类 ManusAuth/RateLimit/API/Transport/Config）。
- 上游：Manus 官方 API `https://api.manus.ai`（/v2/），绑定默认 Agent `dTxmctzOmfzDs4dmjLqQ1N`（连接器层 agent.list 见 4 个 Agent、真实派发回收成功，仅连接器层证据）。
- 注册表：cue=rest/unverified/api_key，secret_ref=`env:MANUS_API_KEY`，submit verified=false；Coordinator 门控：submit verified + status configured/healthy 才派发；Worker 自动 poll/collect。
- 注入/验证脚本已备（R10.3 Fix3 隔离副本待 ChatGPT 独立复审，生产冻结）：VPS `/root/amos-cue-inject.sh`、`/root/amos-cue-verify.py`（700）；预检实跑停在「MANUS_API_KEY EMPTY」exit=2，未提交任务。

## 正式接入所需接口（验收口径）
1. 只读绑定证明：user.me + agent.list，确认绑定 Agent 存在且属该账号。
2. submit：正式 /coordinator/plan 派唯一 marker 低成本任务，状态文件防重复派发（重跑只续查）。
3. poll/collect：Worker 自动轮询回收，结果落 DB，adapter_turns/dispatches 恰好一次证据。
4. cancel / continue_task / list_artifacts：按 Adapter 接口逐项验（取消场景含在阶段6 E2E 要求内）。
5. 错误映射：401/403→Auth、429→RateLimit(retry_after)、传输失败→Transport，签名 URL 脱敏。

## 凭据注入步骤（须用户本人 + 独立验收后）
1. 前置：注入脚本独立复审 PASS + 用户批准生产注入（当前均未满足，勿提前）。
2. 用户在 Manus Developers 设置新建 API Key（名 amos-vps，与连接器 amos-cue 分开便于吊销，只显示一次）。
3. 用户在 VPS root shell 跑注入脚本，隐藏输入粘贴（不经聊天/不入文件/不进历史）。
4. 脚本自动：备份 .env/compose（600）→ 写 /opt/amos/.env（600）→ 只重建 api+worker → 健康检查 → 只读绑定证明 → 通过才翻注册表 verified/configured → 派 marker 任务 → Worker 回收 → 输出证据，日志 /root/amos-cue-verify.log。
5. 回滚：恢复注入前 env 备份重建 api/worker + Manus 设置页吊销 amos-vps。

## 验收用例清单（L1–L5）
- L1 绑定：user.me/agent.list 通过、绑定 Agent 匹配、注册表翻 verified/configured。
- L2 派发：/coordinator/plan 唯一 marker 任务提交成功、防重复（重跑不重派）。
- L3 回收：Worker 自动 poll/collect，结果与 DB 记录一致、恰好一次。
- L4 异常：错 Key 拒绝、429 退避、取消任务、Worker SIGKILL 后恢复（真实 Manus 与 SIGKILL 均仍 UNVERIFIED）。
- L5 E2E：与 ChatGPT Gateway 串联三次真实端到端（含 Artifact 下载 + 取消），阶段6口径。

## 缺口/待决
- 注入脚本复审未过、生产注入未授权——今日落地版只能到「一键注入就绪」，不能宣称 Cue 正式闭环。
- 多账号暂缓；小豆/Today/Hark 无官方入站 API，维持 Manual Handoff，不模拟接入。
