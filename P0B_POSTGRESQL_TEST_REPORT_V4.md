# PostgreSQL V4（本地 16.2，临时库）
PASS：PG-01 身份、02 scope、03 过期410、04 撤销401、05-08 IDOR、09 bootstrap并发、10 幂等并发、11 outbox并发、13 dedupe冲突、14/15 transfer fencing、16 双转交竞态、18 migration 001→006→005→006。未覆盖：PG-12 崩溃恢复、PG-17 审计DB故障503。=> PARTIAL。2 passed（PG 套件）。
