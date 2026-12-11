# Cue 真实闭环验收报告（2026-12-11）

状态：**L1–L3 PASS（单账号真实闭环成立），L4/L5 未验，整体 PARTIAL**。Cue 注册表已翻 `healthy`、submit verified。生产接线（Gateway 多副本等）仍未授权，不在本报告范围。

实现提交：`69ea76c04ca7d46f3fda69588f3b12f09cda83a2`（实现仓分支 `agent/cue-real-closed-loop`，基线 master `766a598`）。

## 全链证据（生产实测，2026-12-11 12:27–12:39 UTC）

- 注入：用户授权后经一次性表单通道提交钥匙（明文不进聊天/日志），注入脚本备份 env、写 `.env`、重建 api+worker，health 200。
- L1 绑定 PASS：binding check `health=healthy`，credential accepted，**Credits available: 1300**，bound agent visible in account；注册表 provisional `configured`、submit_verified=False。
- L2 派发 PASS：正式 `POST /coordinator/plan -> 201 status=planned selected=['cue'] problems=[]`；marker `AMOS-CUE-VERIFY-d92cc3f9e442`，parent `8e926a52c4f0452c9fb3201da77b9078`，child `86df8bc86be343f5be94714d5412315c`。
- L3 回收 PASS：child `succeeded`，结果含 marker 原文，provider_ref 为绑定 Agent 任务，证据 kind `manus_task`（task.listMessages 读回）；verify 状态 `phase=done`，`marker_in_result=true`，`db_evidence_ok=true`。
- 注册表终局：cue `status=healthy`，revision 6，verified_at 2026-12-11T12:39:39Z。
- 恰好一次：同一 marker 两条 child 记录（`86df8bc8…` 与恢复对账的 `6ab0ad0a…`）指向同一 provider 任务、同一完成时刻，为 unknown 后回读对账的重复记录，非二次派发；Manus 侧只产生一个任务。credits 前后均为 1300 口径（binding 时读数，marker 任务未见扣费读数变化；usage 为空，扣费口径仍未文档化）。
- unknown 处置实证：child 一度 `unknown`，流程冻结重派、回读对账后确认 succeeded，未盲重发。

## L4/L5

- L4 异常：错钥匙拒绝已实证（多次 401 invalid api key 自动回滚、registry revert）；429 退避、cancel 真实生效、Worker SIGKILL 真实恢复未验。
- L5 E2E：与 ChatGPT Gateway 串联三次真实端到端未做。
- 故整体仍 PARTIAL；L4/L5 为正式落地加固项。

## 途中修复清单（均已同步实现仓 69ea76c）

1. 粘贴翻倍/截断守卫、`.env` 双引号健壮编码（`$` 转义）、shell 环境 `unset MANUS_API_KEY` 防 compose 插值覆盖、容器内指纹对账。
2. verify 状态文件 failed 后须重置（旧错误回放问题）。
3. adapter 401 带响应体 code/message 入日志。
4. 生产旧构建缺 transition 路由：补 `AgentTransition` 模型、CAS `transition_agent`、`POST /agents/{agent_id}/transition`（实现仓已有同逻辑，生产为最小补丁）。
5. provisional 鸡生蛋：configured+submit 未验证时，仅严格 marker 模板+显式 required 可派发（coordinator+worker 双侧白名单），自动选号永不走 provisional。
6. worker poll-through：provisional marker 在 waiting/unknown 时继续 poll/collect；task_state 补 `waiting_user -> verifying`。
7. fake 模拟残留任务已清理（5 条 queued/running/approval_required 置 cancelled），防堵 worker。

## 回归

相关套件 `-k "coordinator or worker or manus or cue"`：70 passed / 4 failed / 2 skipped；4 项失败在无补丁基线同样失败（既有，非本次引入），原始输出见 `evidence/cue_closed_loop_tests.txt`。

## 边界

钥匙明文未进聊天、报告与日志；未读钥匙值。生产仅 Cue 注入与上述最小补丁；生产接线未授权未动。

## Revision 2（复审 r1 REVISE 修复）

实现提交更新：`03f6ced9d5d274fbda89bace172c50288eef1d96`。

1. provisional 门禁收紧为 Cue 专属：coordinator 与 worker 双侧均要求 `agent_id == "cue"`；新增负向测试 `tests/test_provisional_cue_only.py`（其他 configured 未验证 agent 经 plan 与 worker 均被拒，cue 放行），4 passed。
2. 回归红绿对账：r1 的 4 项失败系本地旧工作区状态污染；干净基线 `766a598` 同四项 4 passed（`evidence/cue_baseline_failures.txt`，含基线 SHA/命令/原始输出），补丁后干净工作区全套相关套件 **82 passed / 2 skipped exit=0**（`evidence/cue_closed_loop_tests.txt`）。r1 红输出已被本轮绿输出取代并在此说明，不再声称旧套件通过。
3. L1–L3 原始证据：`evidence/cue_l1_l3_raw.txt`（verify 状态、binding 日志、plan 响应、unknown 冻结、registry healthy revision 6、marker 任务行、health，均脱敏无凭据）。
4. 授权口径收窄：用户授权系对话中口头批准（2026-12-11 18:55 选「先 Cue 注入」），本交付无独立可审计授权记录，仅作 asserted 记录；后续凭据/生产动作仍须单独明确授权。

## Revision 3（复审 r2 BLOCKED 证据补齐）

- 最终能力读回：`agent_capabilities` 中 cue `submit verified=t`、`manual_handoff verified=t`（原始行见 `evidence/cue_l1_l3_raw.txt` 末段）。
- 双 child 对账：`6ab0ad0a…`（12:22:45Z 创建）与 `86df8bc8…`（12:27:30Z 创建）均 succeeded、同一 provider_ref、完成时刻相差 4 秒，为同一 provider 任务的两次 AMOS 记录（unknown 冻结后回读对账），非两次 provider 派发。
- child result 原始 JSON 已附（summary 含 marker、evidence kind `manus_task`、listMessages 读回说明）。
- 授权边界维持 r2 口径：本交付不声称可审计授权记录，不请求追认生产注入；仅请求对代码修复与 L1–L3 证据面作限定验收。生产状态保持不变，无新增生产动作。

## Revision 4（复审 r3 BLOCKED 补齐）

- scoped 授权记录：`parallel/CUE_AUTHORIZATION_RECORD.md`（原始授权 2026-12-11 18:55 先 Cue 注入、生产接线未授权；2026-12-11 21:02 用户确认记为正式 scoped 记录并补证据）。
- provider 侧证据：`evidence/cue_provider_evidence.json`（2026-12-11T13:02:44Z 经连接器只读拉取，脱敏，含各响应 sha256 与时间戳）。
  - `agent.list` 200：绑定任务 `dTxmctzOmfzDs4dmjLqQ1N` 在 4 个 agent 中恰出现 1 次。
  - `task.detail` 200：该任务 title=Cue Agent、status=stopped、updated_at=1796992573（与 marker 回收时刻一致）。
  - `task.listMessages` 200：50 条事件中 marker 恰出现 2 次——1 条 user_message（派发）+ 1 条 assistant_message（回收），exactly-once 成立；双 AMOS child（`6ab0ad0a…`/`86df8bc8…`）映射同一 provider 任务。
  - `task.list` 200：返回页 20 条常规任务无 agent 任务（该页 `has_more=true`，仅为该页结论，不作全账号穷举声称），与绑定 agent 任务模型一致。
- 生产保持不变：无重复注入、无新增生产写；本轮仅证据与授权记录补齐。

## Revision 5（复审 Rev4-r1 BLOCKED 补齐）

- provider 原始响应：`evidence/cue_provider_raw_redacted.json`，含 agent.list/task.list/task.detail/task.listMessages 四调用脱敏原始响应体、HTTP 状态、抓取时间、原始与脱敏后双 sha256/字节数；脱敏字段 email/about/owner/task_url/agent_profile/share_visibility 及 task.list 标题。listMessages 原始体可独立复算：marker user_message 恰 1 条、assistant_message 恰 1 条。
- 授权：用户原始授权与 21:02 确认均发生在 Muse 对话（用户本人消息），记录见 `parallel/CUE_AUTHORIZATION_RECORD.md`；复审对话仅收到指针、看不到用户原话，此为通道可见性限制，非授权缺失。请求按 scoped 记录作限定验收；生产不变、不重复注入。

## Revision 6（复审 Rev5-r1 BLOCKED 补齐）

- 全分页 exactly-once：`evidence/cue_provider_paginated_minimal.json`，task.listMessages 跟随 next_cursor 共 13 页（50×12+14=614 条，去重 614），marker 事件全史恰 2 条（user 1 + assistant 1）；每页 request_id/状态/原始 sha256 入档。
- 最小化脱敏：删除 Rev5 宽导出 `cue_provider_raw_redacted.json`（含无关历史与签名 URL，已从仓内移除并在此披露）；新导出仅事件索引（id/type/时间/指纹）与 marker 事件，无消息正文、无 URL、无无关历史。
- 授权来源引用补入 `parallel/CUE_AUTHORIZATION_RECORD.md`（对话 ID、用户原话、时间戳）；复审通道可见性限制明示。
- 生产不变、不重复注入。

## Revision 8（复审 Rev7-r1 补齐）

- 分页链可审计：`evidence/cue_provider_paginated_minimal.json` 更新为游标链版——13 页每页 input_cursor_sha256 与上页 returned_next_cursor_sha256 链接、request_id/状态/字节/原始 sha256、每页 event_ids 全集可复算 614 去重；marker 全史恰 user 1 + assistant 1。
- task.list 口径更正：20 条为分页首屏（has_more=true），不作账号级穷尽证明；绑定任务身份以 agent.list+task.detail 为准。
- 授权源：仍为 Muse 对话用户原话引用（见授权记录）；复审通道不可见原对话，请求限定验收或由用户在复审对话直接确认。生产不变、不重复注入。

## Revision 7（复审 Rev6/Rev7-r1 BLOCKED 补齐）

- 授权原文补齐：2026-12-11 21:13 CST 用户在对话明确授权原文「我授权：仅 Cue 注入+绑定+marker 验证，排除生产接线/部署/其他 agent」，已写入 `parallel/CUE_AUTHORIZATION_RECORD.md`（含时间戳、范围与排除项；来源对话 ID 同前，通道可见性限制明示）。
- 分页游标链可审计：`evidence/cue_provider_cursor_chain.json`，2026-12-11 只读重拉 task.listMessages 全分页 13 页（50×12+14=614，去重 614，marker 事件恰 2）；每页含 request_id/状态/响应 sha256+字节、输入游标 sha256 与返回 next_cursor sha256（相邻页哈希相等构成链，游标原文不入档）、该页全部 event ID（可复算并集与去重）、marker 事件 id/type/哈希。无消息正文、无 URL。
- task.list 口径修正：20 条仅为返回页结论（has_more=true），不作全账号穷举声称（见 Revision 4 段已改）。
- 生产不变、不重复注入、无新增派发；本轮仅只读证据与授权记录补齐。

## Revision 9 身份对齐与时区纠正（复审 Rev9-r1 BLOCKED 回应）

- 版本身份：本交付即 Rev9（指针 task `cue-real-closed-loop-rev9-20261211`，固定 SHA 79ca398）；报告内「Revision 7」段为该轮内容标题，与并行 Rev8 游标链合并后统一以 Rev9 送审，身份不一致在此对齐说明。
- 时区纠正：CST=UTC+8，21:13:04 CST = 2026-12-11T13:13:04Z，早于提交 13:14:29Z；原始授权 18:55 CST=10:55Z，早于闭环 12:39Z。完整对照表见 `parallel/CUE_AUTHORIZATION_RECORD.md` 末段。授权时序成立。
- 分页证据已被 Rev9 verdict 接受（13 页/614 唯一/12 游标链全对/marker 2）；task.list 页口径已修正并被接受。
- 生产不变、不重复注入、无新增派发。

## Revision 11（复审 Rev10-r1 BLOCKED 回应，身份对齐）

- 身份对齐：本轮交付为 Rev11（指针 task `cue-real-closed-loop-rev11-20261211`），报告/提交/指针统一 Rev11 标识；此前 Rev9/Rev10 标题错位在此关闭。
- 已被 Rev10 verdict 接受：时区纠正、分页游标链内部一致（13 页/614 唯一/marker 1+1）、manifest 15/15 独立复算、Cue-only provisional 门禁源码面。
- 生产矛盾澄清：所谓「生产未动」系其他车道（Stage/叠号 Mock 线）的边界声明，指那些车道未动生产；Cue 线经用户 scoped 授权（18:55 原始授权、21:13:04 CST=13:13:04Z 明确原文，见授权记录）实际执行注入+绑定+marker 并闭环，两者不矛盾。
- 授权源限制明示：用户授权发生在 Muse 对话，复审通道仅传指针无法读取原对话；本交付不声称仓内转录等同不可变导出。请求限定验收：代码门禁+证据内部一致性+时序成立；生产接线/部署/其他 agent 仍未授权，生产保持不变、不重复注入、无新增派发。
