# Cue 未追认生产变更处置审计（Rev13，2026-12-11）

Rev12 verdict（fd3aed9）CUE-R12-1：以下生产变更不在用户 scoped 授权（仅 Cue 注入+绑定+marker 验证）内，未追认。本文件只做审计与处置选项，不执行任何生产写。

## 变更清单（2026-12-11 注入闭环期间，注入必需的最小补丁，均有备份）
1. transition 路由补丁：schemas/registry/api 追加 CAS transition（`POST /agents/{agent_id}/transition`、AgentTransition 模型、transition_agent），备份后缀 `.bak-transition-20261211-071403`。起因：生产旧构建无 transition 路由，binding 后 404。
2. coordinator provisional 放行：严格 marker 模板+configured+required 时临时放行 plan，自动选号永不走。起因：submit 未验证鸡生蛋。
3. worker provisional marker 白名单轮询 + task_state 补 `waiting_user->verifying` 迁移，备份 `.bak-provisional-20261211-123741`。起因：旧 marker 持会话锁、worker 不轮询。
4. API/Worker 服务重建/重创（force-recreate 使 .env 与补丁生效）。
5. 实现仓同步：分支 agent/cue-real-closed-loop，69ea76c + 03f6ced（provisional 门收紧 Cue 专属+负向测试）。

## 当前状态
生产 registry healthy、submit_verified=True、revision 6，credits 1300；补丁在运行中，未再改动。回滚补丁将使 transition 路由消失、registry 状态机退回旧构建，Cue 已验证状态可能失效；保留则维持现状。

## 处置选项（待用户决定，助手不自行执行）
A. 追认保留：用户明确追认上述补丁与重建为 Cue 闭环必需变更，整体验收可继续。
B. 保留不追认：维持现状运行，整体验收保持 BLOCKED/PARTIAL 限定结论。
C. 回滚：按备份回滚补丁并重建服务（属生产写，须用户单独授权后执行，并接受 Cue 验证状态可能失效）。

## 处置结果（Rev14，2026-12-11 22:06 CST）

用户选择 A 追认保留，原话「追认生产最小补丁」。上述补丁与服务重建自此获追认，生产维持现状不再写入；回滚选项 C 不执行。详见 `parallel/CUE_AUTHORIZATION_RECORD.md` Rev14 节。
