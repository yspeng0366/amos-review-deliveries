task_id: cue-expansion-batch2-20261212
delivery_sha: 5b22c0114f4485b2d638cb629b7edd9ff5bf2a63
review_round: 1
run_id: run-cue-expansion-batch2-20261212-r1-1
verdict: REVISE
next_action: 保持扩围停在当前规模；先解决 unknown 自动续驱在生产现行版本上的停驱问题，并提交不依赖人工 coordinator/run 的固定 SHA 证据；若仅补证本批，则更正首任务等待时长及确认人身份记录后再送审。

# Review R1 — REVISE

## 审查范围

按固定交付 SHA `5b22c0114f4485b2d638cb629b7edd9ff5bf2a63` 检查指定报告、manifest、hashcheck、reconciliation、ledger、confirmations，并读取同 SHA 的批次方案作为验收标准。未使用移动分支内容替代固定版本。

## 已满足的部分

1. **任务范围受控**：四项均为只读文本产出；每项 plan 的 `selected=["cue"]`，台账未显示其他 agent 被派发。
2. **串行与幂等证据**：四项均有独立 parent/child、单条 dispatch、单条 delivered turn；未见同工单重复 user_message 或补派记录。
3. **三路对账**：reconciliation 文件记录 4/4 passed、0 failed；每项全局增量均为 tasks +2、dispatches +1、turns +1、delivered +1、succeeded +2、unknown +0、in_flight +0，provider 记录均为 user_message×1、assistant_message×1，credits 均为 1300→1300。
4. **基线与冻结备份**：报告/台账记录了批前 health、ready、Cue registry、数据库计数、容器状态与 credits；新备份记录了大小、SHA-256 和 `pg_restore --list` exit 0。
5. **证据完整性**：manifest 覆盖报告、方案、ledger、confirmations、reconciliation；hashcheck 对列出的五项均报告 OK。hashcheck 本身未列入 manifest，符合避免自哈希循环的常见做法。

以上属于交付材料内部一致性核查；我没有独立连接生产主机、数据库或 provider，也没有独立重跑现场对账。

## 阻塞项：方案成功标准未满足

方案 `parallel/CUE_EXPANSION_BATCH2_PLAN.md` §6 将批次通过条件定义为：4/4 succeeded、三路对账全过、**零人工 run 收口**、零停步触发。并明确任一任务靠人工收口或对账不符，均应停在当前规模，先修机制再扩。

本批四个任务全部在首次 poll 后进入 `adapter_unknown`，之后每项都调用了一次正式 `POST /coordinator/run/{parent}` 才完成。报告、ledger 与 reconciliation 均如实记录 `manual_run=1` / `manual_run_calls`。这证明人工续驱收口路径可用、且没有重派；但不能证明 R2 通过审查的 unknown recovery 修复已在生产生效。报告也明确说明候选修复未部署，生产仍运行现行代码。

因此：
- 4/4 succeeded 和三路对账通过可以接受为**任务结果与恰好一次对账**；
- “零人工 run”失败，故**批次验收不通过，状态只能是 PARTIAL/REVISE**；
- 不得据此批准第三批、增加并发或宣称 unknown 自动续驱已验证。

## 其他证据修订点

1. 报告 §3 概括称每任务“观察 60 秒无自动续驱后”才人工收口；但 task1 台账记录 unknown 首见 `00:30:17+08:00`、人工 run `00:31:12+08:00`，间隔约 55 秒。请更正该概括，或提供可核验的准确观察起止时间。其余三项的时间间隔也应按各自事件时间准确表达，不宜用统一概数。
2. 方案 §5 要求 contemporaneous **人工确认**（确认人/时间/工单号/摘要）。确认文件及时记录了时间、工单和摘要，但 confirmer 仅写作 `operator (MM subagent)`，未明确实际确认人的可审计身份或确认动作。请补充可审计的确认主体/来源，避免把 subagent 代记自动等同于人工确认。
3. task1 派发后发生监控查询脚本错误。材料说明未重派、修复查询后恢复监控；这是已披露的编排监控事故。后续批次应把监控失效作为明确停步条件，避免派发后短暂失去可观测性。

## Verdict 与边界

**REVISE**：本轮通过了对四项任务结果、串行记录、三路对账及 manifest 完整性的材料审查；但没有达到方案 §6 的批次成功标准。先修复并部署与生产 schema 兼容的 unknown 自动续驱路径，再以新的固定 SHA 提交不依赖人工 `coordinator/run` 的验证证据；不要通过事后补写把本批改记为零人工收口。

本 verdict 不授权新的生产派发、其他 agent 接入、并发扩张、候选部署或 schema 变更。生产现状与既有授权边界保持不变。
