# P0-A 源码与非生产基线确认

> 冻结合同基线：V3.1/1.0，SHA `fe4ebed4f9eb85f2d3090b09723306f44c7b5c2e`，合同复审 PASS，本地校验 75/75。合同 PASS ≠ 实现/PG/MCP/E2E/生产 PASS。
> 本阶段只读确认，未修改生产、未读取或复制生产凭据、未写业务代码。

## 1. 仓库现状（实查）
| 项 | 事实 | 状态 |
|---|---|---|
| 公开 AMOS 主仓 | 无（V3 证据已确认） | BLOCKED（实现仓待定，见 §5） |
| 生产正本 | VPS `/opt/amos`，非 git、主机无 git，生产 SHA 不可得 | BLOCKED（不触碰） |
| 本地源码副本 | `~/workspace/amos-relay-hub`，git 已 init 但 **0 commit**，分支 master，工作树含 .venv/amos.db 等本地文件 | PARTIAL |
| 副本与生产一致性 | V3 阶段逐文件 SHA256：宿主机 87/87、api 容器 48/48 一致（快照时点） | PASS（历史证据） |
| 交付/审查仓 | `yspeng0366/amos-review-deliveries` master，HEAD=fe4ebed | PASS |

## 2. 技术栈与依赖
- Python 3.12.3（本地实测）；FastAPI≥0.115、SQLAlchemy≥2.0、Pydantic≥2.7、Alembic≥1.13、psycopg[binary]≥3.1、redis≥5.0、python-multipart、pytest≥8、httpx。
- **无依赖锁文件**（无 uv.lock/poetry.lock/*.lock），requirements.txt 与 pyproject.toml 双份且版本下限式声明：可复现性 PARTIAL，P0-B 前须生成锁文件并固定。
- 模块：app/{api,tasks,coordinator,worker,queue,artifacts,storage,auth,models,task_state,registry,adapters}；现有 auth 为单一 ADMIN Bearer（app/auth.py，ADMIN_BOOTSTRAP_TOKEN，compare_digest，未配置 503）；Task.requester 普通字段（models.py:87）、idempotency_key 全局 unique（:94）、lease 三字段（:97-99）、Artifact 无 owner、无 review 模块。

## 3. 迁移基线
Alembic 001→005 线性链（001_initial…005_submitted_ms_bigint），head=005，与生产一致（V3 证据）。P0 新增迁移从 006 起，只在非生产库执行；回滚方案见实施计划。

## 4. 测试环境与隔离
| 项 | 事实 | 状态 |
|---|---|---|
| 单元/接口测试 | tests/conftest.py 强制 sqlite 临时库 + 测试专用 ADMIN token，每测 drop_all 重建；不读生产 .env | PASS（隔离设计） |
| PostgreSQL 集成 | tests/test_postgres_integration.py 需 `AMOS_PG_TEST_URL` 指向一次性 PG，未设置则 skip（明确不以 SQLite 替代） | NOT STARTED（本机无 docker、无一次性 PG） |
| Redis | compose 定义 redis:7.4.12-alpine；本地无 docker，测试 Redis 未 provision | NOT STARTED |
| compose | docker-compose.yml 含 postgres:16.11/redis/minio(silo)/worker/caddy，与生产同构但本地未运行 | PARTIAL |
| 生产凭据 | 本阶段未读取、未复制；测试凭据独立 | PASS |

隔离结论：代码与测试设计层面与生产隔离成立；PG/Redis 真实测试环境尚未建立，P0-D 前必须 provision 一次性 PG16+Redis7（本地 compose test profile 或 CI service），在此之前 PG 相关结论一律 NOT STARTED。

## 5. 待审查决策（阻塞 P0-B 代码）
1. 实现仓：建议新建独立仓（暂名 amos-hub-impl）承载源码/迁移/测试，交付仓继续只做审查材料；或用户指定既有仓。未定前不写业务代码。
2. 依赖锁：生成 uv.lock 并以之为准（需确认工具链）。
3. 一次性 PG/Redis 的 provision 方式（本地 compose / CI service / 云上测试实例）。

## 6. R8–R10 实施基线补齐（本轮）
| 项 | 证据 | 状态 |
|---|---|---|
| 实现仓 | 私有仓 `yspeng0366/amos-hub-impl`（PRIVATE，gh 实查） | PASS |
| 基线 commit | `974f6c3914291ec1d4635af7ea33b2addf7cf211` master，工作树干净 | PASS |
| 来源 | 已核验 source_snapshot 102 文件导入，未复制 .venv/amos.db；与 SOURCE_SHA256SUMS 核对 match=100、diff=2（.gitignore、pyproject.toml 为基线补齐）、missing=0 | PASS |
| Python/锁 | Python 3.12（.python-version，requires-python >=3.12,<3.13），uv 0.13.9 生成 uv.lock（45 包，81309 字节）已提交 | PASS |
| CI workflow | 已编写（PG16/Redis7 service、uv lock --check、uv sync --locked、redis 探针、pytest 全量），但当前 GitHub token 无 workflow scope，push 被平台拒绝（remote rejected），workflow 未进入实现仓、CI 未运行 | BLOCKED |
| PG/Redis 测试 | 待 CI workflow 落地后由 service containers 提供一次性环境；本地未运行 | NOT STARTED |
解锁路径：用户为 token 增加 workflow scope 或在 GitHub 网页端添加 workflow 文件后，CI 即可运行；在此之前不声称 CI/PG PASS。
