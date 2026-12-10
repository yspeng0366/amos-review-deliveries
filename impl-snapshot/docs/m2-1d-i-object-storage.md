# M2-1D-I：对象存储替换（MinIO → Silo）与基础镜像生命周期

## 1. 选型结论

对象存储定为 **Silo（pgsty/silo）**，MinIO 的社区维护分支（Pigsty 项目，AGPL-3.0），本次经安全审查批准钉版 `pgsty/silo:RELEASE.2026-12-07T07-00-00Z`（amd64/arm64 双架构；OCI index digest `sha256:03a0c8c46c8d171499b7a7765aaea4e868b1efa6c2706b792f863ceffcf3a293`）。

Silo 沿用 MinIO 代码基，预期支持 S3 API、`MINIO_*` 环境变量、`server /data --console-address ":9001"` 启动方式及 `/minio/health/*` 路由。这个兼容性依据不等于目标版本的运行时验收：**新 tag 的健康检查、S3 行为和数据持久化必须以本次 VPS 实测记录为准**。Compose 为兼容保留服务名 `minio`、端点 `http://minio:9000`、卷 `minio_data` 和 `MINIO_ENDPOINT/MINIO_BUCKET/MINIO_ACCESS_KEY/MINIO_SECRET_KEY`；`app/storage.py` 使用自研 SigV4 客户端，ArtifactService 提供 register/read/verify/delete。

## 2. 候选评估

| 候选 | S3 兼容 | 配置/启动兼容 | 数据卷 | 维护状态 | 结论 |
|---|---|---|---|---|---|
| **pgsty/silo** | 同代码基，按 MinIO API 兼容 | MINIO_* env、server 命令、S3 API 与健康端点需在目标版本上实测 | 预期兼容原格式 | 活跃，采用 2026-12-07 发行线 | **采用；生产验收以 VPS 结果为准** |
| quay.io/minio/minio | 原版 | 全兼容 | 原格式 | 仓库已归档，quay 拉取曾被拒 | 淘汰：不可拉取，只可作已有本地镜像的临时回滚源 |
| RustFS | S3 兼容（独立实现） | 不兼容：RUSTFS_* env、需 /logs 卷、健康端点 /health、命令形态不同 | 自有格式，须 S3 层拷贝迁移 | 活跃 | 备选：迁移成本与行为差异都较大 |
| Garage | S3 兼容（子集） | 不兼容：TOML 配置、管理 API 建立布局与密钥 | 自有格式，须迁移 | 活跃 | 备选：单机小卷场景收益不抵成本 |

## 3. 历史本地证据（2026-12-10，Muse 开发环境）

本环境无 Docker；该证据针对旧版 Silo 官方二进制，不针对本次已批准的新镜像：`RELEASE.2026-09-16T00-00-00Z`（commit `2a4d5140`）。当时使用 AMOS 代码验证了 `/minio/health/live`、bucket 创建、MinioStorage put/get/exists/delete、32MB 对象往返 SHA-256、ArtifactService register/read/verify/delete，以及约 129MB 进程 RSS。该证据只标作**历史本地二进制测试**，不得作为本次 VPS 新版本或容器验收。

旧版容器曾在 `pgsty/silo:RELEASE.2026-09-03` 上验证 `mc ready local`；这不能证明 `RELEASE.2026-12-07T07-00-00Z` 的健康检查成功。本次须记录新镜像上实际的 `docker compose ps`、health 状态与 S3 验收结果。

## 4. Artifact 删除修复（源码变更说明）

历史测试发现 `ArtifactService.delete()` 会调用 `storage.delete()`，但 LocalStorage 与 MinioStorage 均缺少 delete 方法。只在两个后端补了最小删除实现（本地 unlink；S3 DELETE，200/204/404 视为成功），没有修改 ArtifactService 的业务流程，也没有削弱 SHA-256 校验或持久化保证。

## 5. 基础镜像安全审查和批准 pin

| 镜像 | 历史/原 pin | 批准部署 pin | 依据与验证状态 |
|---|---|---|---|
| postgres | 16.6 / 原 pin 16.11 | **16.16** | PostgreSQL 官方 2026-11-12 安全发行；迁移兼容以本次 VPS 实测为准 |
| redis | 7.4-alpine | **7.4.12-alpine** | 2026-10-26 发布；AOF 与读写以本次 VPS 实测为准 |
| caddy | 2.8 | **2.11.9** | 官方 2026-11-05 发布；本次执行固定 digest 镜像的配置验证 |
| Silo | 原 pin `RELEASE.2026-09-16T00-00-00Z` | **`RELEASE.2026-12-07T07-00-00Z`** | 用户批准的当前发行线；兼容与 health 必须实测 |
| Python 基础 | 原 pin `3.12.14-slim` | **`3.12.16-slim`** | 官方安全发行；本次 VPS 构建/依赖检查为最终证据 |

所有可固定镜像均使用 tag + OCI index digest；VPS 的真实 pull、`linux/amd64` 平台和 RepoDigest 记录在证据文件中。Tag/digest 的 registry 查询只作版本来源，不能代替服务器上的 pull 或运行验证。

## 6. 本次部署验收项目

- 已在 VPS 实际拉取并检查批准版本的镜像和架构；见 `evidence/vps-image-pulls-and-inspect.txt`。
- 以下项目应以本次部署阶段的真实记录为准：Silo 容器启动与 `mc ready local` 健康状态；S3 建桶、PUT、GET、DELETE、SHA-256；对象在 Silo 重启后的持久化；API/Worker 是否共用 bucket/凭据；Artifact API 的上传、下载、verify 与删除后数据库记录。
- 若固定版本的健康检查失败，应保留错误并验证兼容的健康端点或命令后再修正 Compose。不得以 `service_started` 取代真实健康检查或静默回退旧版本。

## 7. 部署与回滚说明

首次部署必须先启动 PostgreSQL、Redis、Silo，等待健康，然后安全创建 `amos-artifacts` bucket，执行 Alembic migration 与 seed；只有确认 head 为 `005` 后才能启动 API、Worker 和 Caddy。不要在启动 API/Worker 后才迁移。

如新部署失败，停用受影响服务并保留现场和命名卷，不删库、不重建卷。Silo 同代码基可能保留 MinIO 磁盘兼容性，但未经本次版本测试不能作无条件承诺。需要回滚时先备份 PostgreSQL 和对象数据；若兼容性无法验证，优先恢复经核验的备份，不在原卷上盲目切换镜像。
