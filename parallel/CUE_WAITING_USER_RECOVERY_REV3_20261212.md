# Cue waiting_user 回收 Rev3（2026-12-12，回应 r2 REVISE 925a944）

dispatch-gate PASS sha256:06358afc0387（输入与输出入仓）。
父门 PASS sha256:998a9d33554c。状态仍 PARTIAL：未部署生产、
未重派任务A、未派任务B、未改 batch4 ledger。结论以复审
回仓为准，不自宣 PASS。

## r2 要求
Add database-backed concurrent recovery-claim and duplicate
terminal-delivery tests using the production locking semantics;
demonstrate durable cap enforcement under competing workers,
then submit a new fixed SHA.

## 并发测试（source_snapshot/tests/test_cue_waiting_recovery_rev3.py）
文件型数据库+真实连接池（WAL、busy_timeout），竞争工作者各持
独立连接/事务，驱动真实 process_task / acquire_lease /
claim_waiting_recovery 路径。默认内存 StaticPool 单连接无法
表达并发事务，故 Rev3 用文件库；生产 PostgreSQL 同代码路径为
FOR UPDATE + CAS。
1. 并发租约认领：8 线程同时 acquire_lease，恰 1 赢家，
   其余 7 个 StaleFencing。
2. 并发重复投递：8 工作者同时 process_task（provider 已
   succeeded，poll 带延迟放大竞态窗）：终局恰 1 次
   result_applied、collect 恰 1 次、submit 恒 1，失败者仅
   StaleFencing 或见终局返回。
3. 竞争下持久上限：预置 cap-2 次尝试，8 工作者两轮竞争
   投递（真 waiting）：仅被认领的 2 次 poll，尝试事件恰
   WAITING_RECOVERY_CAP=30 不超，任务停放 waiting_user；
   第三轮竞争仍零 poll。
4. 终局后并发重复投递：8 工作者全返回 succeeded，零 poll、
   零 collect、result_applied 仍恰 1。
连跑 10 轮全绿（每轮 4 passed）。

## 租约 CAS 修复（source_snapshot/app/tasks.py）
并发测试暴露 acquire_lease 读-查-写窗口：行锁为咨询性语义
时（SQLite）两名竞争者可同时读到空租约并双双写入。
acquire_lease 改原子 CAS 条件更新：仅当租约仍空/属己/已过期
时更新才落盘，rowcount!=1 回滚抛 StaleFencing。PostgreSQL
上 FOR UPDATE 先串行化、CAS 同步成立；过期比较按方言选
aware/naive 时间，避免会话时区误判。

## 测试证据
- Rev3+Rev2：11 passed exit_code=0
  （evidence/cue_waiting_rev3_tests_output.txt）
- 全套：278 passed, 15 skipped exit_code=0
  （evidence/cue_waiting_rev3_full_suite_output.txt，Rev2 的
  274 + 新增 4）

## 边界
未部署生产；PASS 后生产部署与任务A 存量回收仍须另行授权。
