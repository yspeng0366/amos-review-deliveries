# P0-C1 交付报告
- 方案: P0C_SCHEME.md Rev5 4161600 PASS; 用户 2026-12-11 批准 C1 实施
- 实现仓 HEAD: 8017f422543d27db2e0b756740219f31ba4325f0 (parent b73d299)
- 范围: claim/ack/renew/progress/result/release/cancel-ack、统一裁定(惰性+扫描器)、claim 幂等插入优先、release/cancel-ack receipt 重放返回现状、max_claims=5 终局、取消202+宽限冻结+cancel后renew/progress/release 409、跨进程限流桶、长轮询槽位表双层+long_poll_config 集群G门禁/排空切换、迁移007(task_type回填/新表/部分唯一索引/CHECK)
- 未做: C2 Artifact 上传、生产部署/迁移、R11/M2-1B
- 证据: evidence/p0c1_tests.txt — SQLite P0-C1 8 passed; PG16 临时库 migration up->down006->up + PG-19..24 全 PASS(并发领取无双领/幂等双进程/限流/槽位隔离/混合G拒绝+排空/scanner); 全套 sqlite 274 passed 5 skipped, 2 alembic offline 失败已修守卫复跑 10 passed
- 状态: CI BLOCKED(无 workflow run), PostgreSQL PARTIAL(仅新增场景), at-least-once 明示
- 已知简化: 长轮询 poll 与槽位同 session 语义以单连接请求实现; scanner 真实进程长跑证据以 run_once+advisory lock 代码与 PG-24 为据, 未做 kill/重启长跑
