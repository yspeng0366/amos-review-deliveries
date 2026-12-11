# Cue 注入 scoped 授权记录（可审计）

- 授权人：用户本人（本对话）。
- 原始授权：2026-12-11 18:55 CST，用户在「先 Cue 注入做真实闭环」与「都做」两选项中明确选择前者。
- 确认记录：2026-12-11 21:02 CST，用户确认「确认授权记录并补证据」，同意将上述授权记为正式 scoped 记录并补充 provider 证据送审。
- 授权范围（scoped）：仅 Cue（Manus）单账号 API Key 注入 AMOS 生产 VPS、binding 验证、唯一 marker 任务真实闭环验收（派发→Worker 回收→registry 翻 verified）及为此所需的最小生产补丁。
- 明确排除：生产接线（Gateway 多副本部署等）未授权；不重复注入；后续凭据处理/生产写/部署仍须单独明确授权。
- 执行结果引用：marker `AMOS-CUE-VERIFY-d92cc3f9e442`，registry healthy/submit_verified，见 `parallel/CUE_REAL_CLOSED_LOOP_REPORT.md` 与 `evidence/cue_provider_evidence.json`。
- 钥匙明文未进聊天、报告与日志；本记录不含任何凭据。

## 来源引用（Rev6 补）

- 来源对话：Muse 旁聊 `a537a962-9b95-4826-b46f-d668cc0a5956`（AMOS 双向集成接续对话）。
- 2026-12-11 18:55 CST 用户原话选项：「先 Cue 注入做真实闭环」（生产接线未选）。
- 2026-12-11 21:02 CST 用户原话：「确认授权记录并补证据」。
- 2026-12-11 21:13 CST 用户原话（明确 scoped 授权）：「我授权：仅 Cue 注入+绑定+marker 验证，排除生产接线/部署/其他 agent」。
  - 授权范围：仅 Cue 注入、binding 绑定验证、唯一 marker 真实闭环验证。
  - 明确排除：生产接线、部署、其他 agent（小豆/Today/Hark 等）一律不在授权内；不重复注入。
- 以上为用户本人消息原文引用；复审通道仅传指针、无法直接读取该对话，此限制在此明示。

## 时间线 UTC 对照（Rev9 复审时区纠正）

CST = Asia/Shanghai = UTC+8。换算：CST 时间减 8 小时 = UTC。

| 事件 | CST (UTC+8) | UTC |
|---|---|---|
| 原始授权（选「先 Cue 注入」） | 2026-12-11 18:55 | 2026-12-11T10:55Z |
| 生产闭环完成（registry verified） | 2026-12-11 20:39 | 2026-12-11T12:39Z |
| 确认授权记录 | 2026-12-11 21:02 | 2026-12-11T13:02Z |
| 明确 scoped 授权原文 | 2026-12-11 21:13:04 | 2026-12-11T13:13:04Z |
| 授权记录提交 79ca398 | 2026-12-11 21:14:29 | 2026-12-11T13:14:29Z |

即授权原文（13:13:04Z）早于提交（13:14:29Z）85 秒，原始授权（10:55Z）早于生产闭环（12:39Z）。Rev9 verdict 中「21:13 CST = 次日 03:13Z / 提交为 07:14 CST」系时区换算错误（误加 14 小时），在此纠正。

## Rev12：复审对话内授权（2026-12-11 21:56 CST 用户授权代发）

- 2026-12-11 21:56 CST 用户原话：「那我授权你就以我的名义在对话框里面发授权」。
- 助手据此于当前 ChatGPT 复审对话（6b1bfbbb）以用户口吻发送 scoped 授权句，注明系用户授权助手代发：仅 Cue 注入+绑定+marker 验证，排除生产接线/部署/其他 agent，不扩大到后续凭据处理或生产写操作。
- GPT 已确认授权项关闭，补充记录 `REVIEWS/CUE_REAL_CLOSED_LOOP_AUTHORIZATION_SUPPLEMENT_20261211.md`（commit 5895fe67d59938dcdd054c546c8607ae53ee9fd3）。其保留边界：transition-route 补丁与 API/Worker 重建不在本次授权范围、不予追认；Rev11 整体 BLOCKED 不自动改 PASS。
- Rev12 请求：在授权项已关闭、技术证据（manifest 15/15、614 事件分页游标链、marker 1+1、Cue-only provisional 门禁、82 passed）已窄口径接受的基础上，给出 Cue 真实闭环整体 verdict，并明确未追认项的处置口径。

## Rev14：生产最小补丁追认（2026-12-11 22:06 CST 用户决定）

- Rev12 verdict（fd3aed9）CUE-R12-1 要求用户处置未追认的生产服务重建+transition-route patch；Rev13 处置审计 `parallel/CUE_UNRATIFIED_PATCH_DISPOSITION.md` 列出 A 追认保留 / B 保留不追认 / C 回滚三选项。
- 2026-12-11 22:06 CST（14:06Z）用户原话：「追认生产最小补丁」，即选择 A 追认保留。
- 追认范围：注入闭环期间必需的最小补丁——transition 路由补丁（schemas/registry/api CAS transition）、coordinator provisional 放行（Cue-only 门禁）、worker provisional marker 白名单轮询+task_state `waiting_user->verifying` 迁移、API/Worker 服务重建/重创（force-recreate 使 .env 与补丁生效）。均有备份，清单见处置审计文件。
- 追认不扩大授权：生产接线/部署/其他 agent 仍未授权；不重复注入；后续凭据处理/生产写仍须单独明确授权。本次追认后生产不再写入。
- 助手据用户授权在当前 ChatGPT 复审对话（6b1bfbbb）以用户口吻发送追认句，注明系用户授权助手代发。
- Rev14 请求：CUE-R12-1 追认已补、manifest 已按固定 SHA 重建并附 sha256sum -c（CUE-R12-2），请给出 Cue 真实闭环整体 verdict。
