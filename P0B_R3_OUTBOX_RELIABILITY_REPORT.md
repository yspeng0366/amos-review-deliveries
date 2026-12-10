# R3 Outbox
savepoint 局部回滚（无外层 rollback）、event_fingerprint 规范化哈希、同 key 同指纹幂等/异指纹冲突失败、非 dedupe IntegrityError 失败退避、健康指标 running/pending/oldest/delivered/failed/dead/last_success/last_error、后台异常记录分类不静默。PG 三投递器并发 10 事件不重复实测；崩溃恢复/死信 PG 未全覆盖 PARTIAL。
