# R4-1 PG 隔离
删除 DROP SCHEMA public；tests/pg_guard.py：AMOS_ALLOW_DESTRUCTIVE_TEST_DB=1 + 随机临时库 amos_test_<12hex> + current_database/current_user/PG16 校验 + 误导名拒绝测试；清理只删本轮临时库。实测 ephemeral db 创建/迁移/删除通过。
