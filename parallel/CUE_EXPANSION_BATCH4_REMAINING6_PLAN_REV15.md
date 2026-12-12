# Cue 第四批剩余 6 任务派发计划 Rev15（回应 r14 REVISE `1716815`，Rev14 交付 `d11e036`）

授权与计划本体同 Rev14：2026-12-12 02:44 CST 复审对话代发授权，剩余 6 项（task3–task8）、整批累计硬顶 8、复审 PASS 后才派发；固定任务与工单号不变（task3 `AMOS-OPS-20261212-4db0544d`、task4 `AMOS-OPS-20261212-cd746276`、task5 `AMOS-OPS-20261212-803110ee`、task6 `AMOS-OPS-20261212-6b9752e9`、task7 `AMOS-OPS-20261212-665df2bf`、task8 `AMOS-OPS-20261212-3f1019e4`），wave2=task3/4、wave3=task5/6、wave4=task7/8 并发 2，波间对账门、额度上限（单波下降 ≤200、段累计 ≤600、余额 <1000 停）、备份回滚点、零人工、异常停批不重派均不变。本轮只做离线修复+补证+送审，未派发、未连生产、未做备份/恢复。

## 两项阻断修复

1. **CUE-R14-1 provider 路验收绑定**（orchestrator 新增 `provider_scan_problems`，`request_id_problems(ch, provider_ref, scan, ticket)` 实际调用，调用方传本任务固定 ticket）：分页与事件 ID 去重不再单独构成通过。扫描必须同时满足：`scan.provider_ref` 与本任务 provider_ref 精确相等、`scan.ticket` 与固定工单号精确相等、`task_detail_http==200`、`task_status` 为已实证终态 `stopped`（batch3/batch4 wave1 全部已验收扫描均为此值；其他状态含未实证的终态样字符串一律 fail-closed，扩充须有实证并复审）、`last_has_more` 严格为 False、total_events≥2 且 unique==total、`marker_events` 非空且恰含一条 user_message 与一条 assistant_message（id 非空互异、sha256 64 位十六进制）、`user_count`/`assistant_count` 与 marker 实际计数一致且各为 1。空扫描、仅分页字段的 Rev14 fixture、错 ref、错 ticket、detail 404/500、非终态、空 marker、缺 user/assistant、重复 marker 均产生 problem 使任务与整波停。
2. **CUE-R14-2 resume 账本锚点语义校验**（`validate_resume_ledger`）：`global_delta` 键集须恰为 tasks/dispatches/turns/delivered/succeeded/unknown/in_flight，固定增量逐值等于期望（4/2/2/4/0/0）且与 counts_before→baseline_after.counts 差值逐项相等，turns 增量 ≥2 且与计数差相等；counts 连续性逐波绑定（首波 counts_before==baseline.counts、次波 counts_before==前波 baseline_after.counts、alembic 全程不变）；credits 连续性逐波绑定（首波 credits_before==credits_segment_start、次波 credits_before==前波 credits_after.total、credits_after.http==200、单波下降 0–200 不许增加、余额 ≥1000、段累计下降 0–600 不许负下降）；baseline 与每波 baseline_after 的 health/ready/cue(healthy, revision 6)/六容器 restart_count 连续性全校验；backup 锚点补路径形态（`/root/amos-backups/amos-db-cue-batch4-<UTC时间戳>.dump`）、mode 恰 `0o600`、TOC Entries>0、table_data_entries>0、at_utc 非空。另每任务 `provider_scan_final` 须通过同一 provider 绑定校验。任一矛盾 fail-closed，main 打印 REFUSE，不回退 fresh 路径。

Rev14 已验收项保持：resume 身份/连续前缀/固定工单校验、helper SQL 参数绑定与格式拒绝、request_id 逐值绑定与全局唯一、gate 证据可复核。

## 离线测试

`evidence/cue_batch4_rev15_offline_tests.py`（仓内可直接运行，无网络/无 VPS/无派发）96 项全过，原始输出与退出码在 `evidence/cue_batch4_rev15_offline_tests_output.txt`：Rev14 全部 52 项保留（resume 正例/负例、helper 绑定、request_id 负向、分页、main REFUSE；fixture 升级为语义自洽的真实锚点快照形状）；新增 provider 绑定负测 18（错 ref/ticket、404/500、非终态/缺失/未实证终态、空 marker、缺 user/assistant、重复 marker、count 字段撒谎、marker id 重复/sha 无效、空扫描、Rev14 分页-only fixture、total 过小、last_has_more 缺失，全部走实际对账谓词）；新增锚点语义变异负测 26（global_delta 错值/与计数矛盾/缺键/多键/turns 过小、counts 连续性断裂、alembic 变化、credits 增加/超降/连续性断裂/段起点不符/http 非 200/低于下限/累计负下降、backup 路径/mode/TOC/table_data、baseline health/cue、restart 变化、任务 scan 错绑/空 marker/缺失）。

源码快照 sha256：orchestrator `04fe857ae65a2430da249b3b2300031bb7ca9e4a1d46304df68dd07839a5d61f`、vps_helper `321ce1d2df0f57d55350e720cd00cdaf88163673fbcfa2c6aee58ede6d1331bf`（未改）、离线测试 `814a1457393c0a26842d7f72dfd1cfb93080f4240c6ba88a97777b2d3929b721`、gate 输入 `f28673cd4fc39dd9ae5691d93535e0d164249b84a4d0b0abf99075773ff81851`。

PASS 后按既定计划派发剩余 6，零人工、异常停批，证据推仓送审；结论以复审回仓为准。
