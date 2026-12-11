# AMOS 并行 B：PG PARTIAL / CI BLOCKED 缺口收敛（2026-12-11）

基线：实现仓 HEAD 6d05db2（Rev5，Rev6 在主工作区并行改，本轮用隔离 worktree 未碰）；交付仓 2813b44。

## 本轮新证据（本地真实 PG16.2，socket /tmp/pgtest:54329，非生产）
- PG 四套件在 Rev5 代码上重跑：`test_p0b_postgres + test_p0c_postgres + test_p0c2_postgres` = **4 passed / 176s**（含 PG-26..33、双进程 PG-29a/b、迁移 008 up/down/up）。Rev3–5 代码未破坏既有 PG 场景。
- 新增探针 `test_pgci_probe.py`（本目录，未入仓，等 Rev6 落定后并入）：PG 行锁竞争下 `_bound_db_timeouts` SET LOCAL lock/statement bound 生效，剩余预算 1s 时锁等待 **1.00s 失败关闭**，释放后新会话正常。**1 passed**。这是 Rev4 PG 分支此前只有代码可查、没有运行证据的缺口，现已补。
  - 附带发现：`_bound_db_timeouts(db, proc_start)` 参数是处理开始时刻不是 deadline，传错会给满额（lock cap 5s）；调用点均传 proc_start 正确，仅探针首版传错，已修正。

## PG PARTIAL 确切剩余缺口
1. Rev3 存储硬截止 / Rev4 失败审计有界 / Rev5 连接恢复：PG 侧仅探针级证据（SET LOCAL bound），无 PG 版 HTTP 故障注入全链（上传卡死+锁竞争+审计 audit_written=false 在 PG 上未跑；SQLite 版有）。
2. `test_postgres_integration.py`（20 测）长期被排除在全套外（既有 errors），未在 PG 上全绿过；需 AMOS_PG_TEST_URL+ALLOW_RESET 单独跑并修。
3. 全套 328 passed 中 6 skipped 为 PG-gated；PG 环境下全套（而非仅 PG 套件）未跑过。
4. PG 环境是 /tmp 临时 pgserver，无 Docker/系统 PG；不可复现性本身是缺口（CI 的 postgres:16 service 可解）。
5. Redis 行为仅 CI workflow 里有 probe，本地未验。

## CI BLOCKED 确切缺口
- workflow 已写好但未入库：`amos-hub-impl/.github/workflows/ci.yml`（untracked，postgres:16+redis:7 service、uv lock --check、uv sync --locked、redis probe、pytest -q）。
- 阻塞唯一原因：当前 GitHub token 无 `workflow` scope，push workflow 文件被拒（实测）。无任何 run URL。
- 解锁二选一（须用户）：① 给 token 加 workflow scope；② 网页端手动建 `.github/workflows/ci.yml` 粘贴现有内容。解锁后首跑预期暴露：test_postgres_integration 既有 errors、PG-gated 6 skipped 转跑、redis probe。
- 注意 ci.yml env 里 AMOS_PG_TEST_URL 指向固定库 amos_m20_test，与 pg_guard ephemeral 模式不同；首跑前建议对齐（PG 套件用 AMOS_PG_ADMIN_URL，ci.yml 未设 → PG 套件在 CI 里仍 skip）。**这是可本地先改的**：ci.yml 加 `AMOS_PG_ADMIN_URL=postgresql+psycopg://amos_test:***@127.0.0.1:5432/postgres` + `AMOS_ALLOW_DESTRUCTIVE_TEST_DB=1`。

## 可本地补清单（按性价比）
1. [已补] PG SET LOCAL bound 探针 → Rev6 后入仓 `tests/test_p0c2_pg_bound.py`。
2. ci.yml 补 AMOS_PG_ADMIN_URL 两行（本地改文件，等 workflow scope 一起推）。
3. PG 版 Rev4 锁竞争 HTTP 故障注入（复用 rev4 测试骨架换 PG URL）——约半天内可做，关缺口 1。
4. 单独跑 test_postgres_integration 定位 errors 并修——关缺口 2，CI 首跑前必做。
5. PG 环境跑全套 pytest（DATABASE_URL 指 PG）——关缺口 3，耗时约 3–5 分钟级可今晚跑。

## 结论
PG 已从「Rev2 旧证据」推进到「Rev5 代码 PG 四套件全过 + Rev4 bound 探针过」；PARTIAL 仍成立（缺口 1–3）。CI 仍 BLOCKED，唯一卡点 token workflow scope，用户二选一解锁。
