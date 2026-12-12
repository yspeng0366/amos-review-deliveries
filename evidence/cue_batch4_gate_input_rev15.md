目标：Cue 第四批剩余 6 项计划 Rev15 送审，回应 r14 REVISE 两项阻断，复审 PASS 后才派发 task3–task8。
只读步：读 r14 复审原文 1716815、Rev14 交付 d11e036、编排器与 helper 快照、真实账本锚点形状。
执行步：离线补强 provider 路验收绑定与恢复账本锚点语义校验，补负向测试，源码快照、测试脚本与原始输出、gate 输入与完整输出、manifest 与 hashcheck 入交付仓，写 pending 指针推送送审。
边界：复审 PASS 前不派发 task3–task8，不连生产，不做备份或恢复，不碰凭据原文，不登录任何账号；Cue 单账号，剩余最多 6 项、整批累计硬顶 8 项，零人工，异常停批不重派。
证据：两项阻断逐项修复说明、96 项离线测试原始输出与退出码、manifest 哈希与 hashcheck、gate 输入全文与完整 stdout/stderr 及退出码、交付提交号与远端回读一致性。
计划明细（gate 覆盖范围）：授权为 2026-12-12 02:44 CST 复审对话代发句，剩余 6 项、硬顶 8、PASS 后派发；固定任务 task3 unknown 自动续驱验收标准、task4 灰度扩围波次设计、task5 注册表健康巡检模板、task6 事件链审计要点、task7 额度守护规则草稿、task8 并发2验收报告栏目。
计划明细：固定工单号 task3 AMOS-OPS-20261212-4db0544d、task4 AMOS-OPS-20261212-cd746276、task5 AMOS-OPS-20261212-803110ee、task6 AMOS-OPS-20261212-6b9752e9、task7 AMOS-OPS-20261212-665df2bf、task8 AMOS-OPS-20261212-3f1019e4；波次并发 2，wave2=task3/4、wave3=task5/6、wave4=task7/8，波间对账门全过才进下一波。
计划明细：额度守护为批前基线、单波下降上限 200、剩余段累计下降上限 600、余额低于 1000 停批；回滚点为派发前数据库备份与 pg_restore --list 校验，异常只停批留证、不自动恢复、不重派已派工单。
计划明细：对账三路为数据库路（dispatch/turn/event/request_id 逐值绑定与全局唯一）、全局增量路（每波计数增量与基线锚点语义连续）、provider 路（全分页扫描、事件 ID 去重、provider_ref 与工单绑定、task.detail 成功与终态、工单标记 user/assistant 各一）；任一路失配整波停。
计划明细：恢复守卫严格校验账本 schema、batch、连续 index 前缀、固定工单映射、wave 一一对应、wave_pass、每任务 provider_scan_final 绑定、counts/global_delta/credits 锚点语义连续、backup 路径与 mode 与 TOC 锚点，任一缺失或矛盾 fail-closed 且不回退 fresh 路径；helper 动态值严格格式校验并以 psql 变量绑定，值不进入 SQL 文本。
