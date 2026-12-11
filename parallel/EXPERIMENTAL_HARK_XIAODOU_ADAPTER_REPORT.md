# 小豆/Hark 自研实验车道适配器报告（离线第一步）

- 授权：用户 2026-12-12 01:51 CST「自研吧，到时候我登录小号就行了」——自研适配器、单小号、登录步由用户本人完成；主号不进叠号/不进实验车道。
- 依据：`parallel/DIEHAO_AUDIT_REPORT.md` 协议情报（仅端点形状，未复制第三方代码）：Hark REST（/api/conversations/main、/api/sync/poll、/api/messages/send、/api/billing/summary）；小豆 Android 客户端式 chat/completion 流式端点。
- 实现：amos-hub-impl 分支 `agent/experimental-hark-xiaodou` commit `97dc9ff`，新增 `app/adapters/experimental_unofficial.py` + `tests/test_experimental_unofficial.py`。
- 状态：**PARTIAL / 离线**。未接 coordinator/registry/生产，`BLOCKED_AGENTS` 口径不变；未登录任何账号、未发任何真实请求；能力全部 `verified=False`。

## 设计（复用 Cue 已验证纪律）

- 单小号 pin：构造期强制 `account_kind="disposable"` + 非空 `account_label`，主号/未 pin 直接拒绝。
- 会话零经手：config 只带 `session_env`（变量名）或 `session_file`（路径，强制 0600）；值请求时解析，永不入日志/返回值/仓。
- Fail-closed：无 transport 或无会话（`awaiting_user_login`）时 submit 返回 failed 且可证明未发送——登录步停在用户一键登录，助手不代登录。
- 恰好一次：同 task_id 重复 submit 抑制不重发；transport 失败/5xx → `outcome_unknown` 永不自动重试，恢复只走只读 poll；429 failed 不重试；401/403 auth_rejected。
- 成功需证据：marker 任务须助手回复与 marker 精确相等；普通任务须 terminal 状态+助手回复；terminal 无回复 → unknown，绝不假成功。
- cancel/continue/stream/webhook 一律 UnsupportedCapability，不伪装。

## Marker 闭环方案（待用户登录小号后执行）

1. 用户在小号登录 Hark / 小豆（各自独立，一次一个），会话落 0600 文件或 env，助手只验文件权限与 health，不读值。
2. `build_marker_objective(agent)` 生成 `[AMOS-HARK-VERIFY-<12hex>]` / `[AMOS-XIAODOU-VERIFY-<12hex>]`，单任务串行派发。
3. 只读 poll 收口，marker 精确匹配才算 succeeded；三路对账（本地 ledger / provider 回复 / 全局计数增量）后推仓送审。
4. 任一步异常停批，不换号、不重发、不碰主号；实验结论与正式 BLOCKED 口径分开标注。

## 验证

- `pytest tests/test_experimental_unofficial.py tests/test_adapters.py -q` → **19 passed**（原始输出 `evidence/experimental_hark_xiaodou_tests.txt`）。
- 覆盖：主号拒绝、未 pin 拒绝、无 transport fail-closed、待登录 fail-closed 且零调用、marker 精确匹配成功、marker 未见不成功、重复 submit 抑制、transport 失败 outcome_unknown 不重试、5xx/429 分流、auth 拒绝、session_file 0600 强制、能力 unverified、会话值不泄漏。
- Cue 第四批并行未干扰：本车道用独立 worktree/分支，交付仓仅新增本报告与证据。

## 风险与未做

- 非官方协议：平台改版即断、账号风控、ToS 风险自担；只作可丢弃实验车道，不进正式验收口径。
- 真实端点形状/鉴权头/流式解析未经真实账号验证，登录后首轮 marker 可能需按实测修正 transport 层（适配器契约层不变）。
- 未做：真实登录、真实派发、coordinator 接线、生产部署——均须后续单独授权与复审。
