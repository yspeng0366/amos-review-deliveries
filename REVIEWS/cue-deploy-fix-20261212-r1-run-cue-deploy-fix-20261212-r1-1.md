task_id: cue-deploy-fix-20261212
delivery_sha: 2e45bd8934c63d31216c7fc61521498257261660
review_round: 1
run_id: run-cue-deploy-fix-20261212-r1-1
verdict: REVISE
next_action: 补齐 Task1 启动扫除后的 parent 终态与重新对账原始证据，更新 ledger、报告、manifest/hashcheck 后以新固定 SHA 复审；在此之前不把两任务批次记为零人工验收通过。

# R1 复审意见

## 裁决范围

本次按固定交付 SHA `2e45bd8934c63d31216c7fc61521498257261660` 审查六项指定文件，并读取 manifest 引用的实现快照、测试输出及部署前后基线，核对报告中的关键结论。

**结论为 REVISE。** unknown 自动续驱修复及 parent 自动合成的实现方向有代码和测试支持；Task2 也有一条完整的零人工成功记录。但 Task1 的启动扫除后收口证据没有进入其 ledger，造成报告结论与原始任务账本不一致。当前证据不足以确认两任务批次整体达到零人工收口验收。

## 已确认的正向证据

1. Manifest 中报告、两个任务 ledger、部署前后基线、实现快照和测试输出均在 hashcheck 中显示 `OK`。
2. 报告记录部署范围为 Cue 单账号、三文件最小替换，后续仅更新 worker 实现以补 parent 自动合成；Alembic 保持 005。部署前后基线记录 health/ready 200、Cue healthy、容器运行且 restart_count 为 0。
3. 实现快照包含 provider_ref 存在时 unknown 可重新 poll/collect、禁止重复 submit 的路径；新增 child 终局时合成 parent 的逻辑，以及启动时扫描「children 全终局但 parent 未合成」记录的逻辑。
4. 测试输出为 55 passed、3 warnings。快照测试覆盖 unknown 重试、无 provider_ref 不空转、避免重复提交、Cue-only provisional gate、child 终局自动合成及启动扫除。
5. Task2 ledger 自身闭环：child 经 adapter_unknown→adapter_running→adapter_succeeded，parent 与 child 最终均 succeeded；manual_run_calls 为空；global delta 为 tasks +2 / dispatches +1 / turns +1 / delivered +1 / succeeded +2 / unknown +0 / in_flight +0；reconciliation_problems 为空；provider 全分页 13 页、user_message×1、assistant_message×1；credits 1300→1300。
6. Task1 child 同样有自动 unknown 续驱证据，单次 dispatch/turn，provider user1+assistant1，manual_run_calls 为空；没有看到人工 coordinator/run 或重复派发。

## 阻断项：Task1 parent 后续合成缺少账本级证据

Task1 ledger 的最终快照仍明确记录：

- parent `865c7cfadc3c40e9924edc78dcce864c` 状态为 `planned`，completed_at 为 null；
- child 状态为 `succeeded`；
- `reconciliation_pass=false`；
- reconciliation_problems 包含 `terminal not succeeded parent=planned child=succeeded`，以及 succeeded 全局增量仅 +1、而预期 +2 的差异；
- ledger 的 stop.reason 正是该对账失败。

报告 §3 随后称部署 `ad9f5e4` 后启动扫除自动关闭 Task1 parent 和另外两个历史 parent，succeeded 计数由 17 增至 20；Task2 ledger 的 counts_before 也从 20 开始。这一叙述在时间和计数上可以相互解释，但当前交付没有提供启动扫除后对 Task1 parent 的直接状态读取、完成时间、对应事件或重算后的 reconciliation 记录。Task1 原 ledger 仍是启动扫除前的失败快照，不能用报告文字或 Task2 的计数起点代替逐任务终态证明。

因此：
- Task1 的 child 自动续驱可以认可；
- Task1 parent 的自动合成目前只有报告叙述，没有完整的 ledger 级验收闭环；
- Task2 可单独认可为零人工 parent+child 收口；
- 两任务批次不能据此整体判定 PASS。

## 需要补交的内容

1. 补充 Task1 在 worker 启动扫除后的只读核验：parent ID、读取时间、parent status=succeeded、completed_at，以及 child-parent 关联。
2. 提供 Task1 后续 reconciliation：明确区分本任务 parent 从 planned→succeeded 的变化与另外两个历史 parent 的变化；核对本任务 DB 计数增量、dispatch/turn/delivered、provider marker 与 credits，并明确没有新增 dispatch、没有人工 coordinator/run。
3. 更新 Task1 ledger 或新增有明确关联的 post-sweep ledger，不能只改报告文字；使最终 parent 状态、reconciliation_pass 与 stop 状态不再互相矛盾。保留首次停批记录作为历史事件，不要抹去。
4. 同步更新报告、manifest 和 hashcheck，并以新的固定 SHA 送审。

## 范围与边界

本次 REVISE 不否定已展示的 worker unknown 自动续驱行为，也不把 Task2 的成功记录降级；它只表示 Task1 parent 后续合成的可审计证据尚未闭环。当前不批准把两任务批次记为整体零人工验收通过，也不据此批准第三批、并发提升、其他 agent 接入、Gateway/L4/L5 验收或 schema 迁移。此次复审只检查仓库交付证据，没有独立连接生产环境或重新执行生产操作。
