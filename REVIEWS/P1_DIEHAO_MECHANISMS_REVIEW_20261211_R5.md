task_id: p1-diehao-mechanisms-20261211
delivery_sha: eb0786dcef8be23d9b55cf09ff0b883929a3e6e3
review_round: 5
run_id: manual-review-p1-diehao-mechanisms-20261211-r5
verdict: REVISE
next_action: Extend the schema allowlist to enumerate and validate every index, including SQLite-generated sqlite_autoindex_* entries; reject unexpected UNIQUE constraints/autoindexes before send. Add a table-level UNIQUE(fingerprint) regression asserting plan/deliver/mark_delivered fail closed and send_fn is never called, then submit a new fixed SHA.

# P1 叠号机制 Rev5 固定 SHA 复审

## 审查基准与范围

固定交付 commit：`eb0786dcef8be23d9b55cf09ff0b883929a3e6e3`。本审查仅针对该 SHA，不以移动分支内容替代。

审查范围：
- `parallel/P1_DIEHAO_MECHANISMS_REPORT.md` Revision 5
- `orchestration/context_fingerprint.py`
- `orchestration/test_context_fingerprint.py`
- `orchestration/quota_selector.py`
- `orchestration/test_quota_selector.py`
- Rev5 manifest、orchestration/full test outputs
- 上一轮复审 `REVIEWS/P1_DIEHAO_MECHANISMS_REVIEW_20261211_R4.md`

**结论：REVISE。** Rev5 关闭了 Rev4 指出的 generated/hidden column 绕过，并开始检查非表 schema 对象；但索引 allowlist 通过过滤 `sqlite_%` 对象，漏掉 SQLite 为表级 UNIQUE 约束自动创建的 `sqlite_autoindex_*`。表级 UNIQUE 约束未被当前 DDL 禁止规则覆盖，因此仍可改变写入语义并在 send 成功后导致账本提交失败。

## 已确认关闭的 Rev4 问题

1. `signature()` 已改用 `PRAGMA table_xinfo`，并将 hidden 标志纳入列签名；支持签名要求每列 hidden=0。stored/virtual generated columns 不再能靠 `table_info` 的列视图遗漏而通过列 allowlist。
2. schema 对象扫描拒绝非 allowlist 的 trigger、view、显式索引及其他普通对象；两个已知 attempts 索引核对名称、所属表、列和非 unique 属性。
3. 表 DDL 检查新增 CHECK、DEFAULT、COLLATE、REFERENCES、GENERATED、STRICT、WITHOUT ROWID 关键约束检查，并检查 foreign key。
4. 新增 stored/virtual generated、trigger、extra UNIQUE index、CHECK、DEFAULT、view 等七项回归；交付内测试输出与 manifest 对应。

## 必须修复

### P1-A：表级 UNIQUE 约束产生的内部 autoindex 被过滤，schema allowlist 仍可绕过

当前扫描：

```sql
SELECT type, name, tbl_name, sql
FROM sqlite_master
WHERE name NOT LIKE 'sqlite_%'
```

会主动排除 SQLite 内部命名对象。SQLite 对表级 `UNIQUE(...)` 约束自动创建的索引名称为 `sqlite_autoindex_<table>_<n>`，因此这些索引不会进入当前对象 allowlist 检查。

同时，表 DDL 的正则拒绝项包含 CHECK/DEFAULT/COLLATE/REFERENCES/GENERATED/STRICT/WITHOUT ROWID，但没有拒绝额外的表级 UNIQUE 约束。列签名 `table_xinfo` 也不会反映额外 UNIQUE 约束。

可复现反例：在 otherwise-valid current deliveries DDL 中增加：

```sql
UNIQUE (fingerprint)
```

这会创建 `sqlite_autoindex_context_deliveries_2` 一类内部 autoindex。由于该对象被 `name NOT LIKE 'sqlite_%'` 排除，表列签名不变，DDL 关键字扫描也不拒绝 UNIQUE，故该账本仍可能通过 `_read_state()` 的预检。

当另一个 task/agent 已有相同 fingerprint 时，后续 deliveries INSERT 会因该额外 UNIQUE 约束冲突。该 INSERT 位于 send_fn 成功之后的落账路径，因而会重新打开本轮要关闭的窗口：外部发送已经发生，但 delivered 记录无法提交，只能进入 delivery_unknown。

**修复要求：**
1. 不要仅依赖过滤后的 sqlite_master 对象集合判断索引完整性。对每张受支持表调用 `PRAGMA index_list(table)`，枚举全部索引，包括 `sqlite_autoindex_*`。
2. 明确验证受支持 schema 所需的唯一索引集合：允许且仅允许预期的主键 autoindex，以及明确定义的两个非唯一 attempts 索引；核对 origin、unique、partial 等属性。对额外 autoindex、额外 UNIQUE 约束、意外 partial/unique 索引一律 send 前 fail-closed。
3. 对已知普通索引，建议用 `index_xinfo` 而不只 `index_info` 核验 key 列、排序/校对信息，并核对 partial 属性；避免同名索引以不同语义通过。
4. 新增 otherwise-valid current schema + `UNIQUE(fingerprint)` 的故障注入测试，断言 `plan()`、`deliver()`、`mark_delivered()` 均 fail-closed，且 send_fn 调用数为 0。
5. 保留合法 current/legacy schema、legacy migration、路径不存在首次 full、合法空账本及 operator-confirmed discard 的既有行为。

## 其他审查观察

- Rev5 的新增七项参数化回归覆盖了所列七种形态，但没有覆盖表级 UNIQUE constraint / SQLite autoindex；这是本轮 verdict 的阻断项。
- 当前代码对两个已知 attempts 索引只在对象存在时校验，没有显式证明所需索引集合完整；请在实现精确索引集合时一并明确缺失索引的策略，避免“允许集合”与“必需集合”混淆。
- P1-B quota selector 在本轮没有相关源码改动；本次没有发现由 Rev5 改动引入的新回归，但这不等同于重新独立验证其全部行为。

## 测试证据评价

Rev5 交付内记录：
- 新增 7 项回归，旧代码 7 failed（红），修复后通过；
- orchestration：115 passed、29 subtests；
- channel + watcher + orchestration：396 passed、1 skipped、160 subtests，EXIT=0；
- manifest 列出的文件哈希与本次固定 SHA 的提交 diff 中文件内容相符。

本次未在独立环境重新运行测试；上述计数按提交内原始输出和 manifest 记录，不视为独立复跑。

## 授权边界

本 verdict 仅针对 Mock/离线 P1 模块。**不批准生产接线、真实账号接入、真实额度抓取、凭据注入、Cue 注入或新增费用。** P2 不在本轮范围。修复后请提交新的固定 SHA、更新 manifest/测试输出，再请求复审。
