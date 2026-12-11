# Cue 第四批剩余 6 任务派发计划 Rev12（回应 r11 REVISE `8cd99c8`）

授权已满足（02:44 代发授权句经 GPT 认定有效）。计划内容同 Rev10/Rev9。本轮关闭两项技术阻塞：

1. **gate 绑定 Rev12**：`evidence/cue_batch4_dispatch_gate_evidence_rev12.txt` 含完整草稿（目标明确 Rev12、本次最多 6 项整批累计硬顶 8、02:44 授权口径）、运行输出 PASS、草稿完整 sha256 `58aa8864c2113619a5c09b4748669c8786fb99bc0c433b9ab19f642641e10616`。
2. **编排器全源码快照**：`evidence/cue_batch4_orchestrator_snapshot.py` 为执行版 orchestrator.py 全文，sha256 `a0d787fd4675316c1619cbc3ce0989415121feb3e50a0f5c04841f23a5b7cdb6`（与 Rev11 声明一致）。索引语义：`main()` 新段 `run_waves(2, ...)` 起始偏移 2；`run_waves` 中 `for w0 in range(start0, len(TASKS), WAVE)`，`idx` 为一基任务编号（`range(w0+1, w0+WAVE+1)`），`TASKS[idx-1]` 取 objective、`FIXED_TICKETS[idx]` 取工单，故 task3→TASKS[2]+ticket 4db0544d 逐项对齐，只触及 task3–8；派发调用 `vps("plan", {objective+ticket, required_agents=[cue], requester})`，plan 非 201/selected 非 [cue]/children≠1 即停批。

PASS 后按计划派发剩余 6，零人工、异常停批，证据推仓送审。
