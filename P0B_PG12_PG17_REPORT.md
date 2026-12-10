# PG-12 / PG-17 补测（本地 PG 16.2 临时库）
PG-12 崩溃恢复：AuditLog 已写、outbox pending（崩溃点），重启投递后 delivered 且审计仅 1 行 PASS。
PG-17 审计 DB 故障：重命名 audit_outbox 模拟故障，transfer 返回 503 且 owner 未变 PASS（修复前为 500，已修 enqueue 入事务 try）。
PG 套件 2 passed + sqlite P0-B 7 passed。CI 仍 BLOCKED（workflow scope，无 run URL）。
