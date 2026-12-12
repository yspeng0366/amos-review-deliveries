task_id: hark-stageB-plan-20261212
delivery_sha: 2fa8ebd654be973d758c1ee9073174c66bda52dc
review_round: 1
run_id: run-hark-stageB-plan-20261212-r1-review-1
verdict: REVISE
next_action: 补齐真实 transport 实施前的离线验收门：明确端点/认证形态/请求与响应 schema、秘密注入及进程日志隔离、超时与 unknown 状态、单次发送幂等和 poll 行为，并给出离线测试证据；这些完成前不得进入真实账号步骤。

# Hark Stage B operation plan — round 1 review

## 固定审查对象
- Delivery commit: 2fa8ebd654be973d758c1ee9073174c66bda52dc
- Artifact: parallel/HARK_STAGEB_PLAN_20261212.md
- Manifest: evidence/MANIFEST_HARK_STAGEB_PLAN_20261212.sha256
- Hashcheck: evidence/hark_stageB_plan_20261212_hashcheck.txt
- Dispatch input: evidence/hark_stageB_plan_dispatch_input.md

## Verdict
**REVISE — plan review only; no Stage B execution clearance.**

方案边界意识较好，但在“transport 尚未实现”的前提下，仍直接把真实账号单标记作为下一操作步骤，缺少必须先完成的离线 transport 验收门。该缺口是执行前置条件，不是文档措辞问题。

## Positive findings
1. 明确 Stage A 仅为截图实证等级，平台级绑定 unverified，没有把 Stage A 夸大为 fully verified。
2. 明确离线适配器当前只是 send/poll/health + Bearer 的假设，未经真实账号验证，transport 未实现且 fail-closed。
3. 设置单标记、180 秒总窗口、15 秒轮询、最多 12 次、超时 unknown 不重发、回复逐字相等的判据。
4. 明确停止条件，异常即停、不重试、不换号；生产接线另行授权。
5. 声明会话值不进入对话、台账、仓库或证据，并将会话文件权限设为 0600；这些是正确方向，但还需要可审计的具体实现约束。

## Blocking findings
### B1 — transport 未实现，却缺少离线实现/验收 gate
方案前提明确写明 transport 未实现。步骤 2 只在真实形态与 Bearer 假设不一致时要求修改适配器并离线复审；若形态恰好一致，流程会直接进入步骤 3 的真实账号 marker 发送。这样绕过了 transport 本身尚未实现、未经离线验证的事实。

在任何真实账号登录或 marker 发送之前，必须先完成并审查：
- send/poll/health 的精确 endpoint、HTTP method、认证载体及请求/响应 schema；
- 连接错误、非 2xx、畸形响应、空响应、重复/迟到回复的处理；
- 180s deadline、15s poll 间隔、最多 12 次的可验证实现；
- 单次发送幂等边界：超时/连接中断/响应丢失时不得隐式重发；unknown 状态只能只读查询或人工裁定；
- transport 失败时 fail-closed，且无旁路/自动重试。

### B2 — 会话秘密的输入与进程边界未定义
“用户经一次性表单落 0600 文件，助手只验权限与存在性，不读原文”是目标性描述，但没有说明表单/写入工具如何避免秘密进入 shell history、命令参数、进程列表、调试日志、崩溃转储、临时文件或备份，也未说明文件属主、目录权限、符号链接/覆盖处理、生命周期和销毁验证。需给出具体安全写入与读取边界；审查日志只记录元数据，不记录秘密值或可逆派生值。

### B3 — 形态核对的可观察字段与授权主体需收窄
“用户登录小号，助手只读核对域名/显示名”应限定为用户在场、用户本人完成登录；审查者不得接收密码、验证码、cookie 或 token。记录应只包含允许核验的公开域名/显示名及时间，不保存浏览器存储或完整页面状态。若需读取会话形态，应由用户本人在本机完成并仅输出非秘密的结构描述。

## Required revision
1. 增加明确的 preflight gate：transport 未实现/未通过离线验收时，不得开始真实账号步骤；无论真实形态是否恰好匹配 Bearer 假设，均适用。
2. 给出 transport contract、离线测试矩阵及原始测试输出/退出码；覆盖超时、响应丢失、迟到回复、重复调用、畸形响应、认证失败及 fail-closed。
3. 具体化秘密输入、文件权限、读取进程、日志脱敏、文件清理及验证方法；严禁把秘密放入聊天、Git、dispatch、环境变量明文或命令行参数。
4. 将执行步骤写成 gated checklist：本轮方案 PASS 不自动授权执行；真实账号/会话/marker 步骤仍须用户在当场明确确认并由用户本人完成登录与秘密输入。
5. 保留 Stage A 分级结论，不得将平台级任务/会话绑定 unverified 改写为 fully verified。

## Review scope
本结论只审查 Stage B 操作方案文档，不审查或实现 transport，不访问 Hark，不读取任何真实账号/会话值，不发送 marker，不连接生产或 Cue。
