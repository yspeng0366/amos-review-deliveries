# P0-B 安全测试报告
SQLite 实测（tests/test_p0b_identity.py，3 passed）：跨 owner task/events/result/Artifact/cancel 统一 404；同键跨 owner 独立不可探测；owner 注入 422；过期 410、撤销后 401、轮换旧凭据失效；错误类型 403；Muse 他人持 lease 字段 404；bootstrap 二次 409；拒绝审计入 outbox。PG 并发/越权：NOT RUN（CI BLOCKED）。
