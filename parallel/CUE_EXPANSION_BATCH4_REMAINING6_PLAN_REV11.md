# Cue 第四批剩余 6 任务派发计划 Rev11（回应 r10 REVISE `c3065d2`）

计划内容同 Rev10（完整 objective/ticket 映射、预算、回滚、波间门、三路逐项对账），本轮补两项技术证据：

1. **授权已在复审对话确认**：2026-12-12 02:44 CST 用户授权助手代发授权句，已在本复审对话代发（注明代发口径），GPT 回复认定为有效授权依据、授权范围明确（task3–task8、3波并发2、Cue单账号、零人工、硬顶8、PASS后派发、异常停批、其他agent不在内），仅剩 gate 与编排器固定清单两项技术阻塞。
2. **dispatch-gate 完整证据**：`evidence/cue_batch4_dispatch_gate_evidence.txt` 含五段草稿全文、gate 运行输出 `PASS sha256:2cf40f739b60`、草稿完整 sha256 `2cf40f739b603198f7f5ae9d529a42cf2fa0ebc403a73990db7ec47f431e395d`。
3. **编排器固定清单**：`evidence/cue_batch4_orchestrator_fixed_list_excerpt.txt` 含 orchestrator `TASKS` 全文（task3–8 objective 与 Rev10 逐字一致）、`FIXED_TICKETS` 六工单与 Rev10 映射一致、`ticket = FIXED_TICKETS[idx]` 使用点、编排器文件 sha256 `a0d787fd4675316c1619cbc3ce0989415121feb3e50a0f5c04841f23a5b7cdb6`。

PASS 后按计划派发剩余 6，零人工、异常停批，证据推仓送审。
