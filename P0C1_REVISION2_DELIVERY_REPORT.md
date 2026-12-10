# P0-C1 Revision 2 交付报告
- 复审: REVIEWS/P0C1_IMPLEMENTATION_REVISION1_REVIEW_20261211.md (ec5c26e) NEEDS REVISION 三阻塞
- 实现仓 HEAD: 4bd7b5de7e150f8f555c3a548a23a987fc331c0c (parent 8017f42); 快照 impl-snapshot/
- C1-R1 行锁串行化: lease.lock_task() PG SELECT FOR UPDATE+populate_existing, validate_lease/receipt_replay/result 重放/cg_cancel 共用同一任务行锁, 锁内重校验 owner/lease/fencing/execution/deadline/状态; progress 条件 UPDATE 含 lease/fencing/status/cancel; result 胜出清 cancel 标志; 事件/receipt/outbox 同事务。先提交者胜、后到者 404/409。
- C1-R2 真实多进程证据 (evidence/p0c1_rev2_tests.txt): PG-21 双进程限流总量不翻倍 [3x200+3x429]; PG-22 八进程抢槽 G=4 (4 OK/4x429, 释放回收) + PG-22b 真实 uvicorn HTTP 长轮询等 3.1s 空返回槽释放; PG-23a 子进程启动门禁混合G/pool fail-fast; PG-23b 持槽排空切换 4->2 采样恒<=4 + 反向混合G拒绝; PG-23c 排空超时中止恢复 + kill-mid-drain 后幂等续办; PG-24 真实 scanner 进程 3.2s 裁定 (<=30 SLA) + advisory 单例 + kill/restart 无重复事件; PG-25 双进程竞态 cancel-ack vs result 一胜、cg-cancel vs result 串行、release vs renew 串行。
- C1-R3 启动门禁: api._startup 调 ensure_config (集群G一致/draining 拒绝) + assert_pool_budget(实际 Engine pool); db.create_engine 真传 DB_POOL_SIZE/DB_MAX_OVERFLOW (PG), 公式 pool+overflow>=G+7 且 pool>=7。
- 回归: 全套 SQLite 276 passed/5 skipped; PG16 临时库 migration up->down006->up + PG-19..25 全 PASS。
- 状态: CI BLOCKED (无 workflow run), PostgreSQL PARTIAL; 未进 C2/生产/R11/M2-1B。
