# P0-B 安全测试报告（sqlite 实测）
4 passed：bootstrap 一次性+旧 Bearer 401、IDOR 全链路 404、幂等双向重放、410/撤销/轮换/403、Muse 租约隔离、ADMIN 覆盖与 reason、OpenAPI 路由、审计拒绝入 outbox。PG 并发（bootstrap/幂等/outbox）：NOT RUN。
