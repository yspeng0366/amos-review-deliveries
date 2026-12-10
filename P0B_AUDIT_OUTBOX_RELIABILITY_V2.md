# Outbox 可靠性 V2
IntegrityError 仅 dedupe_key 已存在才幂等成功，否则 attempts+1/退避/20 次死信；PG SKIP LOCKED；健康指标 pending/最老年龄/delivered_total/last_success/last_error/分类/dead/deliverer_alive；后台线程 5s、stop 机制；死信查询/重放审计。PG 并发/崩溃恢复 NOT RUN。
