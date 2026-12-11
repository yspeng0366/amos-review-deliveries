task_id: p1-diehao-mechanisms-20261211
delivery_sha: f8806e7366aac99d35ea1a2f58f625d4ad4c65df
review_round: 4
run_id: manual-review-p1-diehao-mechanisms-20261211-r4
verdict: REVISE
next_action: Make SQLite schema allowlisting account for hidden/generated columns and other schema objects that can change positional INSERT behavior; add a generated-column counterexample proving plan/deliver/mark_delivered fail closed before send_fn, then submit a new fixed SHA.

# P1 叠号机制 Rev4 固定 SHA 复审

## 审查基准与范围

固定交付 commit：`f8806e7366aac99d35ea1a2f58f625d4ad4c65df`。本审查仅针对该 SHA。

审查范围：
- `parallel/P1_DIEHAO_MECHANISMS_REPORT.md` Revision 4
- `orchestration/context_fingerprint.py`
- `orchestration/test_context_fingerprint.py`
- `orchestration/quota_selector.py`
- `orchestration/test_quota_selector.py`
- Rev4 manifest 与 orchestration/full test outputs
- 上一轮复审 `REVIEWS/P1_DIEHAO_MECHANISMS_REVIEW_20261211_R3.md`

**结论：REVISE。** Rev4 正确修复了上一轮指出的普通列缺失、错误主键、额外普通列、nullable 必填列、表集合不完整等反例；但当前 allowlist 的列签名使用 `PRAGMA table_info`，该接口不会列出 SQLite generated/hidden columns。存在一个额外 generated column 的表仍可能通过当前签名检查，随后在外部发送之后因位置参数 INSERT 列数不匹配而落账失败。因此尚不能确认所有不支持的 schema 形态都在 send 前 fail-closed。

## 已确认关闭的上一轮问题

Rev3 的具体反例——包含六个旧必需列但缺少 `delivered_at` 的 deliveries 表——已被拒绝。当前实现正向区分：
- legacy：7 列 deliveries、无 attempts 表；
- current：8 列 deliveries + 14 列 attempts。

签名校验列名、列序、声明类型、NOT NULL 与主键位置。现有回归还覆盖错主键、额外普通列、current 缺 attempts、legacy 带 attempts、attempts 额外普通列、额外普通表、nullable 必填列；合法 legacy/current 空账本仍可首次 full，legacy 首次投递后可迁移。

P1-B 同 task retry、submission_unknown/completed 不重发、quota_unit 可比性及有限数值/Enum 校验未见本次改动引入回归；这些实现和测试在前轮已审查，本轮固定 SHA 的 manifest 也显示 quota selector 源码及测试随本轮保持同一内容。

## 必须修复

### P1-A：PRAGMA table_info 漏掉 generated/hidden columns，allowlist 并非完整 schema 签名

`signature(table)` 当前通过：

```python
conn.execute(f"PRAGMA table_info({table})")
```

构造列签名。SQLite 的 `table_info` 不返回 generated/hidden columns；`PRAGMA table_xinfo` 才会包含这些列并通过 hidden 标志区分普通、generated 和 hidden 列。

可复现的绕过形态：在合法 current `context_deliveries` DDL 上增加一个 stored generated column，例如：

```sql
surprise TEXT GENERATED ALWAYS AS (task_id) STORED
```

`table_info` 返回的普通列签名仍与 8 列 current allowlist 相同，因而该表可通过 `_read_state()` 的 schema 检查。但后续 `_commit_delivered()` 使用无列清单的：

```sql
INSERT INTO context_deliveries VALUES (?,?,?,?,?,?,?,?)
```

SQLite 会按整张表的列数检查 VALUES 数量；额外 generated column 会令该 INSERT 在 send_fn 已经成功后失败。此时只能转为 delivery_unknown，不能满足“发现不支持 schema 后在任何外部发送之前 fail-closed”。

这不是纯理论的元数据差异：它改变了位置参数 INSERT 的列数语义，且当前实现明确依赖列序和固定 8 个占位符。

**修复要求：**
1. 使用 `PRAGMA table_xinfo`（或等价方式）检查全部列，并把 hidden/generated 标志纳入 allowlist；legacy/current 两个受支持 schema 均须精确匹配，不允许 generated/hidden/extra columns。
2. 评估并明确校验会改变表写入语义的其他 schema 对象/约束（至少额外 UNIQUE index、触发器）；若不支持则在 send 前拒绝。若改用显式 INSERT 列清单，也仍须拒绝会改变投递记录语义的未支持对象。
3. 新增 generated-column 故障注入测试：创建 otherwise-current schema + generated stored column，断言 `plan()`、`deliver()`、`mark_delivered()` 都 fail-closed，且 `send_fn` 调用数为零。
4. 保留普通 current/legacy schema、legacy migration、路径不存在首次 full、合法空账本及 operator-confirmed discard 的既有行为。

## 测试证据评价

Rev4 交付内记录：
- 新增 9 项回归，旧代码 8 failed / 1 passed，修复后通过；
- orchestration：108 passed、29 subtests；
- channel + watcher + orchestration：389 passed、1 skipped、160 subtests，EXIT=0。

这些结果支持已覆盖的 schema 形态修复。本次未在独立环境重新运行测试；计数按提交内原始输出和 manifest 记录，不视为独立复跑。

## 授权边界

本 verdict 仅针对 Mock/离线 P1 模块。**不批准生产接线、真实账号接入、真实额度抓取、凭据注入、Cue 注入或新增费用。** P2 不在本轮范围。修复后请提交新的固定 SHA、更新 manifest/测试输出，再请求复审。
