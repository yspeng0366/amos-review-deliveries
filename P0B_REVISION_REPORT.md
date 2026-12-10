# P0-B 复审修订报告（R1–R10）

实现仓 commit `37e1a79b2351b9a62871db566c01c3f9a9a97244`（父 04f3eb781fce275da115274be5eaead0779cadd5，基线父 974f6c3）；交付仓父 eb9651d。仅 P0-B，未进 P0-C/D/E/F，未改生产/Provider/R11/M2-1B。

| 项 | 状态 |
|---|---|
| R1 完整快照 | PASS：P0B_SOURCE_SNAPSHOT 19 文件（16 变更+uv.lock/.python-version/CI workflow），逐文件校验 match=19/mismatch=0，见 P0B_SOURCE_SHA256SUMS.txt |
| R2 Router 注册 | PASS：真实 app OpenAPI 含 /chatgpt/v1、/muse/v1、/admin/v1 共 30 路径（P0B_AUTH_ROUTE_MATRIX.md），测试经真实 app |
| R3 关闭旧 Bearer 旁路 | PASS：旧业务路由改正式 ADMIN principal+scope；bootstrap token 作 Bearer 401（测试实测）；conftest 改种子正式凭据 |
| R4 ADMIN 映射 | PASS（路由层）：Registry/Provider/principal/credential/config/task 查/代创建/取消/转交/Artifact/审计/outbox 管理均有路由+scope+审计，reason 校验 |
| R5 AuditOutbox | PARTIAL：dedupe_key DB 唯一、PG SKIP LOCKED 代码、退避/20 次死信/metrics/重放/后台投递线程已实现；PG 并发实测 NOT RUN |
| R6 幂等摘要 | PASS（sqlite）：digest 排除 target_owner，双向重放测试通过；并发唯一冲突捕获重读已实现，PG 并发 NOT RUN |
| R7 Bootstrap 原子 | PARTIAL：bootstrap_state 单行 PK 原子占用；真实并发测试需 PG，NOT RUN |
| R8 Migration 006 | PARTIAL：FK/复合唯一/历史 owner NULL/downgrade 预检；sqlite 最小 up/down/up 通过，PG 全链 NOT RUN |
| R9 测试 | PARTIAL：P0-B sqlite 4 passed、全套相关 43 passed；PG 部分 NOT RUN |
| R10 PG/CI | BLOCKED：workflow push 仍被 token workflow scope 拒绝，无 run URL，不称 PASS |

九项状态：源码完整性 PASS、身份认证 PASS(sqlite)、对象级授权 PASS(sqlite)、ADMIN 覆盖 PASS(路由)、Migration PARTIAL、审计可靠性 PARTIAL、SQLite PASS、PostgreSQL NOT RUN、CI BLOCKED。
