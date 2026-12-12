# Cue 第四批剩余 6 任务派发计划 Rev14（回应 r13 REVISE `05b50c5`，Rev13 交付 `b03b694`）

授权与计划本体同 Rev13/Rev10/Rev9：2026-12-12 02:44 CST 复审对话代发授权，剩余 6 项（task3–task8）、整批累计硬顶 8、复审 PASS 后才派发；固定任务与工单号不变（task3 `AMOS-OPS-20261212-4db0544d`、task4 `AMOS-OPS-20261212-cd746276`、task5 `AMOS-OPS-20261212-803110ee`、task6 `AMOS-OPS-20261212-6b9752e9`、task7 `AMOS-OPS-20261212-665df2bf`、task8 `AMOS-OPS-20261212-3f1019e4`），wave2=task3/4、wave3=task5/6、wave4=task7/8 并发 2，波间对账门、额度上限（单波下降 ≤200、段累计 ≤600、余额 <1000 停）、备份回滚点、零人工、异常停批不重派均不变。本轮只做离线修复+补证+送审，未派发、未连生产、未做备份/恢复。

## 四项阻断修复

1. **Resume guard 严格校验**（orchestrator `validate_resume_ledger`）：账本须带 `ledger_schema=cue-batch4-remaining6/v2` 且 batch 精确匹配、stop 为空、授权标记含 02:44；tasks 只能是连续前缀 [3,4] 或 [3,4,5,6]（乱序/重复/部分/已完成 6 全拒），每项 wave（3/4→2、5/6→3、7/8→4）、固定 ticket、title、confirmation 身份、parent/child/provider_ref 非空且互不重复、reconciliation_pass=true 且 problems=[] 逐项核对；waves 须与前缀一一对应（[2] 或 [2,3]），每波 wave_pass=true、problems=[]、counts_before/baseline_after.counts 锚点结构完整（计数键齐全、unknown/in_flight=0、alembic 非空）、credits_before/credits_after.total/global_delta 齐全，credits_segment_start 与余额界（≥1000、段下降 ≤600）、baseline 六容器 restart_count、backup 锚点（pg_restore_list_exit=0、bytes>0、sha256 64 位十六进制）全校验。任一缺失/矛盾/未知版本抛错，main 打印 REFUSE 并退出，**不回退 fresh baseline/backup 路径**；fresh 仅当 ledger.json 不存在。
2. **SQL 注入面消除**（helper）：动态值不再拼进 SQL 文本。`psql(sql, params)` 经 stdin 喂 SQL，值以 psql 变量绑定、SQL 中只出现 `:'name'` 占位符；且绑定前严格格式校验——request_id 必须为 UUID 形态（生产 delivered 行实证），task id 限 `[A-Za-z0-9][A-Za-z0-9._-]{0,127}`，引号/分号/空格/反斜杠/空值/恶意构造在发查询前 fail-closed 拒绝。parent、child、request_id 三处原拼接点全改。
3. **request_id 对账负向控制**（orchestrator 纯函数 `request_id_problems`，对账路径实际调用）：delivered/submitted request_id 缺失、空、多条、两者不等、submitted provider_ref 不符、全局计数 ≠1 或缺失、provider 扫描缺失/分页未完（last_has_more）/事件 ID 重复，逐一产生 problem 使该任务与整波停。字段路径依据：`adapter_turns.detail->>'request_id'`（manus_cue delivered 标记 detail={"request_id":...}，wave1 真实行 UUID 实证）；`task_events` submitted 的 `detail->'detail'->>'request_id'` 与 `detail->>'provider_ref'`（tasks.py `_event` submitted detail={"provider_ref":...,"detail":result.detail}，result.detail 含 request_id）。依据与 fixture 写在测试脚本头部，可运行正反例见证据。
4. **Gate 证据可复核**：gate 输入全文入仓 `evidence/cue_batch4_gate_input_rev14.md`（覆盖授权、固定任务/工单、波次、额度、回滚、对账、恢复守卫与 SQL 绑定全计划），证据文件记准确命令、Python 3.12.3、dispatch-gate.py sha256、输入 sha256、完整 stdout/stderr 与 EXIT=0，全部纳入 manifest。

## 离线测试

`evidence/cue_batch4_rev14_offline_tests.py`（仓内可直接运行，无网络/无 VPS/无派发）52 项全过，原始输出与退出码在 `evidence/cue_batch4_rev14_offline_tests_output.txt`：resume 正例 2 + 负例 20（乱序/重复 index、错 ticket/batch/schema、wave 缺失/不匹配、wave_pass=false、锚点缺失、backup 缺失、stop、部分、未对账、confirmation 不符、provider_ref 重复、title 不符、已完成 6、main 端到端 REFUSE 不回退 fresh）；helper 格式与绑定 12（UUID 正例、8 类恶意值拒绝、值只在 argv 绑定不在 SQL 文本、恶意值不达 subprocess）；request_id 对账 14（正例 + 13 负例）；provider 分页 3（40 页仍有 cursor 抛错、事件 ID 重复抛错、正常两页通过）。

源码快照 sha256：orchestrator `3b0a233118242f0c647783712939d9a49a0f87fa9afa16e8db1ce2d628c4d043`、vps_helper `321ce1d2df0f57d55350e720cd00cdaf88163673fbcfa2c6aee58ede6d1331bf`、离线测试 `939e76a5b51401fbcf34544ac57781b81427f5c447f267d73db0ddce34836702`、gate 输入 `5f87ede6e9933cbc637a1b222441745c498c337d5d8753c2a6f987d12259416a`。

PASS 后按既定计划派发剩余 6，零人工、异常停批，证据推仓送审；结论以复审回仓为准。
