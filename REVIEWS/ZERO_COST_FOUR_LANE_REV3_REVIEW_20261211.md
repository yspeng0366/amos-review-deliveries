# 零费用正式通道四车道 Rev3 复审

日期：2026-12-11  
固定交付 commit：`de175be0da9f6d5c7c7522b016b303a72e7be9bd`  
仓库：`yspeng0366/amos-review-deliveries`  
交付报告：`parallel/ZERO_COST_FOUR_LANE_REV2_REPORT.md`（Revision 3 节）

**Verdict：REVISE（A-2/B-4/B-5 的主要旁路已修复；A-2 的 decide_action() 纵深防御仍有 fail-open 缺口。P2 未部署，E2E NOT ACCEPTED）。**

## 1. 总结

Rev3 针对上一轮 A-2、B-4、B-5 提供了对应代码变更和新增回归测试：

- A-2：pending（attempt>=1）只允许 not_started submission；failed -> pending 要求从未提交证明原样保留；submitted/started/unknown 历史禁止回退。
- B-4：成功 finish 仅允许 replied -> done，并在 UPDATE 条件中原子检查 fencing、state、phase 和 lease。
- B-5：错误分类表成为自动重试上限，显式 retryable=True 不能放宽不可重试或未知错误。
- 新增 12 项针对性测试；交付记录显示在 Rev2 旧代码上 9 failed / 3 passed，合并全套 119 passed / EXIT=0，且使用 thread warning-as-error。

本次审查读取固定 SHA 的报告、源码、Schema、测试和交付日志；**没有在独立环境重新执行 119 项测试，也没有独立重算 manifest**。因此测试结果按交付证据引用，不表述为本次独立复跑。

| 项目 | Rev3 复审 |
|---|---|
| A-2 failed -> pending 状态转换 | PASS（validator/transition 范围） |
| A-2 decide_action fail-closed | PARTIAL / REVISE |
| B-4 finish 仅 replied -> done | PASS（隔离 ledger 范围） |
| B-5 retryable 上限 | PASS（隔离 ledger 范围） |
| B-3 租约有效性 | 沿用上一轮 PASS |
| C-1 并发迁移 | 沿用上一轮 PASS |
| D 运维文档/隔离模拟 | 沿用上一轮 PASS（仅文档/模拟范围） |
| P2 云电脑部署 / 真实 UI | NOT DONE |
| 总体 E2E | NOT ACCEPTED |

## 2. 已修复并可接受的项目

### A-2：submitted 历史不再通过 failed -> pending 重开

`validate_pointer()` 对 pending 且 attempt>=1 要求 submission 存在且 phase 为 not_started；`validate_transition()` 的 failed -> pending 只接受从未 claim 的初始状态或 `_has_not_submitted_proof(old)`，并要求 submission 记录原样保留。Schema 的 pending phase 约束同步收紧为 not_started。合法的 not_started + retryable failure 路径仍保留。

这修复了上一轮指出的 submitted -> failed(retryable=true) -> pending 自动重发路径。

### B-4：成功 finish 只能从 replied 进入 done

`TaskLedger.finish()` 成功分支先检查 phase == replied，且 SQL UPDATE 同时要求 fencing、state='claimed'、phase='replied'、lease_until > now。Rev3 新测试验证 claimed_not_submitted、submission_started、submitted 均拒绝且状态不变，replied 成功完成。

### B-5：retryable=True 不能扩大重试权限

当前 retry 计算为 taxonomy allowlist 与调用方显式值的交集。显式 False 可收紧；显式 True 无法把 SHA_MISMATCH、RESULT_MISMATCH 或未知错误变成可重试。新增负例覆盖这些错误并验证无 next_retry_at、不能再次 claim。该项在隔离 ledger 范围 PASS。

## 3. 尚存问题

### A-3：decide_action() 对缺失/无效 not_started proof 仍可能返回 EXECUTE（P1）

文件：`channel/validate_pointer.py::decide_action()`。

当前逻辑：
- 先跳过已见 dedup key；
- 非 pending 状态跳过；
- 对 pending 仅在 submission.phase 存在且不等于 not_started 时返回 SKIP_SUBMITTED_HISTORY；
- 其余情况返回 EXECUTE。

因此，当一个 pending 指针的 attempt >= 1，但 submission 缺失、submission 不是 dict、submission.phase 缺失，或 phase=not_started 但 evidence/attempt_id 不完整时，`decide_action()` 仍可能返回 EXECUTE。单独调用时，它没有落实自己的注释所述“pending after attempt 必须具备 not_started proof”的 fail-closed 纵深防御。

`validate_pointer()` 的确会拒绝这些无效指针；若所有调用路径都严格保证先完成完整校验，再调用 decide_action，则主路径可被前置校验挡住。但 Rev3 将 decide_action 明确描述为“即使 slipped past validation 也不执行”的纵深防御，因此其自身应独立 fail closed，而不是只判断 phase 是否非空。

**修复要求：**
- attempt == 0：仅当 submission is null 时允许 EXECUTE。
- attempt >= 1：必须通过 `_has_not_submitted_proof(pointer)`，即完整结构、phase=not_started、attempt_id 与 run_id 绑定、evidence.kind=claim_checkpoint、时间戳有效、detail 合法；否则返回 SKIP_INVALID_OR_UNPROVEN。
- 对格式错误的 attempt 值也 fail closed，不应因比较/解析异常退化成 EXECUTE。
- 增加直接调用 decide_action 的负例：attempt>=1 且 submission 缺失、非 dict、缺字段、attempt_id 不匹配、evidence.kind 错误、时间戳无效，全部不得 EXECUTE；同时保留 attempt=0 初始 pending 与完整 not_started proof 的合法 EXECUTE 测试。

这不是说 Rev3 的 transition validator 仍允许 submitted 历史回退；它是独立的 action selector 防御缺口，需单独补齐后再将 A-2 全项标记 CLOSED。

## 4. 测试证据与边界

交付证据：
- `evidence/zero_cost_rev3_red_on_rev2.txt`：12 项新测试在 Rev2 旧代码上 9 failed / 3 passed，EXIT=1。
- `evidence/zero_cost_rev3_full_tests.txt`：合并全套 119 passed，14.90s，EXIT=0。
- `evidence/MANIFEST_ZERO_COST_REV3.sha256`：列出本轮源码、测试、报告及日志的 SHA-256。

上述为交付环境证据。本次未独立执行 pytest，也未逐项重算 manifest。

Rev3 报告对 P2 边界披露正确：
- 常驻 runner 仍未部署，未接入真实云电脑 probe / ChatGPT UI 发送脚本。
- 真实重启、断网恢复、UI 发送及响应回写闭环未验收。
- C-2 CI workflow patch 仍 BLOCKED；不能把交付环境全套测试等同 CI 已验证。
- Channel SQLite 与 PostgreSQL Hub 的范围继续区分。
- Cue 注入和生产接线仍须独立授权。

## 5. 下一轮验收顺序

1. 修复 A-3：decide_action 对 attempt/proof 做完整 fail-closed 检查。
2. 增加上述缺失、畸形、错绑 proof 的直接负例；验证任何无证明的已尝试指针都不返回 EXECUTE。
3. 合并后重跑 channel + watcher 全套，保留旧代码 RED、新代码 GREEN、原始日志、manifest 和固定 SHA。
4. A-3 复审通过后，再按原计划进入 P2 部署准备和真实云电脑/UI 故障演练；Cue 注入及生产接线授权仍单独处理。

## 6. 最终 Verdict

**REVISE。** Rev3 对 A-2 状态转换、B-4 完成阶段和 B-5 重试分类三个问题的修复均有实质实现与针对性测试。B-4、B-5 可在隔离状态层范围 PASS；A-2 的 validator/transition 主体也已修复。但 `decide_action()` 对缺失或不完整 not_started proof 仍可能返回 EXECUTE，与其声明的纵深防御 fail-closed 语义不符。

修复 A-3 并通过直接负例前，不应把 A-2 整项标记 CLOSED。P2 未部署、未接真实 UI、E2E NOT ACCEPTED 的边界继续保持。
