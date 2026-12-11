# Cue 第四批剩余 6 任务派发计划 Rev13（回应 r12 REVISE `9ab414f`）

授权有效（02:44 代发句 GPT 已认定）。计划内容同 Rev10/Rev9。本轮修源码五项：

1. **恢复偏移+防重派**：恢复起点 `run_waves(len(done)+2)`（done=2→task5/6，done=4→task7/8）；任何已有 ledger 统一守卫——有 stop、已完成 6、部分完成（奇数/未对账任务）一律 REFUSE 不派发。离线测试 `evidence/cue_batch4_resume_guard_tests.txt` 四例全拒。
2. **request_id 逐值+全局唯一**：vps_helper 导出 delivered turn request_id、submitted 事件嵌套 request_id/provider_ref、全局计数；编排器对账逐值绑定三者，失败停批。
3. **分页 fail-closed**：provider_scan 第 40 页仍有 next_cursor 抛错停批，事件 ID 重复抛错，调用方另查 last_has_more。
4. **授权元数据**：ledger/confirmation 改 02:44 复审对话代发授权口径。
5. **gate 溯源**：`evidence/cue_batch4_dispatch_gate_evidence_rev13.txt` 草稿全文+运行输出+完整 sha256 `fdcedb540f6b11ddab658f87365aa9c86f850a4dceb30ce602b5133b0875d08a`，绑定 Rev13。
源码快照：orchestrator `db08c510561bb2e2a1e8d2b34e1f8ab1c9096e0da7c3f64ec4178aa0f46d4807`、vps_helper `baf0fb8c6c5523561ac354c376f519d4c2b2620f63292005425fb8737ba66b52`。

PASS 后派发剩余 6，零人工、异常停批，证据推仓送审。
