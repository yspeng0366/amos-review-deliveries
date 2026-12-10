# AMOS ChatGPT ↔ Muse 源码与生产环境证据 V3
证据采集时间：2026-12-11 01:07–01:15 CST（VPS 本地时间 2026-12-10T12:08-05:00）。采集方式：SSH 只读命令 + tar 只读打包；未修改生产、未重启容器、未读任何凭据值。主机名/IP 已脱敏。
## 1. 仓库与版本身份（工作包 A1）
| 对象 | 结论 | 状态 |
|---|---|---|
| AMOS 主仓库 | 无公开主仓库；生产代码以 VPS `/opt/amos` 为唯一正本，本地工作副本 `amos-relay-hub` 无任何 git commit（未初始化提交） | PARTIAL |
| 交付仓 | https://github.com/yspeng0366/amos-review-deliveries ，默认分支 master，前置审查提交 `8af3caad077731900e879d634f0bd7d0d903a504` | PASS |
| 生产部署版本 | I-FIX1（`review/M2_1D_I_FIX1_REPORT.md` 随快照），Alembic `005`（只读查询 alembic_version=005） | PASS |
| 生产 HEAD SHA | `/opt/amos` 不是 git 工作树且主机未安装 git，无法给出生产 git SHA；以本证据的逐文件 SHA256 清单作为生产版本指纹 | BLOCKED（无 git，见 §7） |
| 部署分支/Tag | 无（同上） | BLOCKED |
| 最近部署时间 | 容器 Up 约 4 小时（采集时），即约 2026-12-10 21:xx CST 启动；精确部署记录无独立日志 | PARTIAL |
| 未提交修改/分支漂移 | 生产目录无 git，无法判定；`docker-compose.yml.candidate` 与现行 compose 同大小并存（未纳入快照，内容未读） | BLOCKED |
| 容器内代码 | api 容器 `/srv/amos` 下 app/migrations/schemas 共 48 文件与宿主机 `/opt/amos` 逐文件 SHA256 一致 | PASS |
## 2. VPS 只读原始输出（A2）

命令组：`date; os-release; docker --version; docker compose version; docker ps; docker inspect（image/restart/health/mounts/networks）; curl /health /ready; pg_isready; psql alembic_version 与 tasks 计数; redis-cli ping; caddy version; find /opt/amos; git rev-parse（失败：无 git）; compose 环境变量名; .env 键名（只取键名）`。
```
== date
2026-12-10T12:08:16-05:00
== os
Debian GNU/Linux 12 (bookworm)
6.1.0-57-amd64
== docker
Docker version 29.10.1, build c48360f
Docker Compose version v5.8.1
== ps
amos-worker-1|amos-worker|Up 4 hours (healthy)|8000/tcp
amos-amos-api-1|amos-amos-api|Up 4 hours (healthy)|8000/tcp
amos-caddy-1|caddy:2.11.9|Up 4 hours|443/tcp, 2019/tcp, 443/udp, 127.0.0.1:8080->80/tcp
amos-postgres-1|postgres:16.16|Up 4 hours (healthy)|5432/tcp
amos-redis-1|redis:7.4.12-alpine|Up 4 hours (healthy)|6379/tcp
amos-minio-1|pgsty/silo:RELEASE.2026-12-07T07-00-00Z|Up 4 hours (healthy)|9000/tcp
== inspect
/amos-worker-1 image=sha256:9b37ba12376ba4f7a33df56b6afd089002cb63db8dc656d441cd501159842585 restart=unless-stopped health=healthy mounts= networks=amos_amos_internal 
/amos-amos-api-1 image=sha256:bd6aa9d3ef788cd5b52e86b29263bd9c7377e0a4b5ed98bbd2a8cc050c85115c restart=unless-stopped health=healthy mounts= networks=amos_amos_internal 
/amos-caddy-1 image=sha256:05d7be1eb161002c57802c6e55758fb833decec4de0ad085a91306d42c7dba41 restart=unless-stopped health=none mounts=volume:/config;volume:/data;bind:/etc/caddy/Caddyfile; networks=amos_amos_internal 
/amos-postgres-1 image=sha256:ce81150802644ddfac1db4da9e63be6f2a3818aa6ee98a7a28838aeea65dc37a restart=unless-stopped health=healthy mounts=volume:/var/lib/postgresql/data; networks=amos_amos_internal 
/amos-redis-1 image=sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe restart=unless-stopped health=healthy mounts=volume:/data; networks=amos_amos_internal 
/amos-minio-1 image=sha256:03a0c8c46c8d171499b7a7765aaea4e868b1efa6c2706b792f863ceffcf3a293 restart=unless-stopped health=healthy mounts=volume:/data; networks=amos_amos_internal 
== health
{"status":"ok","trace_id":"06e9b7bb3ec04ec6ad36561d16eac693"}
HTTP 200
{"status":"ready","trace_id":"281522295c734921bf31875b3184c741"}
HTTP 200
== pg
/var/run/postgresql:5432 - accepting connections
005
0
== redis
NOAUTH Authentication required.

SCAN error: NOAUTH Authentication required.
== caddy
v2.11.9 h1:bhZtcRKQOq0fuLvEgCdPYvUxXyGn9kzjG4lh2332DTE=
amos-caddy-1 Up 4 hours
== opt-amos tree
.
./alembic.ini
./app
./app/adapters
./app/adapters/base.py
./app/adapters/__init__.py
./app/adapters/manual_handoff.py
./app/adapters/manus_cue.py
./app/adapters/mock_api.py
./app/api.py
./app/artifacts.py
./app/auth.py
./app/cards
./app/cards/chatgpt.json
./app/cards/claude.json
./app/cards/cue.json
./app/cards/doubao.json
./app/cards/gemini.json
./app/cards/hark.json
./app/cards/manus.json
./app/cards/muse.json
./app/cards/today.json
./app/cards/xiaodou.json
./app/config.py
./app/coordinator.py
./app/db.py
./app/handoff_store.py
./app/__init__.py
./app/models.py
./app/queue.py
./app/registry.py
./app/schemas.py
./app/secret_ref.py
./app/seed_data.py
./app/seed.py
./app/static
./app/static/admin.html
./app/storage.py
./app/tasks.py
./app/task_state.py
./app/turn_store.py
./app/validation.py
./app/worker.py
./docker-compose.app.yml
./docker-compose.yml
./docker-compose.yml.candidate
./Dockerfile
./.dockerignore
./docs
./docs/agent-capability-matrix.md
./docs/api.md
./docs/coordinator-guide.md
./docs/DEPLOYMENT_GUIDE.md
./docs/deployment.md
./docs/FINAL_ARCHITECTURE.md
./docs/m2-1d-c-integration.md
./docs/m2-1d-d-real-verification.md
./docs/m2-1d-g-vps-deployment.md
./docs/m2-1d-i-object-storage.md
./docs/manus-cue-status-mapping.md
./docs/security.md
./.gitignore
./infra
./infra/Caddyfile
./infra/docker-compose.yml
./migrations
./migrations/001_initial.sql
./migrations/env.py
./migrations/script.py.mako
./migrations/versions
./migrations/versions/001_initial.py
./migrations/versions/002_tasks.py
./migrations/versions/003_turns_dispatches.py
./migrations/versions/004_conversation_locks.py
./migrations/versions/005_submitted_ms_bigint.py
./pyproject.toml
./README.md
./requirements.txt
./review
./review/changed-files.txt
./review/git-diff.patch
./review/M2_1D_I_FIX1_REPORT.md
./review/pytest-summary.txt
./review/SHA256SUMS.txt
./schemas
./schemas/agent-manifest.schema.json
./schemas/result-envelope.schema.json
./schemas/task-envelope.schema.json
./tests
./tests/conftest.py
./tests/test_adapters.py
./tests/test_alembic_url.py
./tests/test_api.py
./tests/test_api_tasks.py
./tests/test_artifacts.py
./tests/test_coordinator.py
./tests/test_m1_fixes.py
./tests/test_m1_round3.py
./tests/test_m21dc_e2e.py
./tests/test_m21dd_real_api.py
./tests/test_m21de_credential_security.py
./tests/test_manus_adapter.py
./tests/test_postgres_integration.py
./tests/test_queue_worker.py
./tests/test_r11_faults.py
./tests/test_r1_regressions.py
./tests/test_r2_lock_lifecycle.py
./tests/test_r2_turn_isolation.py
./tests/test_r2_worker_queue.py
./tests/test_registry.py
./tests/test_sdk_contract.py
./tests/test_secret_ref.py
./tests/test_storage_delete.py
./tests/test_tasks.py
== git
bash: line 10: git: command not found
bash: line 10: git: command not found
== env names in compose
ADMIN_BOOTSTRAP_TOKEN
DATABASE_URL
LOG_LEVEL
MANUS_API_KEY
MINIO_ACCESS_KEY
MINIO_BUCKET
MINIO_ENDPOINT
MINIO_ROOT_PASSWORD
MINIO_ROOT_USER
MINIO_SECRET_KEY
POSTGRES_DB
POSTGRES_PASSWORD
POSTGRES_USER
REDIS_URL
WORKER_ID
== env file names only
-rw------- 1 root root  921 Dec  9 19:00 docker-compose.app.yml
-rw-r--r-- 1 root root 5749 Dec 10 08:28 docker-compose.yml
-rw------- 1 root root 5749 Dec 10 08:27 docker-compose.yml.candidate
-rw------- 1 root root  543 Dec  9 19:00 Dockerfile
-rw------- 1 root root  428 Dec 10 08:10 .env
-rw------- 1 root root 1037 Dec  9 19:00 .env.example
/opt/amos/.env keys:
POSTGRES_PASSWORD
REDIS_PASSWORD
MINIO_ROOT_USER
MINIO_ROOT_PASSWORD
ADMIN_BOOTSTRAP_TOKEN
MANUS_API_KEY
LOG_LEVEL
WORKER_ID
/opt/amos/.env.example keys:
DATABASE_URL
APP_ORIGIN
ADMIN_BOOTSTRAP_TOKEN
LOG_LEVEL
POSTGRES_PASSWORD
REDIS_PASSWORD
MINIO_ROOT_USER
MINIO_ROOT_PASSWORD
MINIO_ENDPOINT
MINIO_BUCKET
MINIO_ACCESS_KEY
MINIO_SECRET_KEY
REDIS_URL
MANUS_API_KEY
```
注：Redis `NOAUTH Authentication required` 证明 Redis 启用了密码认证（未使用凭据尝试登录）；worker 容器 healthy 且 /ready 200 为 Redis 可用性的间接证据，Redis 直连健康检查为 PARTIAL。tasks 表计数 0。
## 3. 生产源码校验（A3）
快照自 `/opt/amos` 以 tar 只读打包，排除 `.env`、`docker-compose.yml.candidate`、`__pycache__`。比对结果：

- 宿主机 `app/ migrations/ schemas/ tests/ docs/ infra/` 共 **87 文件**，与快照同路径文件 SHA256 **87/87 一致**（PASS）。
- api 容器内 `app/ migrations/ schemas/` 共 **48 文件**，与快照 **48/48 一致**（PASS），证明运行中代码即快照代码。
- 前置交付 `src/` 18 个 .py 与快照对应文件逐一一致（PASS），但不完整：缺 `app/config.py`、`app/secret_ref.py`、`app/validation.py`、`app/handoff_store.py`、`app/turn_store.py`、`app/seed.py`、`app/seed_data.py`、`app/adapters/*`（5 文件）、`app/static/admin.html`、`app/cards/*.json`（10 文件）及全部 tests/docs/infra——V3 `source_snapshot/` 已补齐完整目录结构。
| 相对路径 | 字节 | SHA256 | 生产运行 | 敏感配置 | 在快照中 |
|---|---:|---|---|---|---|
| `.dockerignore` | 150 | `540d0a303d86d696807ddc718513e27646b22f1fd319c75625d50d84089c8b44` | 否（宿主机文件） | 否 | 是 |
| `.env.example` | 1037 | `721b9916ba6720e0bfe3ea13f9c1882ccd65deda9be5214730361d802592eaaf` | 否（宿主机文件） | 否 | 是 |
| `.gitignore` | 72 | `0d7b729f6ce8b7b1b55106f710af076d3eb7ba6345c6b1b1e16fbbe002a80a80` | 否（宿主机文件） | 否 | 是 |
| `Dockerfile` | 543 | `6c5d49f54351fc123160ff177adb35f31e0e06ebda0830ddab9e6f9633cb8ed3` | 否（宿主机文件） | 否 | 是 |
| `README.md` | 5776 | `92cfc1e07e0654cca42ea28afb7dfc585d70527e4ea0845db80658a20f5801bc` | 否（宿主机文件） | 否 | 是 |
| `alembic.ini` | 785 | `ebccc02b503c4bf5461ce00c76d42e8db2d765b53fb945c6fb0cb8be10437bc1` | 否（宿主机文件） | 否 | 是 |
| `app/__init__.py` | 62 | `c9325b8d14d1e7ae1832fc61048e07cbf4e83b26f1563c9676afb8441c169433` | 是 | 否 | 是 |
| `app/adapters/__init__.py` | 503 | `7e0a0c4015f30a58288e75dc1833118bb188b16bc28cf550b4350986c7f049ef` | 是 | 否 | 是 |
| `app/adapters/base.py` | 3964 | `3ceb770c9e6756815b0357131c0d29b97083f8ed51267363360dc82c529d9ad0` | 是 | 否 | 是 |
| `app/adapters/manual_handoff.py` | 7927 | `fb861013961865187fb965a6b231e24bc4e5be96b28eeea6b4fde77a7e2f7999` | 是 | 否 | 是 |
| `app/adapters/manus_cue.py` | 44343 | `f28a2366a69a53f9e6eaaa89bf1d6616a74b903a5acb2bf18d7e70065544e974` | 是 | 否 | 是 |
| `app/adapters/mock_api.py` | 5663 | `d83dbeea5881ee5aab3dfc94ac0b23a73b655078f53ebeb0911ed206234b8324` | 是 | 否 | 是 |
| `app/api.py` | 14911 | `3c2e82a256f4764f6fb4f88ce4ee923db809593fb00d9ca4b6d3b038b1fbec1f` | 是 | 否 | 是 |
| `app/artifacts.py` | 4697 | `9cf47d8a317a4f2f19f2304765f9ce9dc00f9096975d539105514356aa8ee511` | 是 | 否 | 是 |
| `app/auth.py` | 1565 | `68e8c644b51db14ea655781562c19bf47b0fe94de4988f086ecdd7d7f6581e01` | 是 | 否 | 是 |
| `app/cards/chatgpt.json` | 668 | `d34f46684c18155d54d030fec5f3f5c7d941994738106934d2ce565863f6e5f2` | 是 | 否 | 是 |
| `app/cards/claude.json` | 670 | `f7c41aba3d4a6d09eedc92377b9439286e9b398777d2651fe9066f99aaabab3e` | 是 | 否 | 是 |
| `app/cards/cue.json` | 948 | `5ce868bef30b4d7241928800ef3688577a13783bf4be4831d0b935d518aab2e4` | 是 | 否 | 是 |
| `app/cards/doubao.json` | 710 | `9a79613a57a232141ccabbc0381e81e99fb877e342b7b93e699407c444fd9bec` | 是 | 否 | 是 |
| `app/cards/gemini.json` | 667 | `3246810185dc480e651f01735b843b6e40dbffd5e44a3194c7dc78153eb2d69a` | 是 | 否 | 是 |
| `app/cards/hark.json` | 708 | `29780cac58e40579ee2861486418ecf8bbb955904e27a47ef61a9997d7a6d2c5` | 是 | 否 | 是 |
| `app/cards/manus.json` | 711 | `668fed424cbe1d7df046aca5a12288309bfd94abda9fd6621aa084a7d775964e` | 是 | 否 | 是 |
| `app/cards/muse.json` | 692 | `7437aa3c043619e15c7aed41147f9bbb32d2f18712d28c17f34f135fa9c2756a` | 是 | 否 | 是 |
| `app/cards/today.json` | 752 | `9ffde35f1db6a85f9c866ef762c4e3a35b736c884d3d69706a3d96ae7c324b27` | 是 | 否 | 是 |
| `app/cards/xiaodou.json` | 736 | `858ee8dae020e6a736fa065d9555d3b0eb187df03075ed8ae96bdfcf82805fc9` | 是 | 否 | 是 |
| `app/config.py` | 195 | `486c3d86979ebadc76b3d49c11deba0d2e2fc32b2e0133793074e65e9a583027` | 是 | 否 | 是 |
| `app/coordinator.py` | 15901 | `3c7318b380fc57b922a51392225d190fa83a181f52a29352ebf651d8facf9a01` | 是 | 否 | 是 |
| `app/db.py` | 753 | `96f9c5950fa5fb1b6bf09c4c6300f02d226a29f223fcf7c4605b6f3be8164322` | 是 | 否 | 是 |
| `app/handoff_store.py` | 2510 | `ba744e82c7a0340f88db9a94a4191196b51c2443117b6abe8d52779880eeedf9` | 是 | 否 | 是 |
| `app/models.py` | 13127 | `df8fcb0bec758572c3aec33fd922a050f1c9c41505cc5fc251c56dd06ddc993a` | 是 | 否 | 是 |
| `app/queue.py` | 5586 | `ea19edb9abe0b9ed818cfd526d82405c02955e04a28c0bc89045f84630720332` | 是 | 否 | 是 |
| `app/registry.py` | 7109 | `8705ebc95c8a8a5a14b2ba1eacbbc05a170c539b40982417b1cbb7c08882c9c2` | 是 | 否 | 是 |
| `app/schemas.py` | 3119 | `ffe4a1fdea9669cd9c7d3918a8db0953ebbfd398e2d00552b4548b98e1d9620c` | 是 | 否 | 是 |
| `app/secret_ref.py` | 1453 | `915a8629d34c405dfa276266991197c7195534658705aec009b68ce53eacbd5b` | 是 | 否 | 是 |
| `app/seed.py` | 1033 | `cb454ba9f7262fa5b97157b7aea37bed09c7c22350f56ca8c7154cc3d156815e` | 是 | 否 | 是 |
| `app/seed_data.py` | 5439 | `1c51a50fa1e9c3e7a9bbae8dc1cb8d8539d2ffc01f833ccd1afc05c9981eafad` | 是 | 否 | 是 |
| `app/static/admin.html` | 4091 | `d46e0eed933cfd94f8b028397e98991fbe20fa7ca02c23fa0e24fdfa39dcccad` | 是 | 否 | 是 |
| `app/storage.py` | 4869 | `39413abbb76163d06f07a63eb7ccb27dc5293cc93726cbbc8d75cc6f0d6a234c` | 是 | 否 | 是 |
| `app/task_state.py` | 2149 | `432a057e2662f585d90d27f153370763089f9ee9434deeededd659ea1c06b9d6` | 是 | 否 | 是 |
| `app/tasks.py` | 26080 | `a79fdab3164b73be8365ce62a5d09ba792c0b3db21b40b1e51777047b7782281` | 是 | 否 | 是 |
| `app/turn_store.py` | 14920 | `8d8a09c7349bf86819f7ddd26793f1f14ee9808eabf9422c29cad5674f09ca00` | 是 | 否 | 是 |
| `app/validation.py` | 1319 | `a57b94bed63421ac932ab17b571d955026acd1cb337c49c0f7aee2cea6a25516` | 是 | 否 | 是 |
| `app/worker.py` | 7133 | `87eded5902b12747619ab722a54d258deaa178b6abd24e96d52434cdf05f32cf` | 是 | 否 | 是 |
| `docker-compose.app.yml` | 921 | `2add88c051867258fb723c467c407ee05c1f7515debaa202b7779fc5d1c1152c` | 否（宿主机文件） | 否 | 是 |
| `docker-compose.yml` | 5749 | `1f7c70311de4156e7954185872ab7655a5c694f0dbef82ac369ef0fa76849608` | 否（宿主机文件） | 否 | 是 |
| `docs/DEPLOYMENT_GUIDE.md` | 8819 | `06b9aa920a806906792c91cd9b41218dd4736b45c8b81af90e24f1160ec6939b` | 否（宿主机文件） | 否 | 是 |
| `docs/FINAL_ARCHITECTURE.md` | 10222 | `b6cfee7599a3d91c46526f3a87b5799d5fb05a202d9c90ad4359306c0f45757f` | 否（宿主机文件） | 否 | 是 |
| `docs/agent-capability-matrix.md` | 3341 | `34e567ed2b170136912a97b46a941284ac70b9481a44bb87b26f39a9afba178f` | 否（宿主机文件） | 否 | 是 |
| `docs/api.md` | 3331 | `91bb8615cdeb4d5a7b9b92a1498c7bab21662ac1b01c11c90936bbd0869badf9` | 否（宿主机文件） | 否 | 是 |
| `docs/coordinator-guide.md` | 4601 | `50c4d039ebff3b3b721742936abd4ac147e9bca1442cc529839bf6419af211dd` | 否（宿主机文件） | 否 | 是 |
| `docs/deployment.md` | 6226 | `4b382dd105f1869d36a198ad9bb9438e2df7450a3fd737dac140493edc8cff19` | 否（宿主机文件） | 否 | 是 |
| `docs/m2-1d-c-integration.md` | 7558 | `94c3bc61775d9afa8e77a7ee4fc8a261d9a2bcfe11a1e3a14e62a0aaaa46fe51` | 否（宿主机文件） | 否 | 是 |
| `docs/m2-1d-d-real-verification.md` | 5374 | `fba05702e6862833c332fa95e6a267ed1910c1116e7d3fddb59077074d58f375` | 否（宿主机文件） | 否 | 是 |
| `docs/m2-1d-g-vps-deployment.md` | 11164 | `cffdd90f6421642aa7906ffdb065e36e249f31e2f5a7628d66b75d83b035ef54` | 否（宿主机文件） | 否 | 是 |
| `docs/m2-1d-i-object-storage.md` | 5439 | `12dee90f82d08707ec09cd0a9532beb89a6c0dc6c22db8cf6219dab01f8cd567` | 否（宿主机文件） | 否 | 是 |
| `docs/manus-cue-status-mapping.md` | 10308 | `448e6140e995695d4e2839ca52832dddc018dfb87bcc2daab00694aa0859b71b` | 否（宿主机文件） | 否 | 是 |
| `docs/security.md` | 5010 | `39bc471e1c4ecfb25b6bea12bc860c9d72e0bac662a99c433451019ce73d4627` | 否（宿主机文件） | 否 | 是 |
| `infra/Caddyfile` | 318 | `0898cfd2e6e7860a6e59dfafcd361cfe06f9a589d5d05e9802016ac0af34ec06` | 否（宿主机文件） | 否 | 是 |
| `infra/docker-compose.yml` | 2396 | `ab86944b777b4678551de65fdfeae8d53612c8fe2bef602da9661a0b7614a427` | 否（宿主机文件） | 否 | 是 |
| `migrations/001_initial.sql` | 1654 | `2985100581af317016f215fb729edc26b4a57c05c871235623fc4eb5c08a5081` | 是 | 否 | 是 |
| `migrations/env.py` | 2386 | `8edac298ca6f92da7763e1b0414399acfddf6882c1af0861f1c0f2c282d44847` | 是 | 否 | 是 |
| `migrations/script.py.mako` | 590 | `2f260b482ec7cc1046c0767cb364a0b813cc5ec582a61d05269e3d90fb06854f` | 是 | 否 | 是 |
| `migrations/versions/001_initial.py` | 3682 | `a7ade984bdbdda11329768cb4b4b4368cb7c3a9ca3a0d7828a84a3994ac8eecd` | 是 | 否 | 是 |
| `migrations/versions/002_tasks.py` | 3339 | `e77c2b35278fdaf0cf8c249210d20e00181eee370ce6ae4ab09f36408d247bb6` | 是 | 否 | 是 |
| `migrations/versions/003_turns_dispatches.py` | 1677 | `fa1859c66291553151b186aaab3b1cc7fb6c0112321a4e55e65681c46dad1f3d` | 是 | 否 | 是 |
| `migrations/versions/004_conversation_locks.py` | 689 | `1dae64eda4d94a0436343144dbf75b1c4bd316c27d3f5dbe41f9110fc08e85ad` | 是 | 否 | 是 |
| `migrations/versions/005_submitted_ms_bigint.py` | 642 | `d6183c44657c15dea000dc99df3f08aa7e9f7be8efffff44240feb3398f5a39b` | 是 | 否 | 是 |
| `pyproject.toml` | 575 | `b5152cfc1a13114a5bec979a6ce215814320b618d25ac48a80d174798d06c0bf` | 否（宿主机文件） | 否 | 是 |
| `requirements.txt` | 190 | `da38d65023d370edfa91d7358a7b4b5a24bd121884548837e9b9b4d6270788b7` | 否（宿主机文件） | 否 | 是 |
| `review/M2_1D_I_FIX1_REPORT.md` | 2466 | `c25ac80408508e18acf51ad359a7eca90bf28521dae565d005ca7c8de8b32100` | 否（宿主机文件） | 否 | 是 |
| `review/SHA256SUMS.txt` | 9288 | `0e9eae19f9c0ada570b1517af6211f202070ab61b0788e8c6a666ed3e5c4003a` | 否（宿主机文件） | 否 | 是 |
| `review/changed-files.txt` | 114 | `db7fcf3c70f74867afb19ac79e2f2a7382a419ffa2403d1f99abdfcc9871b70b` | 否（宿主机文件） | 否 | 是 |
| `review/git-diff.patch` | 4404 | `c95aeb91c4ccc64582a3120ec65cd8a2887aed21d79935b17cf2bcfbdc684e74` | 否（宿主机文件） | 否 | 是 |
| `review/pytest-summary.txt` | 315 | `cd9611cbc7f62a48c15fc65afe1c24542a9dfc7f7a305049bea9de9dae02d013` | 否（宿主机文件） | 否 | 是 |
| `schemas/agent-manifest.schema.json` | 3364 | `1848d8126181714a1d5e63a33b2f63bcef9dd2affda4a5812a09bc6c9eb9ea55` | 是 | 否 | 是 |
| `schemas/result-envelope.schema.json` | 1902 | `fffe2924d851700c4d1ee9ef525aae04b2cea239a082c8b31fb26c8cee65a597` | 是 | 否 | 是 |
| `schemas/task-envelope.schema.json` | 2384 | `c4eec78e343f736a6b7317e2fa56d184355bbc1226552c1c8a38fc0d090f8a13` | 是 | 否 | 是 |
| `tests/conftest.py` | 464 | `ecdd4facd8e9f68b2cc32299691c9b3852c103245dd186c66b2adfc9d51c5c29` | 否（宿主机文件） | 否 | 是 |
| `tests/test_adapters.py` | 3701 | `37504a6696c385435d250a8514afead531d5a4c6a127d4d6f26597b5d9445944` | 否（宿主机文件） | 否 | 是 |
| `tests/test_alembic_url.py` | 1849 | `69998b64e7d87b4111cb2d3927a1a64f861bb54aecfaad1a0fb003d2a3ffc329` | 否（宿主机文件） | 否 | 是 |
| `tests/test_api.py` | 2166 | `3b17c8e4a6fb58de65eb11ffb64a15c333a444a58e9f6657fa2484c3ce716933` | 否（宿主机文件） | 否 | 是 |
| `tests/test_api_tasks.py` | 3331 | `ed4164e4d81c48562f8f6b1539617462a0326abdfa2b21639419c92cb3dca2bb` | 否（宿主机文件） | 否 | 是 |
| `tests/test_artifacts.py` | 2891 | `da129fc33fee4d1da6aefa7158649b35742e101a130f00fe5bbcc07cf857d02b` | 否（宿主机文件） | 否 | 是 |
| `tests/test_coordinator.py` | 4859 | `641809253a956afad393d274e037a785d2d54284455ddd3d353141b086f7a93f` | 否（宿主机文件） | 否 | 是 |
| `tests/test_m1_fixes.py` | 9804 | `17bce821309c5f373fdcded42a280e918a50fe292612125a81562eed6d6dca9c` | 否（宿主机文件） | 否 | 是 |
| `tests/test_m1_round3.py` | 9504 | `f872a9daa59d880ea4ab6381b8f8b896d8f4a8cd576961ad98e6b47aa98393d4` | 否（宿主机文件） | 否 | 是 |
| `tests/test_m21dc_e2e.py` | 13535 | `db4f910a15878c6208eaca6b38a04b709b9e5a45a4c4bcda18e3d16e37660fe0` | 否（宿主机文件） | 否 | 是 |
| `tests/test_m21dd_real_api.py` | 7297 | `75d44aaa92d9fe3dea57e5d47e8045a5b6e378cfc0ca00828075b3ad1cc25795` | 否（宿主机文件） | 否 | 是 |
| `tests/test_m21de_credential_security.py` | 6310 | `b3fbd1c6cb2dee4ee199004a89b9b5ebf67aeb6600e5bc4844af1e9e97376e38` | 否（宿主机文件） | 否 | 是 |
| `tests/test_manus_adapter.py` | 25095 | `6bcc58183db0325bdb0c99ed42263e675933006e9c8f687d5d9c908ab05367fc` | 否（宿主机文件） | 否 | 是 |
| `tests/test_postgres_integration.py` | 30858 | `b3cde83a8190b37ee559d5ce08ba5801df611a53f0b558706e19e7539b61a54b` | 否（宿主机文件） | 否 | 是 |
| `tests/test_queue_worker.py` | 2029 | `ac6a445d241a84405f26f0b5b19f7013e5cef635786c60a42af987da0b6a84de` | 否（宿主机文件） | 否 | 是 |
| `tests/test_r11_faults.py` | 14795 | `94af6f86cae0fa2b19430c9f7b854e674473526adb7b5b607f17c4631d0c5c09` | 否（宿主机文件） | 否 | 是 |
| `tests/test_r1_regressions.py` | 17037 | `8195e2d73af8407cfd7d45cd296981099cf8308e2ea5f66450c9b3e3c89d80da` | 否（宿主机文件） | 否 | 是 |
| `tests/test_r2_lock_lifecycle.py` | 9826 | `3c84d2686d276fa0df39311d5eb6103c2e46b4c6ef02782dffb26016693b8451` | 否（宿主机文件） | 否 | 是 |
| `tests/test_r2_turn_isolation.py` | 7148 | `a8d8db965595990ebee3fc148c87ff2b54e30ed6e0925617eae1de8a794cd3b7` | 否（宿主机文件） | 否 | 是 |
| `tests/test_r2_worker_queue.py` | 4865 | `27bd1d216864d0a595b429e01246d16e65ba061b5b568dde1d6c9c827a5981aa` | 否（宿主机文件） | 否 | 是 |
| `tests/test_registry.py` | 2463 | `95d1b7afa2ecc90181c709ba174a9a56ab7fa4c24dfd690254d7daba364e03c5` | 否（宿主机文件） | 否 | 是 |
| `tests/test_sdk_contract.py` | 1923 | `9fea81da210ce3fb320dbcfd5ecaa69943b05c6a1d648a5edb8a04ef20068356` | 否（宿主机文件） | 否 | 是 |
| `tests/test_secret_ref.py` | 5804 | `2506a428381ed9b19152a4f8826b5297f0595cc3298903e9eae8c17ff0090938` | 否（宿主机文件） | 否 | 是 |
| `tests/test_storage_delete.py` | 4103 | `7d9a62dbb6648398772db4d1f7bded5d47c4e940d4599059c4549213ad8ecb86` | 否（宿主机文件） | 否 | 是 |
| `tests/test_tasks.py` | 3612 | `6baba2c2742f9e7a8ae3dc11e9052d5d9e83026395720fd95cf1130e957dbe91` | 否（宿主机文件） | 否 | 是 |

敏感文件处理：`.env`（键名见 §2，值未读）与 `docker-compose.yml.candidate` 未纳入快照；compose 文件中凭据均为 `${VAR:?}` 引用、无明文值（已 grep 核查）；快照全文密钥模式扫描无命中（仅代码变量名误报）。
## 4. 部署配置（A4，脱敏）
### 4.1 Docker Compose（生产 `docker-compose.yml`，凭据为环境引用）

```yaml
# AMOS / Relay Hub — full stack.
# postgres = source of truth; redis = wake/delivery only; minio = artifact
# blobs; amos-api = FastAPI; worker = queue consumer; caddy = SSH-tunnel edge.
# All secrets come from .env (never commit it). See docs/deployment.md.
name: amos
services:
  postgres:
    image: postgres:16.16@sha256:ce81150802644ddfac1db4da9e63be6f2a3818aa6ee98a7a28838aeea65dc37a
    mem_limit: 384m
    memswap_limit: 768m
    restart: unless-stopped
    # M2-1D-H: 2GB-host tuning - keep buffers well inside the cap.
    command: ["postgres", "-c", "shared_buffers=64MB", "-c", "max_connections=50", "-c", "work_mem=4MB", "-c", "maintenance_work_mem=64MB", "-c", "effective_cache_size=256MB"]
    environment:
      POSTGRES_DB: amos
      POSTGRES_USER: amos
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:?set POSTGRES_PASSWORD}
    volumes:
      - postgres_data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U amos -d amos"]
      interval: 10s
      timeout: 5s
      retries: 5
    networks: [amos_internal]

  redis:
    image: redis:7.4.12-alpine@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe
    mem_limit: 128m
    memswap_limit: 256m
    restart: unless-stopped
    command: ["redis-server", "--appendonly", "yes", "--maxmemory", "80mb", "--maxmemory-policy", "noeviction", "--requirepass", "${REDIS_PASSWORD:?set REDIS_PASSWORD}"]
    volumes:
      - redis_data:/data
    healthcheck:
      test: ["CMD", "redis-cli", "-a", "${REDIS_PASSWORD}", "ping"]
      interval: 10s
      timeout: 5s
      retries: 5
    networks: [amos_internal]

  minio:
    # M2-1D-I: engine is Silo (pgsty/silo), the maintained MinIO fork.
    # Service name, endpoint, MINIO_* env, command, healthcheck and the
    # on-disk format are MinIO-compatible by design; see docs/m2-1d-i-object-storage.md.
    image: pgsty/silo:RELEASE.2026-12-07T07-00-00Z@sha256:03a0c8c46c8d171499b7a7765aaea4e868b1efa6c2706b792f863ceffcf3a293
    mem_limit: 256m
    memswap_limit: 512m
    restart: unless-stopped
    command: server /data --console-address ":9001"
    environment:
      MINIO_ROOT_USER: ${MINIO_ROOT_USER:?set MINIO_ROOT_USER}
      MINIO_ROOT_PASSWORD: ${MINIO_ROOT_PASSWORD:?set MINIO_ROOT_PASSWORD}
    volumes:
      - minio_data:/data
    healthcheck:
      test: ["CMD", "mc", "ready", "local"]
      interval: 10s
      timeout: 5s
      retries: 5
      start_period: 15s
    networks: [amos_internal]

  amos-api:
    build: .
    mem_limit: 256m
    memswap_limit: 512m
    restart: unless-stopped
    environment:
      DATABASE_URL: postgresql+psycopg://amos:${POSTGRES_PASSWORD:?set POSTGRES_PASSWORD}@postgres:5432/amos
      ADMIN_BOOTSTRAP_TOKEN: ${ADMIN_BOOTSTRAP_TOKEN:?set ADMIN_BOOTSTRAP_TOKEN}
      # Keep redis-py reads above the worker's 5s XREADGROUP block interval.
      REDIS_URL: "redis://:${REDIS_PASSWORD:?set REDIS_PASSWORD}@redis:6379/0?socket_timeout=10"
      MINIO_ENDPOINT: http://minio:9000
      MINIO_BUCKET: amos-artifacts
      MINIO_ACCESS_KEY: ${MINIO_ROOT_USER:?set MINIO_ROOT_USER}
      MINIO_SECRET_KEY: ${MINIO_ROOT_PASSWORD:?set MINIO_ROOT_PASSWORD}
      # The Manus key itself is injected here from the host environment /
      # secret manager at deploy time; AMOS stores only the reference
      # env:MANUS_API_KEY (see the cue registry entry).
      MANUS_API_KEY: ${MANUS_API_KEY:-}
      LOG_LEVEL: ${LOG_LEVEL:-INFO}
    depends_on:
      postgres: {condition: service_healthy}
      redis: {condition: service_healthy}
      minio: {condition: service_healthy}
    networks: [amos_internal]

  worker:
    build: .
    mem_limit: 256m
    memswap_limit: 512m
    restart: unless-stopped
    command: ["python", "-m", "app.worker"]
    environment:
      DATABASE_URL: postgresql+psycopg://amos:${POSTGRES_PASSWORD:?set POSTGRES_PASSWORD}@postgres:5432/amos
      # 10s client timeout avoids a false timeout on the 5s blocking XREADGROUP.
      REDIS_URL: "redis://:${REDIS_PASSWORD:?set REDIS_PASSWORD}@redis:6379/0?socket_timeout=10"
      # M2-1D-G fix: the worker collects results/artifacts, so it must select
      # the same artifact storage as the API. Without MINIO_ENDPOINT the
      # worker silently fell back to container-local disk while the API
      # read from MinIO, splitting artifact storage across the two.
      MINIO_ENDPOINT: http://minio:9000
      MINIO_BUCKET: amos-artifacts
      MINIO_ACCESS_KEY: ${MINIO_ROOT_USER:?set MINIO_ROOT_USER}
      MINIO_SECRET_KEY: ${MINIO_ROOT_PASSWORD:?set MINIO_ROOT_PASSWORD}
      MANUS_API_KEY: ${MANUS_API_KEY:-}
      WORKER_ID: ${WORKER_ID:-worker-1}
      LOG_LEVEL: ${LOG_LEVEL:-INFO}
    healthcheck:
      test: ["CMD", "python", "-c", "import os, redis; assert b'app.worker' in open('/proc/1/cmdline','rb').read(); assert redis.Redis.from_url(os.environ['REDIS_URL']).ping()"]
      interval: 15s
      timeout: 3s
      retries: 3
    depends_on:
      postgres: {condition: service_healthy}
      redis: {condition: service_healthy}
      minio: {condition: service_healthy}
    networks: [amos_internal]

  caddy:
    image: caddy:2.11.9@sha256:05d7be1eb161002c57802c6e55758fb833decec4de0ad085a91306d42c7dba41
    mem_limit: 64m
    memswap_limit: 128m
    restart: unless-stopped
    ports:
      # Loopback-only host binding; clients must enter through SSH forwarding.
      - "127.0.0.1:8080:80/tcp"
    volumes:
      - ./infra/Caddyfile:/etc/caddy/Caddyfile:ro
      - caddy_data:/data
      - caddy_config:/config
    depends_on:
      amos-api:
        condition: service_healthy
    networks: [amos_internal]

networks:
  amos_internal:
    driver: bridge

volumes:
  postgres_data:
  redis_data:
  minio_data:
  caddy_data:
  caddy_config:
```
### 4.2 Caddyfile（`infra/Caddyfile`）

```
{
    auto_https off
    admin off
}

:80 {
    encode zstd gzip

    # Host publishing is restricted to 127.0.0.1:8080; access via SSH tunnel.
    reverse_proxy amos-api:8000

    header {
        X-Content-Type-Options nosniff
        Referrer-Policy no-referrer
        X-Frame-Options DENY
        -Server
    }
}
```
### 4.3 网络与端口

- 全部 6 容器同处内部网络 `amos_amos_internal`；api/worker/postgres/redis/minio 仅容器内端口（8000/5432/6379/9000），未发布到宿主机。
- 唯一发布端口：caddy `127.0.0.1:8080->80`，仅回环；443/2019 仅容器内声明未发布。Hub 内部端口未暴露公网（PASS）。
- volume：postgres `/var/lib/postgresql/data`、redis `/data`、minio `/data`、caddy `/config`+`/data`+Caddyfile bind。
- restart policy：全部 `unless-stopped`；healthcheck：api/worker/postgres/redis/minio healthy，caddy 无 healthcheck。
- 环境变量名（值不展示）：POSTGRES_DB/USER/PASSWORD、REDIS_PASSWORD、REDIS_URL、DATABASE_URL、MINIO_ROOT_USER/PASSWORD、MINIO_ENDPOINT/BUCKET/ACCESS_KEY/SECRET_KEY、ADMIN_BOOTSTRAP_TOKEN、MANUS_API_KEY（compose 中为 `${MANUS_API_KEY:-}` 可空引用；是否注入真实值未核查，按既有记录 Cue Key 未注入，标 PARTIAL）、LOG_LEVEL、WORKER_ID。
## 5. 源码依赖闭包（工作包 B）
### 5.1 目录树

```
.dockerignore
.env.example
.gitignore
Dockerfile
README.md
alembic.ini
app/__init__.py
app/adapters/__init__.py
app/adapters/base.py
app/adapters/manual_handoff.py
app/adapters/manus_cue.py
app/adapters/mock_api.py
app/api.py
app/artifacts.py
app/auth.py
app/cards/chatgpt.json
app/cards/claude.json
app/cards/cue.json
app/cards/doubao.json
app/cards/gemini.json
app/cards/hark.json
app/cards/manus.json
app/cards/muse.json
app/cards/today.json
app/cards/xiaodou.json
app/config.py
app/coordinator.py
app/db.py
app/handoff_store.py
app/models.py
app/queue.py
app/registry.py
app/schemas.py
app/secret_ref.py
app/seed.py
app/seed_data.py
app/static/admin.html
app/storage.py
app/task_state.py
app/tasks.py
app/turn_store.py
app/validation.py
app/worker.py
docker-compose.app.yml
docker-compose.yml
docs/DEPLOYMENT_GUIDE.md
docs/FINAL_ARCHITECTURE.md
docs/agent-capability-matrix.md
docs/api.md
docs/coordinator-guide.md
docs/deployment.md
docs/m2-1d-c-integration.md
docs/m2-1d-d-real-verification.md
docs/m2-1d-g-vps-deployment.md
docs/m2-1d-i-object-storage.md
docs/manus-cue-status-mapping.md
docs/security.md
infra/Caddyfile
infra/docker-compose.yml
migrations/001_initial.sql
migrations/env.py
migrations/script.py.mako
migrations/versions/001_initial.py
migrations/versions/002_tasks.py
migrations/versions/003_turns_dispatches.py
migrations/versions/004_conversation_locks.py
migrations/versions/005_submitted_ms_bigint.py
pyproject.toml
requirements.txt
review/M2_1D_I_FIX1_REPORT.md
review/SHA256SUMS.txt
review/changed-files.txt
review/git-diff.patch
review/pytest-summary.txt
schemas/agent-manifest.schema.json
schemas/result-envelope.schema.json
schemas/task-envelope.schema.json
tests/conftest.py
tests/test_adapters.py
tests/test_alembic_url.py
tests/test_api.py
tests/test_api_tasks.py
tests/test_artifacts.py
tests/test_coordinator.py
tests/test_m1_fixes.py
tests/test_m1_round3.py
tests/test_m21dc_e2e.py
tests/test_m21dd_real_api.py
tests/test_m21de_credential_security.py
tests/test_manus_adapter.py
tests/test_postgres_integration.py
tests/test_queue_worker.py
tests/test_r11_faults.py
tests/test_r1_regressions.py
tests/test_r2_lock_lifecycle.py
tests/test_r2_turn_isolation.py
tests/test_r2_worker_queue.py
tests/test_registry.py
tests/test_sdk_contract.py
tests/test_secret_ref.py
tests/test_storage_delete.py
tests/test_tasks.py
```
### 5.2 内部导入解析（AST 静态分析，app/ 全部模块）

| 模块 | 内部导入 | 第三方导入 |
|---|---|---|
| `app/__init__.py` | — | — |
| `app/adapters/__init__.py` | `.base`, `.manual_handoff`, `.manus_cue`, `.mock_api` | — |
| `app/adapters/base.py` | — | abc, dataclasses, typing |
| `app/adapters/manual_handoff.py` | `..validation`, `.base` | jsonschema, uuid |
| `app/adapters/manus_cue.py` | `..secret_ref`, `..turn_store`, `..validation`, `.base` | datetime, httpx, os, time, urllib |
| `app/adapters/mock_api.py` | `.base` | datetime, hashlib, uuid |
| `app/api.py` | `.`, `.adapters`, `.artifacts`, `.auth`, `.coordinator`, `.db`, `.handoff_store`, `.models`, `.queue`, `.schemas`, `.task_state`, `.tasks` | fastapi, pathlib, sqlalchemy, uuid |
| `app/artifacts.py` | `.models`, `.storage` | hashlib, os, sqlalchemy |
| `app/auth.py` | — | fastapi, os, secrets |
| `app/config.py` | — | os |
| `app/coordinator.py` | `.models`, `.queue`, `.tasks` | re, sqlalchemy |
| `app/db.py` | `.`, `.config` | sqlalchemy |
| `app/handoff_store.py` | `.models` | — |
| `app/models.py` | `.db` | datetime, sqlalchemy, uuid |
| `app/queue.py` | — | os, redis, time, uuid |
| `app/registry.py` | `.models`, `.schemas`, `.secret_ref` | datetime, json, jsonschema, pathlib, sqlalchemy, urllib |
| `app/schemas.py` | `.secret_ref` | pydantic, typing |
| `app/secret_ref.py` | — | re |
| `app/seed.py` | `.db`, `.registry`, `.seed_data` | json, pathlib |
| `app/seed_data.py` | — | — |
| `app/storage.py` | — | datetime, hashlib, hmac, httpx, os, pathlib, urllib |
| `app/task_state.py` | `.models` | — |
| `app/tasks.py` | `.adapters`, `.adapters.base`, `.db`, `.handoff_store`, `.models`, `.task_state`, `.turn_store`, `.validation` | datetime, sqlalchemy, time |
| `app/turn_store.py` | `.models` | datetime, sqlalchemy, time, uuid |
| `app/validation.py` | — | datetime, json, jsonschema, pathlib |
| `app/worker.py` | `.db`, `.models`, `.queue`, `.task_state`, `.tasks` | os, time |

缺失模块：无。任务书 B1 列举的 config/secret_ref/validation/handoff_store/turn_store/adapters 均存在于生产并已入快照；不存在 `app/review.py`（V2 盘点曾提及，生产无此文件，以本次实查为准）。动态导入：仅 `app/api.py:38` 一处 `__import__("sqlalchemy")`（/ready 探活），无内部模块动态导入。
### 5.3 依赖与入口

- Python `>=3.12`（pyproject.toml），生产镜像入口 `uvicorn app.api:app --host 0.0.0.0 --port 8000`，工作目录 `/srv/amos`（docker inspect 实查）。
- requirements.txt：

```
fastapi>=0.115
uvicorn[standard]>=0.30
sqlalchemy>=2.0
pydantic>=2.7
jsonschema>=4.0
rfc3987>=1.3
httpx>=0.27
pytest>=8
alembic>=1.13
psycopg[binary]>=3.1
redis>=5.0
python-multipart>=0.0.9
```
- 无锁文件（无 poetry.lock/uv.lock/requirements.lock），依赖为下限版本——可复现构建为 PARTIAL。
- Migration：`migrations/versions/001_initial.py` … `005_submitted_ms_bigint.py`，生产 alembic_version=005，与模型一致性未做 autogenerate diff（PARTIAL）。
### 5.4 静态检查实测（隔离副本，本地 venv，SQLite 占位 env）

- `python3 -m compileall app migrations`：PASS。
- `import app.api`：PASS，44 条路由注册。
- `app.openapi()` 导出：PASS，35 个 path。
- 依赖安装检查：使用既有 venv（未新建环境 pip install），PARTIAL。
## 6. 现有 API 路由与源码行号

| 文件:行 | 方法 | 路径 | 现认证 |
|---|---|---|---|
| `app/api.py:33` | GET | `/health` | 公开 |
| `app/api.py:36` | GET | `/ready` | 公开 |
| `app/api.py:47` | POST | `/agents` | ADMIN Bearer |
| `app/api.py:54` | GET | `/agents` | ADMIN Bearer |
| `app/api.py:58` | GET | `/agents/{agent_id}` | ADMIN Bearer |
| `app/api.py:64` | PATCH | `/agents/{agent_id}` | ADMIN Bearer |
| `app/api.py:69` | POST | `/agents/{agent_id}/disable` | ADMIN Bearer |
| `app/api.py:74` | POST | `/agents/{agent_id}/revoke` | ADMIN Bearer |
| `app/api.py:79` | POST | `/agents/{agent_id}/status` | ADMIN Bearer |
| `app/api.py:84` | PUT | `/agents/{agent_id}/capabilities` | ADMIN Bearer |
| `app/api.py:95` | GET | `/adapters/manual/capabilities` | ADMIN Bearer |
| `app/api.py:98` | POST | `/adapters/manual/submit` | ADMIN Bearer |
| `app/api.py:102` | GET | `/adapters/manual/status/{ref}` | ADMIN Bearer |
| `app/api.py:105` | POST | `/adapters/manual/result/{ref}` | ADMIN Bearer |
| `app/api.py:111` | GET | `/adapters/manual/result/{ref}` | ADMIN Bearer |
| `app/api.py:114` | POST | `/adapters/manual/cancel/{ref}` | ADMIN Bearer |
| `app/api.py:117` | POST | `/adapters/mock/submit` | ADMIN Bearer |
| `app/api.py:121` | GET | `/adapters/mock/status/{ref}` | ADMIN Bearer |
| `app/api.py:124` | GET | `/adapters/mock/result/{ref}` | ADMIN Bearer |
| `app/api.py:127` | POST | `/adapters/mock/cancel/{ref}` | ADMIN Bearer |
| `app/api.py:154` | POST | `/tasks` | ADMIN Bearer |
| `app/api.py:175` | GET | `/tasks` | ADMIN Bearer |
| `app/api.py:181` | GET | `/tasks/{task_id}` | ADMIN Bearer |
| `app/api.py:187` | GET | `/tasks/{task_id}/events` | ADMIN Bearer |
| `app/api.py:193` | GET | `/tasks/{task_id}/result` | ADMIN Bearer |
| `app/api.py:213` | POST | `/tasks/{task_id}/dispatch` | ADMIN Bearer |
| `app/api.py:216` | POST | `/tasks/{task_id}/poll` | ADMIN Bearer |
| `app/api.py:219` | POST | `/tasks/{task_id}/collect` | ADMIN Bearer |
| `app/api.py:222` | POST | `/tasks/{task_id}/cancel` | ADMIN Bearer |
| `app/api.py:225` | POST | `/tasks/{task_id}/continue` | ADMIN Bearer |
| `app/api.py:240` | POST | `/artifacts` | ADMIN Bearer |
| `app/api.py:249` | POST | `/artifacts/discovered` | ADMIN Bearer |
| `app/api.py:257` | GET | `/artifacts` | ADMIN Bearer |
| `app/api.py:266` | GET | `/artifacts/{artifact_id}/download` | ADMIN Bearer |
| `app/api.py:277` | POST | `/artifacts/{artifact_id}/verify` | ADMIN Bearer |
| `app/api.py:286` | POST | `/coordinator/plan` | ADMIN Bearer |
| `app/api.py:291` | POST | `/coordinator/run/{parent_task_id}` | ADMIN Bearer |
| `app/api.py:299` | GET | `/coordinator/blocked` | ADMIN Bearer |
| `app/api.py:303` | GET | `/audit` | ADMIN Bearer |
| `app/api.py:311` | GET | `/admin` | ADMIN Bearer |

关键现状锚点：`app/auth.py` 单一 ADMIN Bearer（`require_admin`，compare_digest）；`app/models.py:87` requester 普通字段、`:94` idempotency_key 全局 unique、`:97-99` lease_owner/lease_expires_at/fencing_token、Artifact `:116-132` 无 owner；`app/task_state.py` 现有状态机含 dispatched/validating/planned/approval_required/waiting_*/verifying/unknown。ChatGPT/Muse Service Identity、owner 绑定、外部领取 API、MCP Gateway 均 NOT STARTED。
## 7. BLOCKED 与未核实清单

| 项 | 原因 | 需要谁提供什么 |
|---|---|---|
| 生产 git SHA/分支/漂移 | /opt/amos 非 git、主机无 git | 部署流程改造：镜像打 label 或部署时写 VERSION 文件（实施阶段） |
| Redis 直连健康 | 需凭据，未使用生产凭据登录 | 实施阶段在容器内以既有 env 做 AUTH PING 并留证 |
| MANUS_API_KEY 是否注入 | 只查键名不读值 | 用户确认（既有记录：未注入） |
| ChatGPT 工作空间 MCP/写入/隧道支持 | 无平台验证证据 | 用户在 ChatGPT 工作空间实测或提供套餐/管理员信息 |
| PostgreSQL 集成验收 | CI workflow scope 受限（既有记录） | 隔离 PG 环境跑并发套件（实施阶段） |
| 精确部署时间/来源 | 无部署日志 | 同 git SHA 项 |
