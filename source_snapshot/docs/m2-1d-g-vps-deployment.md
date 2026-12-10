# M2-1D-G：2GB VPS 部署操作手册（DediRock 洛杉矶 KVM，2GB RAM）

状态：部署方案已获批准并正在执行。SSH 主机身份、远端预检和
root-only 部署前备份已经完成；最终服务状态和验收结果以本次部署
报告与证据文件为准。不要把本手册中的通用命令未经检查重复运行。
本手册不包含任何真实凭据；所有密钥只经宿主环境变量注入。
入口方案已由方案 C 取代旧公网 TLS 设计：AMOS 仅通过 SSH 隧道访问，
不得为本栈开放公网 80/443，不需要 DNS 或 `PUBLIC_DOMAIN`。

## 1. 推荐拓扑（单机 Compose，复用现有架构）

六个服务与现有 docker-compose.yml 完全一致，不删减核心功能：

| 服务 | 作用 | 对外端口 | mem_limit（M2-1D-H 复核值） |
|---|---|---|---|
| caddy | SSH 隧道后的 HTTP 反代 amos-api:8000 | VPS `127.0.0.1:8080` → 容器 `:80` | 64m |
| amos-api | FastAPI + 管理 UI | 无（经 Caddy） | 256m |
| worker | 队列消费、任务驱动 | 无 | 256m |
| postgres 16 | 唯一事实源 | 无 | 384m |
| redis 7 | 唤醒/投递（Streams），非事实源 | 无 | 128m |
| minio | Artifact 字节存储 | 无（控制台 9001 不发布） | 256m |

六容器上限合计 **1344MB**；另给每个容器设了 memswap_limit
（上限的 2 倍），把单容器可用的「内存+Swap」也封顶。
镜像版本策略（2026-12-10 安全审查后，按用户批准）：
postgres:16.16、redis:7.4.12-alpine、caddy:2.11.9、
对象存储引擎 `pgsty/silo:RELEASE.2026-12-07T07-00-00Z`，
Python 构建基础镜像 `python:3.12.16-slim`。PostgreSQL、Redis、
Silo、Caddy 的 Compose tag 和 Python 基础镜像均固定已核验的 OCI
index digest；服务名仍叫 `minio`，见
`docs/m2-1d-i-object-storage.md`。首次拉取后把 VPS 实际
`docker image inspect` / `docker compose images` digest 记入日志；
升级只通过显式改标签 + 回归后进行，不自动追新。

持久化：named volumes `postgres_data / redis_data / minio_data /
caddy_data / caddy_config`。重启策略：全部 `unless-stopped`。
启动顺序：api 与 worker 均等 postgres/redis/minio 全部 healthy
后才启动；caddy 依赖 api。Compose 使用 Silo 镜像内的 `mc ready local`
健康检查，10s 间隔、15s 启动宽限。目标版本必须在 VPS 实际验证为
healthy；若失败，保留错误并修正为该版本已验证的健康检查，不能退回
`service_started`、不能跳过健康 gating，也不能静默换回旧版本。

## 2. 2GB 内存评估（M2-1D-H 复核）

物理内存总账（2048MB）：

| 分配 | MB | 依据 |
|---|---|---|
| 六容器 mem_limit 合计 | 1344 | 见第 1 节表 |
| 宿主 OS + Docker 引擎 + systemd 等 | 约 400–550 | 轻量 VPS 常见占用 |
| 文件缓存与突发余量 | 约 150–300 | 剩余部分，缓存可回收 |
| **合计** | **2048** | |

单服务典型 RSS 与新上限的余量：

| 服务 | 典型 RSS | 新上限 | 余量判断 |
|---|---|---|---|
| postgres（已调参：shared_buffers 64MB、max_connections 50、work_mem 4MB） | 120–200 MB | 384m | 充足；调参后峰值主要来自连接与排序，均有界 |
| redis（--maxmemory 80mb、noeviction） | 15–40 MB | 128m | 充足；数据集封顶 80MB，超限拒绝写入而非 OOM |
| minio | 100–200 MB | 256m | 偏紧但可用；大文件直传时内存涨幅有限（流式），并发大上传是主要风险 |
| amos-api（uvicorn 单进程） | 120–200 MB | 256m | 可用；大响应/并发请求高峰可能触顶 |
| worker（单进程） | 100–180 MB | 256m | 可用；轮询与收集为轻量 HTTP+DB 操作 |
| caddy | 15–40 MB | 64m | 充足 |

诚实结论：在**单用户、低并发、Artifact 体量适中**的前提下，
1344MB 上限组合可以在 2GB 上可靠运行；这不是压低上限凑数——
每个上限都高于其典型 RSS 的 1.3–2 倍，且 PG/Redis 已做参数封顶。
**边界**：若出现多任务并发长轮询 + 大 Artifact 高频上传，
minio 与 api 会先触顶；届时的正解是升配内存或把 MinIO 换成
外部对象存储，而不是继续压低其他服务上限。

### Swap 策略

目标 VPS 已有 2GB Swap 且处于启用状态。本次部署不新建 swapfile，
不更改 `/etc/fstab`、`vm.swappiness` 或任何现有 sysctl 配置；不要把
下方历史通用配方直接应用到目标机。Swap 仅是峰值保险，不是内存扩容；
持续占用超过 512MB 应视为容量告警。Compose 的 `memswap_limit` 按
每容器 `mem_limit` 的 2 倍设置。

### OOM 症状与恢复（按服务）

通用观察：`docker stats` 看各容器用量；`docker inspect` 的
OOMKilled 标记与 `dmesg | grep -i oom` 确认是否被杀；
`docker compose ps` 看重启次数。

| 服务被 OOM 杀后 | 可观察症状 | 恢复 |
|---|---|---|
| postgres | API/Worker 报连接错误；任务状态停滞 | unless-stopped 自动重启，PG 自行崩溃恢复（WAL 重放）；重启后核对 /ready 与最近任务状态；数据不丢（卷持久化） |
| redis | Worker 投递停滞，但 DB 状态完好 | 自动重启，AOF 恢复；未 ack 的 Streams 条目靠 pending claim 重投，不丢任务 |
| minio | Artifact 上传/读取 5xx；任务本身不受影响 | 自动重启，卷数据完好；失败的 Artifact 操作按未验证状态保留，可重试 |
| amos-api | Caddy 返回 502 | 自动重启；/health 恢复即通 |
| worker | 任务停在中间状态不再推进 | 自动重启；启动时 requeue_dispatchable 恢复已派发任务的轮询/收集，租约过期后由 fencing 保证旧实例写不回 |
| caddy | VPS 本机 `127.0.0.1:8080` 或 SSH 隧道无响应 | 自动重启；本方案不申请公网证书 |

### 监控（最小集）

- 每日一眼：`docker compose ps` + `docker stats --no-stream` +
  `free -m`（重点看 Swap 已用量）。
- 告警线：任一容器用量持续 >90% 上限、Swap 持续 >512MB、
  postgres 重启次数增加、磁盘空闲 <1GB。
- 容器日志默认 json-file 无上限是隐患：磁盘吃紧时在
  daemon.json 给日志加 max-size 10m / max-file 3 后重启 Docker。

## 3. 从空 VPS 到正常运行（完整步骤）

前置：通过独立可信渠道核对 SSH 主机指纹；方案 C 不需要 DNS。以下命令在 VPS 上执行。

```bash
# 1) 系统与 Docker
sudo apt-get update && sudo apt-get install -y ca-certificates curl
# 按 Docker 官方文档安装 docker-ce 与 compose 插件后：
docker --version && docker compose version

# 2) 核对现有 Swap 和 sysctl；目标 VPS 已有 2GB Swap。
#    本次不创建新 swapfile，也不修改 /etc/fstab 或 sysctl。
free -h
swapon --show
sysctl vm.swappiness net.ipv4.ip_forward net.ipv6.conf.all.forwarding

# 3) 放置本次验收源码至 /opt/amos；先确认目录不存在或为空。
install -d -o root -g root -m 0750 /opt/amos
cd /opt/amos

# 4) 宿主 .env（唯一凭据入口，权限 600，不进 Git/镜像/数据库）
cp .env.example .env && chmod 600 .env
# 编辑 .env：填 POSTGRES_PASSWORD / REDIS_PASSWORD / MINIO_ROOT_USER /
# MINIO_ROOT_PASSWORD / ADMIN_BOOTSTRAP_TOKEN。不要设置 PUBLIC_DOMAIN。
# MANUS_API_KEY：仅当用户已单独决定注入时才填；真实 harness 仍需
# AMOS_REAL_MANUS=1 与用户明确授权，部署本身不会触发真实调用。

# 5) 构建并先起依赖
docker compose build
docker compose up -d postgres redis minio

# 6) 首次迁移（必须在 api/worker 首次启动之前，见第 4 节顺序警告）
docker compose run --rm --no-deps amos-api alembic upgrade head

# 7) 种子注册表
docker compose run --rm --no-deps amos-api python -m app.seed

# 8) 起全栈
docker compose up -d amos-api worker caddy

# 9) 验证
docker compose ps
curl -fsS http://127.0.0.1:8080/health
curl -fsS http://127.0.0.1:8080/ready
# 客户端先运行：ssh -N -L 18080:127.0.0.1:8080 <SSH_USER>@<VPS_IP>
# 然后访问 http://127.0.0.1:18080/admin；健康页和管理页不要求 Bearer。
# 跑一个 Mock 端到端任务确认链路；不要直接跑真实 harness
```

## 4. 首次迁移安全（实测结论）

- 空 PostgreSQL 16 上 `alembic upgrade head`（001→005）实测成功，
  且重复执行为 no-op，安全。
- **顺序是硬要求**：API 启动时 `init_db()` 会 `create_all`。
  若在空库上先启动了 api/worker，表已被 create_all 建出，
  随后再跑 `alembic upgrade head` 会因表已存在而失败（本阶段实测复现）。
  因此必须严格按步骤 6→8 的顺序：先迁移，后起应用。
- 若误先启动：立即停 API/Worker，保留数据库、卷和日志，先检查迁移
  状态并制定恢复方案；本手册禁止用删库或重建卷清除错误。
- `alembic check` 对当前 head 存在既有的模型/迁移细节差异
  （nullable 与个别索引项，M2-1D-G 之前即存在），不阻塞按迁移部署；
  迁移链本身是部署时的结构来源，应用对迁移后结构有 PG 全量回归背书。

## 5. 凭据注入（部署环境）

- 唯一路径：宿主 `.env`（chmod 600）→ Compose 插值 →
  amos-api 与 worker 两服务环境变量 `MANUS_API_KEY`；
  AMOS 数据库只存引用 `env:MANUS_API_KEY`。
- 不进镜像：Dockerfile 只 COPY app/schemas/migrations/alembic.ini；
  M2-1D-G 新增 `.dockerignore` 排除 `.env`、`.git`、`.venv`、本地库。
- 不进日志：Adapter 不记录 Key、错误不回显（M2-1D-E 已验证）。
- 真实 harness 在部署环境仍默认关闭：测试代码不在镜像内，
  且需 `AMOS_REAL_MANUS=1` + 变量存在 + 用户明确授权三者齐备。

## 6. 部署前检查清单

- [ ] VPS 内存 2GB、可用磁盘 ≥20GB、Swap 2GB 已启用
- [ ] Docker 与 Compose 插件版本可用
- [ ] `.env` 已填齐必填项且 chmod 600，未提交 Git
- [ ] SSH 主机指纹已通过独立可信渠道核验；方案 C 不需要 PUBLIC_DOMAIN/DNS
- [ ] 源码包 SHA-256 与交付 Verify Pack 一致
- [ ] 迁移在 api/worker 首次启动之前执行（步骤顺序已核）
- [ ] MANUS_API_KEY 是否注入已由用户单独决定；未决定则留空，
      系统以未验证状态运行，不假健康
- [ ] 备份策略知悉：pg_dump + MinIO 卷镜像（见 docs/deployment.md）

## 7. 回滚方案

- 应用回滚：保留上一个源码包与镜像标签；`docker compose down`
  后用旧包 `build && up -d`，数据库迁移为加法式，旧代码可读新结构
  （005 仅加宽列类型，向后兼容）。
- 迁移回滚：每支迁移带 downgrade；确需退版时先 pg_dump 备份，
  再 `alembic downgrade <上一版本>`。注意 005 downgrade 会把
  submitted_ms 收窄回 INTEGER，已有真实毫秒时间戳行会失败——
  有数据时禁止直接 downgrade 005，应走备份恢复路径。
- 整体回滚：先备份并验证数据库与对象数据，停止服务并保留所有卷；
  不运行 `docker compose down -v`，不删除未知或未备份的数据。
- 数据恢复：按 docs/deployment.md 的 Backup/Restore 节执行
  （PG dump + MinIO 卷两半齐备才算完整恢复）。
