# P0-B 首批交付报告（身份认证与对象级授权）

基线：合同 V3.1，审查 29c6bde；实现仓父 commit 974f6c3914291ec1d4635af7ea33b2addf7cf211。仅非生产，未改生产/证据，未启 R11/M2-1B/Provider，未进 P0-C。

## 实现
- 三 principal（chatgpt/muse/admin）+ credentials HMAC-SHA256+pepper 版本哈希存储（pepper 环境注入不入 DB/日志）、过期 410 credential_expired（CC-01）、撤销、轮换（rotation_version）。
- ADMIN bootstrap 一次性初始化（已有 admin 后 409 停用）。
- 服务端 context + owner_principal_id 绑定；请求体 owner 注入 422。
- ChatGPT task/events/result/Artifact 全链路 owner 条件、越权统一 404；Artifact 联表 Task owner 权威；Muse 租约绑定读取（lease_owner=principal+lease_id+fencing+未过期），他人持相同 lease 字段 404。
- effective owner+idempotency_key 复合幂等（ADMIN 代创建以目标 owner 为范围，created_by 入审计）；同键异内容 409。
- audit_outbox 同事务落盘（含拒绝）+ 异步投递 audit_logs 去重。
- Migration 006：前置检查不猜历史 owner（NULL 不对外暴露）、复合唯一索引、downgrade 跨 owner 重复 key 预检拒绝。
- 附带修复：pyproject setuptools 包发现（基线 uv sync 构建失败）。

## 测试（实测）
- SQLite：tests/test_p0b_identity.py 3 passed（bootstrap 一次性、IDOR、幂等、Artifact、审计 outbox、410/撤销/轮换、Muse 租约隔离）；全套 268 passed/16 skipped（修复 alembic offline 后 test_alembic_url 通过，P0-B 相关 5 passed/1 skipped）。
- Migration 006 sqlite 最小 schema up/down/up 实测通过，历史任务 owner 保持 NULL。全链 sqlite 在既有 005（PG 专用 BIGINT ALTER）失败，属既有问题非 006 引入。
- PostgreSQL：NOT RUN（无一次性 PG、CI BLOCKED），不以 SQLite 替代；tests/test_p0b_postgres.py 已备，AMOS_PG_TEST_URL 设置后运行。
- CI：workflow 已编写（PG16/Redis7/uv locked/pytest），push 权限见交付仓报告；未实际运行不称 PASS。

## 固定 SHA 与审查可见性
- 实现仓 commit `04f3eb781fce275da115274be5eaead0779cadd5`（父 974f6c3914291ec1d4635af7ea33b2addf7cf211），13 文件变更，已 push 私有仓。
- 私有仓审查方不可读：脱敏源码快照已同步至交付仓 `p0b_snapshot/`（新模块/models/migration006/测试/CI workflow，无凭据无秘密）。
- CI workflow push 再次被平台拒绝（token 无 workflow scope）：CI BLOCKED，未运行，无运行链接，不称 PASS。解锁须用户给 token 加 workflow scope 或网页端添加 workflow。
