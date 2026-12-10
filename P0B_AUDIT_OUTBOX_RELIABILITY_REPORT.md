# AuditOutbox 可靠性报告
实现：audit_log.dedupe_key DB 唯一；PG FOR UPDATE SKIP LOCKED 原子领取；失败 attempts+1、指数退避上限 300s、20 次死信 failed；metrics(pending/dead/最老年龄)、死信查询/重放(审计)；后台投递线程启动于 app startup、5s 周期、daemon 停止随进程；enqueue 与业务同事务。sqlite 投递/去重测试通过。PG 并发双投递器/崩溃恢复：NOT RUN（CI BLOCKED），不宣称通过。
