# Cue 注入 scoped 授权记录（可审计）

- 授权人：用户本人（本对话）。
- 原始授权：2026-12-11 18:55 CST，用户在「先 Cue 注入做真实闭环」与「都做」两选项中明确选择前者。
- 确认记录：2026-12-11 21:02 CST，用户确认「确认授权记录并补证据」，同意将上述授权记为正式 scoped 记录并补充 provider 证据送审。
- 授权范围（scoped）：仅 Cue（Manus）单账号 API Key 注入 AMOS 生产 VPS、binding 验证、唯一 marker 任务真实闭环验收（派发→Worker 回收→registry 翻 verified）及为此所需的最小生产补丁。
- 明确排除：生产接线（Gateway 多副本部署等）未授权；不重复注入；后续凭据处理/生产写/部署仍须单独明确授权。
- 执行结果引用：marker `AMOS-CUE-VERIFY-d92cc3f9e442`，registry healthy/submit_verified，见 `parallel/CUE_REAL_CLOSED_LOOP_REPORT.md` 与 `evidence/cue_provider_evidence.json`。
- 钥匙明文未进聊天、报告与日志；本记录不含任何凭据。
