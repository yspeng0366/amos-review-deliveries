# Cue 第四批剩余 6 任务派发计划 Rev19（回应 r18 REVISE `73ae46a`，Rev18 交付 `3da3ed1`）

授权与计划本体同 Rev18：2026-12-12 02:44 CST 复审对话代发授权，剩余 6 项（task3–task8）、整批累计硬顶 8、复审 PASS 后才派发；固定任务与工单号、wave2=task3/4、wave3=task5/6、wave4=task7/8 并发 2、波间对账门、额度上限、备份回滚点、零人工、异常停批不重派均不变。本轮只做离线修复+补证+送审，未派发、未连生产、未部署、未做备份/恢复。账本 schema 为 `cue-batch4-remaining6/v4`，旧账本拒绝。

## 阻断修复 CUE-R18-1：fresh 初始账本 schema 初始化为 v4

r18 判定成立：Rev18 编排器模块级初始 `ledger` 写死 `"ledger_schema": "cue-batch4-remaining6/v3"`，而严格恢复校验只接受 `LEDGER_SCHEMA = "cue-batch4-remaining6/v4"`；fresh 路径原样 `save()` 该初始账本，中断重启后 `validate_resume_ledger` 以 unknown schema 拒绝恢复，v4 下可恢复性被自身初始化破坏。

Rev19 修复：`BATCH_ID`/`LEDGER_SCHEMA` 常量上移到初始账本构造之前，初始账本以 `"batch": BATCH_ID, "ledger_schema": LEDGER_SCHEMA` 构造，fresh 首次保存即为 v4；源码中不再保留 v3 字面量。旧 v3 账本继续 fail-closed，不做静默迁移（迁移须另行复审）。

## 离线测试

`evidence/cue_batch4_rev19_offline_tests.py` 139 项全过，原始输出与退出码在 `evidence/cue_batch4_rev19_offline_tests_output.txt`：Rev18 的 135 项全量保留；新增 4 项回归——fresh 初始账本 schema 恰为 v4 常量、源码无 v3 字面量且初始构造引用常量、fresh 首次 `save()` 落盘即 v4 且长成 [3,4] 对账前缀后保存/重载经 `validate_resume_ledger` 严格校验通过（done=2，不因 schema mismatch 拒绝）、legacy v3 schema 账本仍被拒绝。

源码快照 sha256：orchestrator `4bef90eb45cefcde19087bfdf4b4030eec0e3d31eb9a6b9566051348c5d15e8e`、vps_helper `40aeed050085899abc0fae8b318a13f311c80f93ac7f870e3bbe97dd5a870a45`（未改）、离线测试 `8ae2a6da359f1e38e8d8c72875678ef26d0a9a3219e535f919e50bfa054b300e`、gate 输入 `f240052177d1316a89ecea843bb3db8f05fa51c1444239ef0a5886bb7a40eebc`（gate PASS sha256:f240052177d1，LOW 16 分；父任务门 PASS sha256:da9b4963f447）。

## 派发前硬门（不变）

即使 Rev19 复审 PASS，task3 派发前仍须完成生产关联键前置门：生产事件写入方把 `turn_id`（= `adapter_turns.id`）写入 `dispatch_deferred_conversation_busy.detail` 并部署+回读验证相等；未完成前不得派发，旧事件无 turn_id 一律 fail-closed。PASS 后先过该硬门，再按既定计划派发剩余 6，零人工、异常停批，证据推仓送审；结论以复审回仓为准，不自宣 PASS。
