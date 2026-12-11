# P1-B 额度/冷却感知选号（Mock）

任务书 `REVIEWS/DIEHAO_AMOS_NEXT_TASKBOOK_20261211.md` 第 3 节的 Mock 实现。
纯内存策略层：不接真实账号、不抓额度、不含任何凭据字段、不改生产。

## 文件
- `quota_selector.py` — 数据模型 + 选号器（`quota_` 前缀，与 P1-A 同目录不冲突）
- `test_quota_selector.py` — stdlib unittest，覆盖任务书 7 项测试

## 数据模型 `AccountQuota`
`provider / account_id（非凭据身份标签，凭据形状直接拒绝）/ kind(primary|disposable|worker)
/ remaining / quota_unit / reset_at / cooldown_until / last_success_at
/ last_error_class / observed_at / source(mock|manual_entry|public_api|authorized_source)
/ confidence(0..1) / eliminated`

## 语义
- **known/unknown/stale**：`remaining/unit/observed_at` 任一缺失 = unknown，**不等于 unlimited**，默认剔除（`allow_unknown_quota` 显式开启才可用且排最后）；观测超过 `stale_after`、或观测在 `reset_at` 之前而现已过 reset、或观测时间在未来 = stale，默认剔除。reset 后不假定额度已恢复，须新观测（`update_quota`）才 known。
- **边界**：cooldown 在 `now == cooldown_until` 到期；stale 年龄 `> stale_after` 才 stale（等于仍 fresh）；reset 在 `now == reset_at` 起旧观测 stale。
- **主号固定**：primary 永不进自动轮换；自动选号只对 disposable/worker。显式 `pinned_account_id`（如钉主号）只选该号、不合格也不 fallback。
- **并发**：同账号串行互斥（reserve 原子）、跨账号 `max_parallel` 上限、已开始任务同 `task_id` 重选只回原分配不迁移。`peek_select` 只解释不占位。
- **失败分类**（`record_outcome`）：rate_limited→冷却（retry_after 优先）可换号；quota_exhausted→remaining=0、冷却至 reset（无未来 reset 用 fallback），reset 后无新观测仍 stale 剔除；auth_failed/forbidden→剔除至人工 `reinstate`；transient/provider_unavailable/network_pre_submit/timeout_pre_submit→短冷却可换号；invalid_request→任务侧失败、不冷却不换号；**submission_unknown / unknown_error→fail-closed，不换号不重发、占位保留，须 `reconcile_submission_unknown(confirmed_not_submitted=True)` 才解锁重选**；success→记 last_success_at、按 cost 扣 remaining。
- **排序**：known 优先 → reset 最早（先烧到期额度）→ remaining 最多 → confidence 最高 → 身份字典序（确定性）。
- **可解释/可审计**：每次选择返回全部候选的 `CandidateEvaluation`（eligible/quota_state/reasons 机器码）+ `reason_chain`；`to_audit_dict()` / `audit_log()` 为 JSON 可序列化记录，只含身份标签不含凭据。

## 运行测试
```bash
cd orchestration && python3 -m unittest test_quota_selector -v
```
