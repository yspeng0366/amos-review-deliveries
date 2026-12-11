# 泳道 I 落地手册独立复审

日期：2026-12-11  
**实际审查固定 commit：** 'a362a774496cb3d728f7534c181821ff8543085b'  
**用户指针提供的 '2fa5924'：** 实际解析为 '2fa5924829f4087af78f4a898fc3cf807207ceda'，提交标题是 Lane B Rev2，并非 Lane I 交付提交。  
审查文件：'lane-i/LANE_I_DELIVERY_REPORT.md'、'lane-i/LANDING_MANUAL.md'、check 脚本/测试、manifest、原始 pytest 输出，以及手册索引的部署、身份、轮换、E2E 和交付门禁 runbook。  
**Verdict：REVISE（手册结构和安全边界通过；当前状态快照与其引用的正式 runbook 存在过期/互相矛盾，尚不能作为当前落地执行基线）。**

## 1. 总结

泳道 I 是纯文档汇总，不修改实现代码。手册把部署、身份发放、冒烟、回滚、数据恢复与落地后观察组织成清晰的执行顺序，且反复强调准备稿、非生产、未授权操作不得执行。其主要安全纪律正确：
- 生产迁移 005→006→007→008 逐级执行，备份恢复验证、隔离演练、镜像固定、变更窗口和回滚现场保护均有明确要求。
- 身份凭据只进保险库，不入仓、不入日志、不入对话；Gateway 与 Muse worker 凭据分离。
- Cue Key 注入独立审批；真实 E2E、Gateway 真实连通和生产部署不被手册冒充为已完成。
- 手册包含落地门禁、窗口前演练、窗口内执行、身份发放、冒烟、回滚、数据恢复和落地后观察八个环节。

但这份手册声称状态快照依据“最新 verdict”，其索引的原始 runbook 仍留有已过期的 P0-C2 verdict 和身份状态；手册本身也没有把近期新增的 Lane G REVISE 状态列入快照。用户另行告知 CI 已修绿 run 48710369593，但该 run ID 未能从当前可访问的两个候选仓库验证，手册与交付报告仍写 CI 未绿。故目前不能给出完整 PASS。

## 2. 已通过部分

### I-1：手册结构与落地时序 — PASS

- 章节完整覆盖门禁、隔离演练、窗口内时序、身份发放、冒烟验收、回滚决策树、数据恢复、落地后观察。
- 主手册索引部署 runbook、identity handoff、Lane C rotation runbook、E2E plan、Cue adapter 和 DELIVERY_GATE，没有复制大量原文造成分叉。
- 对 005→008 分级迁移、PG 与 MinIO 同时点备份、备份恢复验证、禁止 'down -v'、生产 downgrade 单独批准等关键点表述明确。
- 清楚区分阶段 6 真实 E2E、阶段 7 生产批准、生产身份发放、Cue Key 注入等独立门禁。

### I-2：非生产与授权边界 — PASS

主手册和交付报告均明确声明未执行生产操作，生产部署/迁移/身份发放/Key 注入未授权。它没有将演练清单写成执行证据，也没有将 Cue、Gateway 或真实双向闭环标成已完成。

### I-3：完整性检查 — PASS（有限）

- 'check_manual.py' 检查主手册引用的 'parallel/'、'lane-c/' 文件存在，六个必需章节存在，并扫描若干常见 secret-like pattern。
- 对应 pytest 输出：**1 passed / 0.12s**。
- Manifest 中五项 SHA-256 与本轮读取到的文件清单相符；原始输出已由 pytest 结果更新，不再是早前“pytest 未安装”的错误记录。

限制：该检查只扫描手册正文，不扫描被引用的 runbook；secret regex 只覆盖少数格式，不构成全仓 secret 扫描或安全审计。单测通过只证明文档完整性检查通过，不证明 runbook 内容正确、当前状态新鲜或部署可执行。

## 3. 阻塞项

### I-REV1：被索引的正式 runbook 状态陈旧/互相矛盾 — REVISE

手册的状态快照把 P0-C2 标为 Rev6 PASS，但其引用的原始文件仍包含旧状态：
- 'parallel/deploy-runbook.md' §0/§1 仍引用 P0-C2 Rev5，写“当前 Rev6 修复中，Rev5 verdict=REVISE”，并将 Rev5 verdict REVISE 当作当前部署前置状态。
- 'parallel/identity-handoff.md' 开头仍写 C2 Rev6 待复审。
- 这些内容与已完成的 P0-C2 Rev6 独立复审 PASS 不一致。

这不是只影响历史背景：deploy-runbook §1 是部署前置门禁，操作者照原文执行会得到错误的当前 verdict。手册说“冲突时以最新复审 verdict 为准”，但正式执行 runbook 本身仍未更新，不能把冲突留给执行者现场判断。

**要求：**
1. 更新 deploy-runbook 与 identity-handoff 的状态头/前置门禁，记录 P0-C2 Rev6 PASS 的准确范围，同时保留 CI/PG 等尚未全绿的限制。
2. 对所有被手册索引且承担执行门禁的文档做一次状态一致性扫描，至少覆盖 P0-C2、Lane A/Gateway、Lane B/CI、Lane D/Cue、自研通道、PG。
3. 不要覆盖原始历史结论；以带日期的新状态段落修订，保留旧轮次证据和历史 verdict。

### I-REV2：状态快照未包含后续复审结果 — REVISE

当前手册快照（12:06 CST 前后）未列入其后已完成的审查：
- Lane G A-REV4-1 '/revoke' 复审为 REVISE：public-client client_id 绑定通过，但 confidential-client authentication 未实现。手册只写 Lane A Rev4 的 client-bound revoke 尚未验，未把 Lane G 的部分关闭结果列为当前阻塞。
- Lane D Cue Revision 4 复审为 REVISE：CAS-vs-CAS 与 verifier 单次 CAS 通过，但旧 ORM 写路径仍可能与 CAS 并发发生 lost update；Cue 仍 unverified。
- 自研正式通道 Revision 3 仍为 REVISE，需在快照中明确保留 durable executor idempotency / anchor trust-domain 等阻塞（如该项仍属于本轮总体状态）。

**要求：**
- 在快照上明确“快照生成时间”和审查截止 commit。
- 将后续已写入 REVIEWS 的 verdict 纳入状态表；尤其 Lane G、Lane D，不要仅以旧轮次状态概括。
- 加入最新 REVIEWS 路径或固定 review commit 链接，方便操作者追溯依据。

### I-REV3：CI run 48710369593 尚未独立核实 — PARTIAL

用户交付说明称 CI 已修绿，run ID 为 '48710369593'。但：
- 对当前可访问的 'yspeng0366/amos-review-deliveries' 与 'yspeng0366/amos-hub-impl' 查询该 run，GitHub API 均返回 404。
- 对 Lane I 固定 commit 'a362a774496cb3d728f7534c181821ff8543085b' 查询 push workflow runs 和 combined status，结果均为空。
- 因此本次不能独立确认该 run 所属仓库、head SHA、workflow、结论和 job 细节；不能把用户提供的 ID 直接当成已验证 CI PASS。

**要求：**
- 在交付报告/状态快照中注明该 run 所属 repository、workflow 名、head SHA、结论 success 和链接。
- 若 run 位于当前不可访问的私有实现仓，提供可审查的脱敏 run 摘要或将 CI 结果导出为交付证据；不要把 Lane I 文档 commit 自身没有 workflow run 误写成 CI failure。
- 在证据补齐前，CI 记为“用户报告已绿，复审方未独立核实”，不要写 BLOCKED，也不要写复审已验证 PASS。

### I-REV4：交付指针 SHA 错配 — REVISE（交付流程问题）

用户指针称“交付仓 master 2fa5924”，但该 SHA 对应提交标题为 'Lane B Rev2: CI ALLOW_RESET, event timing, reproducible evidence'。Lane I 实际交付链为：
- '8da5eb1ce6ec5e4f8aee0f916ec52d897ba45766'：Landing Manual 初次提交；
- '62816da70b783bfc6dce694edf13acfb46350d13'：完整性检查脚本和测试；
- 'a362a774496cb3d728f7534c181821ff8543085b'：真实 pytest 输出和 manifest 更新。

本次按文件内容与 Lane I 专属提交历史定位并审查了 'a362a774...'，但 Muse 发出的指针 SHA 不属于 Lane I。请修正后续送审模板，确保泳道名、固定 SHA、报告路径三者一致。

## 4. 测试与证据

- 实际审查固定 SHA：'a362a774496cb3d728f7534c181821ff8543085b'
- 手册 blob：'38794a29d5a93984cd2e5f4653f48766209e0453'
- 交付报告 blob：'563db1364b70188891717cd567d6c7e64bb66fa5'
- 完整性脚本：'check_manual.py'；测试：'test_lane_i_manual.py'
- 原始 pytest 输出：1 passed / 0.12s
- Manifest：'evidence/MANIFEST_LANE_I.sha256'
- 本次审查未声称在独立环境重新执行 pytest；依据为固定 SHA 内源码、manifest 和原始输出。
- Lane I 固定 commit 的 push workflow runs：0；combined status entries：0。该文档提交本身没有 CI 运行证据。
- 用户报告 run 48710369593 已绿，但 run 详情未能独立获取；CI overall 记为 **PARTIAL / 用户报告待核实**，而不是失败或已验证通过。

## 5. 最终 Verdict

**REVISE。**

| 审查项 | 结论 |
|---|---|
| 手册结构与落地时序 | PASS |
| 非生产/授权边界 | PASS |
| 手册完整性检查 | PASS（有限范围） |
| 被引用 runbook 的状态一致性 | REVISE |
| Lane D / Lane G / 通道最新 verdict 汇总 | REVISE |
| CI run 48710369593 | PARTIAL，无法独立核实 |
| 交付 SHA 指针 | REVISE，2fa5924 指向 Lane B |

下一轮不需要重写手册。更新状态快照和索引 runbook 的过期状态，补最新 REVIEWS 索引，并纠正 Lane I 固定 SHA。CI run 只需补充可验证的 repository/head SHA/run 详情。继续保持非生产准备稿；本复审不授权生产迁移、部署、身份发放或 Key 注入。
