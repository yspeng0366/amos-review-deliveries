# Cue 第四批剩余 6 任务派发计划（r7 PASS 后独立审查）

dispatch-gate PASS sha256:222c74c55d93。本文件只请求计划审查，不派发。

## 授权
用户 2026-12-12 01:37 CST 明确授权第四批扩围（选项确认「继续扩围下一批」）：8 个真实只读文本任务、并发 2、零人工收口、恰好一次对账、异常停批回滚。wave1 2/8 已完成并经 r7 PASS 关闭对账证据；本计划为剩余 6/8，不超硬顶、不重试已完成任务。

## 计划
- 3 波 × 并发 2（每波两任务先 planned 再等待），Cue 单账号，串行波次。
- 派发前：新冻结 DB 备份（pg_restore 可解析）+ 基线快照（health/registry/counts/credits）。
- 零人工：manual coordinator/run 禁止；parent+child 自动合成。
- 停步：任一任务非 succeeded、unknown 积压、credits 单扣 >100 或 <1000、对账任一路不平、监控失效——立即停批不续派。
- 对账判据 = r7 PASS 的 v5 标准：turn 集合封闭、submitted request_id 逐值绑定、typed defer 配对、newest-first 窗口、ticket 绑定、三路（DB/全局增量/provider 工单）恰好一次。
- 完成后证据推仓固定 SHA 送审；其他 agent 不碰。
