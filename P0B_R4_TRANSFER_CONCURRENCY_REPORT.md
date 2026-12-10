# R4-3 Transfer
行锁全程、唯一约束兜底、特定 uq_task_owner_idempotency 冲突回滚 409、其余异常不转 409；双 ADMIN 并发转交实测 [200,200] 同目标、owner 正确、fencing 递增。竞态旧 lease 写入 PG 未全覆盖 PARTIAL。
