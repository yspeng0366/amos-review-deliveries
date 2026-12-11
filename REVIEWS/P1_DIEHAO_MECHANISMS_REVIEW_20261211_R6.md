task_id: p1-diehao-mechanisms-20261211
delivery_sha: 119d22d5e68d943fc35c6ef2f013dc6ce3535f27
review_round: 6
run_id: manual-review-p1-diehao-mechanisms-20261211-r6
verdict: PASS
next_action: P1 Mock/offline scope accepted at this fixed SHA. Keep production/real-account/Cue integration gated on separate explicit authorization; no P2 or production-readiness claim is made.

# P1 叠号机制 Rev6 固定 SHA 复审

## 审查基准与范围

固定交付 commit：`119d22d5e68d943fc35c6ef2f013dc6ce3535f27`。本审查仅针对该 SHA，不以移动分支内容替代。

审查范围：
- `parallel/P1_DIEHAO_MECHANISMS_REPORT.md` Revision 6
- `orchestration/context_fingerprint.py`
- `orchestration/test_context_fingerprint.py`
- `orchestration/quota_selector.py`
- `orchestration/test_quota_selector.py`
- `evidence/MANIFEST_P1_DIEHAO_REV6.sha256`
- Rev6 orchestration/full test outputs
- 上一轮复审 `REVIEWS/P1_DIEHAO_MECHANISMS_REVIEW_20261211_R5.md`

**结论：PASS，限 Mock/离线 P1 范围。** Rev6 关闭了 R5 指出的 SQLite 内部 autoindex 绕过，并对每张受支持表的索引集合进行精确比对；新增故障注入覆盖了表级/列级 UNIQUE、缺失必需索引、同名 partial 与 DESC 索引。未发现本轮交付中仍可绕过该索引 allowlist 的同类问题。

## R5 阻断项已关闭

1. 每张受支持表通过 `PRAGMA index_list` 枚举索引，不再只依赖过滤掉 `sqlite_%` 的 sqlite_master 对象扫描；SQLite 自动生成的 PK/UNIQUE autoindex 也进入签名。
2. 每个索引通过 `PRAGMA index_xinfo` 检查 key 列、DESC 标志和 collation，并将 name、unique、origin、partial 一并纳入签名。
3. 每表索引集合采用精确 allowlist：
   - legacy deliveries：仅预期复合主键索引；
   - current deliveries：仅预期复合主键索引；
   - current attempts：预期主键 autoindex 加两个必需的普通非唯一索引。
   缺失必需索引、额外 autoindex、额外索引或索引属性不匹配均拒绝。
4. DDL 检查加入 UNIQUE；表级和列级 UNIQUE 均会在发送前被拒绝。
5. Rev6 五项新增参数化故障注入覆盖表级 UNIQUE、列级 UNIQUE、缺必需索引、同名 partial 索引和同名 DESC 索引；共用断言 helper 明确检查 `plan()`、`deliver()`、`mark_delivered()` fail-closed，且 send callback 未被调用。
6. 合法 current 空账本仍可首次 full；合法 legacy schema 仍可识别并在首次写入时迁移。legacy/current schema 分支及索引集合与迁移代码相符。

## 其他检查

- 既有 `table_xinfo` hidden 标志校验仍在；generated/hidden 列不能通过列签名。
- trigger、view、额外普通 schema 对象、CHECK/DEFAULT/COLLATE/REFERENCES/GENERATED/STRICT/WITHOUT ROWID 与 foreign key 的拒绝检查仍在。
- 已知 attempts 索引的名称/所属表/非唯一性检查仍在；新增精确索引签名进一步补足缺失索引、partial、排序与 collation 语义检查。
- P1-B quota selector 在本轮没有相关源码改动；本轮审查未发现其被 Rev6 改动影响，不将此表述为重新独立验证全部 P1-B 行为。
- 测试 helper 的具体断言覆盖 plan/deliver/mark_delivered 三个入口，且 send callback 列表保持为空。

## 测试证据评价

Rev6 交付内记录：
- 新增 5 项回归，旧代码 5 failed（红），修复后通过；
- orchestration：120 passed、29 subtests；
- channel + watcher + orchestration：401 passed、1 skipped、160 subtests，EXIT=0；
- manifest 包含实现、测试、报告及原始测试输出的 SHA-256 清单；本次固定 commit diff 中包含该 manifest 和对应 Rev6 证据文件。

本次未在独立环境重新运行测试；上述计数按固定 SHA 内的原始输出与 manifest 记录，不视为独立复跑。

## Verdict 与授权边界

**PASS — P1 Mock/离线实现范围接受。**

这不是生产就绪批准，也不代表真实账号或端到端 Cue 闭环已经验证。**不批准生产接线、真实账号接入、真实额度抓取、凭据注入、Cue 注入或新增费用。** P2 不在本轮范围。任何生产/Cue 接线须另行取得明确授权并进行独立审查。
