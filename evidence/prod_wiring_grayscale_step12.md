# AMOS 生产接线灰度 Step1+2 证据（冻结备份 + 影子核验）

- 授权口径：用户 2026-12-11 23:16 授权生产接线灰度，仅 Cue 单账号；其他 agent / 重复注入不在授权内。
- 执行时间：2026-12-11 23:17 CST（15:17 UTC）快照，23:17:49 CST 备份。
- 目标：DediRock VPS 96.44.177.20，生产 `/opt/amos` 六容器。
- 边界遵守：只读快照 + DB 备份文件写入 `/root/amos-backups/`；未做任何生产 DB 写入、未重启容器、未派发任务、未改 registry、未读/未打印任何密钥值（`.env` 仅指纹）。

## Step1 只读快照

### 容器（6/6 Up，重启计数均为 0）
| 容器 | 镜像 | 状态 | 启动 (UTC) |
|---|---|---|---|
| amos-amos-api-1 | amos-amos-api | Up 3h (healthy) | 2026-12-11T12:38:03Z |
| amos-worker-1 | amos-worker | Up 3h (healthy) | 2026-12-11T12:38:02Z |
| amos-postgres-1 | postgres:16.16 | Up 26h (healthy) | 2026-12-10T13:12:28Z |
| amos-redis-1 | redis:7.4.12-alpine | Up 26h (healthy) | 2026-12-10T13:12:27Z |
| amos-minio-1 | pgsty/silo:RELEASE.2026-12-07T07-00-00Z | Up 26h (healthy) | 2026-12-10T13:31:31Z |
| amos-caddy-1 | caddy:2.11.9 | Up 26h（无 healthcheck） | 2026-12-10T13:17:14Z |

- 仅 caddy 绑 `127.0.0.1:8080->80`；其余容器端口未对外发布（docker ps Ports 口径）。
- 主机：up 2d11h，load 0.64/0.45/0.63；内存 used 1349/1967 MB，Swap 706/2047 MB；磁盘 30G 已用 31%，可用 20G。

### 健康端点
- `GET http://127.0.0.1:8080/health` → HTTP 200，`{"status":"ok"}`
- `GET http://127.0.0.1:8080/ready` → HTTP 200，`{"status":"ready"}`
- 备份后复查 `/health` 仍 200 ok，六容器状态不变。

### Registry Cue 读回（API + DB 双路一致）
- `GET /agents/cue` → HTTP 200
- `agent_id=cue`，`adapter_type=rest`，`status=healthy`，`revision=6`
- `verified_at=2026-12-11T12:39:39.822323+00:00`（20:39 CST）
- capabilities：`manual_handoff verified=true`，`submit verified=true`（即 submit_verified=true）
- DB 直读复核：`agents` 中 cue 行 `status=healthy`，`revision=6`；`agent_capabilities` 中 cue/submit `verified=t`，与 API 一致。
- 注册表全量：15 条 = healthy 1（cue）/ unverified 9 / revoked 5（fake-* 测试条目，已 revoked）。
- 凭据存在性（布尔，未读值）：管理员令牌存在、Manus 钥匙存在且非占位符。

### .env / compose 指纹（未读值）
- `/opt/amos/.env`：size=525，mode=600，8 行，mtime 2026-12-11 07:26:59 -0500，sha256=`371a3bd5b343d778c64fe3536aa8e609facea614be8ab8883f8a9f92ec0ef323`
- `/opt/amos/docker-compose.yml`：size=5749，mode=644，mtime 2026-12-10 08:28:14 -0500，sha256=`1f7c70311de4156e7954185872ab7655a5c694f0dbef82ac369ef0fa76849608`
- `/opt/amos` 无 `.git` 目录。

### 补丁清单（生产现行文件 vs 备份件）
现行已打补丁文件（mtime -0500，2026-12-11）：
- `app/api.py` 15815B 07:14 sha256=`065469c8c0f99baa0a6b261f518f3904cc94ff8f394be9cbcc324bf27374cfc5`
- `app/registry.py` 9358B 07:14 sha256=`9ccd4b22abc4dfaa63e2037aa0fa7196224f93267ddee8b54a3994ab4c101b0c`
- `app/schemas.py` 3260B 07:14 sha256=`10eee04b50cf1be72ef05605dbd2362bef5483a221091753a7e63b34b78a0df9`
- `app/coordinator.py` 17257B 07:18 sha256=`6b47b3e57f3a072905b0b971850c9345b7c0bcc6b9f0ebb8f2eebc73b7daa3a1`
- `app/worker.py` 9187B 07:37 sha256=`57429abf2ac8b8d934f376c34c7052057b302ed8f49a66e2b686afa5936d5ab1`
- `app/task_state.py` 2162B 07:37 sha256=`330c989ffa0a7688ce3714b427afb2609f0cd69b88fee90a19f3ffe08379b052`

对应回滚备份件在位：`app/api.py.bak-transition-20261211-071403`、`app/registry.py.bak-transition-20261211-071403`、`app/schemas.py.bak-transition-20261211-071403`、`app/coordinator.py.bak-provisional-20261211`、`app/worker.py.bak-provisional-20261211-123741`、`app/task_state.py.bak-provisional-20261211-123741`；另 `review/git-diff.patch`（4404B）在位。`/root/amos-backups/` 内有注入期 env/compose 历史备份各 13 份（未读内容）。

## Step2 DB 冻结备份

- 路径：`/root/amos-backups/amos-db-prod-wiring-step12-20261211T151749Z.dump`
- 方式：postgres 容器内 `pg_dump -Fc --no-owner --no-privileges`（只读导出），落盘 mode=600，目录 mode=700。
- 大小：38094 bytes；sha256=`ae74f9c6ef13847d5023d07e4719e278afa471766195b47eec859d3f36b0c266`
- 可读性验证：`pg_restore --list` 成功解析，TOC Entries=45，restore list 56 行，其中 TABLE DATA 条目 11（与 11 张表对应），压缩 gzip，dbname=amos，归档时间 2026-12-11 15:17:49 UTC。
- 未做恢复演练（避免写生产）；备份文件为唯一新增生产侧文件。

## Step2 影子核验（只读，不写生产）

- PostgreSQL 16.16；DB 大小 8608791 bytes。
- Alembic 版本：`alembic_version=005`；磁盘 migrations 001–005 齐全，head=`005_submitted_ms_bigint.py`，与 DB 版本一致，无迁移漂移。
- 表：11 张 — adapter_turns, agent_capabilities, agent_conversation_locks, agents, alembic_version, artifacts, audit_log, dispatches, manual_handoffs, task_events, tasks。
- 关键列兼容性：`agents` 含 status/verified_at/revision/secret_ref；`agent_capabilities` 含 name/direction/verified/supports_*；`tasks` 含 parent_task_id/idempotency_key/lease_owner/lease_expires_at/fencing_token；`dispatches` 含 submit_status；`adapter_turns` 含 delivery_status/submitted_ms。与 registry 读回字段（status/revision/submit verified）对齐。
- 行数快照：agents=15，agent_capabilities=26，tasks=14，dispatches=5，adapter_turns=11，audit_log=42，task_events=317，artifacts=0，manual_handoffs=0。
- 全部 DB 查询均以 `default_transaction_read_only=on` 执行。
- 本地回归：引用 Stage4 隔离验证 305 passed（任务简报口径，本步未重跑）；生产 schema（Alembic 005 / 11 表 / 上述关键列）与该隔离验证所依赖的注册表与任务状态字段兼容，未发现结构性不兼容。

## 异常与结论

- 无触发停步的异常：六容器健康、/health 与 /ready 200、Cue healthy + submit_verified=true + revision=6 双路一致、备份可解析、备份后健康不变。
- 观察项（非异常）：内存/Swap 占用偏高（used 1349/1967MB，Swap 706MB）但 load 正常；注册表含 5 条已 revoked 的 fake-* 测试条目。
- 结论：Step1+2 完成，可进入下一步灰度（本步未做任何生产写入/重启/派发）。
