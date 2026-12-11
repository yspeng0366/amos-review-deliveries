# AMOS 生产部署 / 迁移 / 回滚 Runbook（准备稿，未执行）

> 状态：**只写清单，未执行任何生产操作。** 生产部署与生产迁移 006/007/008 均未授权；
> 执行前须：P0-C2 独立复审 PASS + ChatGPT 阶段放行 + 用户明确批准生产部署。
> 依据：`AMOS_CHATGPT_MUSE_SOURCE_EVIDENCE_V3.md`（2026-12-11 01:07–01:15 CST 只读采集）、
> 实现仓 `docs/deployment.md`、迁移 `006_p0b_identity.py` / `007_p0c_claim.py` / `008_p0c2_artifacts.py`、
> `P0C2_DELIVERY_REPORT.md`（Rev5 历史依据）。
>
> **状态修订（2026-12-11 12:15 CST，泳道 I Rev2，审查截止交付仓 `6361946`）**：P0-C2 Rev6 独立复审 **PASS 限定范围**（交付 `29bb4c7`，全套 PARTIAL 328 passed/2 failed/6 skipped、PG PARTIAL 如实保留，见 `REVIEWS/P0C2_IMPLEMENTATION_REVISION6_REVIEW_20261211.md`）；CI 已解锁并有真实绿跑：实现仓 `yspeng0366/amos-hub-impl` workflow `ci` run `48710369593`，head `27ba32d4867c89fd646a6d7f5cc95e9473a031f4`，conclusion success（job test，含 PG integration 步）；但其后 head（1d2a6ea/1bcd2df/8ba3716/0a84d51）run 均为 failure，当前 HEAD 未绿，不得称当前 CI PASS；PG 仍 **PARTIAL**。下文旧状态句已同步修订，历史轮次 verdict 保留在 REVIEWS/。

## 0. 生产基线（已知，部署前须复核新鲜度）

| 项 | 基线 |
|---|---|
| 位置 | VPS `/opt/amos`（唯一正本，非 git 仓，主机无 git；版本指纹 = 逐文件 SHA256 清单） |
| 版本 | I-FIX1，Alembic **005**，tasks=0（采集时） |
| 容器（6） | worker / amos-api / caddy 2.11.9 / postgres 16.16 / redis 7.4.12-alpine / minio(Silo RELEASE.2026-12-07)；除 caddy 外 healthy |
| 暴露面 | 唯一发布端口 caddy `127.0.0.1:8080->80`；PG/Redis/MinIO/API/Worker 无宿主机端口；客户端走 SSH 隧道 |
| 健康 | `/health` 200、`/ready` 200（采集时） |
| 数据卷 | `postgres_data`（真源）、`redis_data`（仅投递，非真源）、`minio_data`（Artifact 字节） |
| 密钥 | `.env` 宿主机文件（值未读）；compose 内均为 `${VAR:?}` 引用；Manus Key 未注入 |
| 未知项 | 生产 git SHA BLOCKED；`docker-compose.yml.candidate` 与现行 compose 并存、内容未读；精确部署时间 PARTIAL |

**关键推论：生产在 005，落地不是只跑 008，而是 005→006→007→008 三连升。**
- 006（P0-B 身份）：建 principals/credentials/audit_outbox/bootstrap_state/providers/system_config，tasks 加 owner/lease 列、幂等改复合唯一；历史任务 owner 留 NULL 不猜。
- 007（P0-C1 租约）：tasks 加 task_type/cancel/progress 列并确定性回填，建 claim_requests/lease_receipts/rate_limit_buckets/long_poll_slots/config。
- 008（P0-C2 Artifact）：artifacts 加 owner/idempotency/execution/uploader 列并按 task 回填 owner，建部分唯一索引 + `artifact_reclaim_ops` 回收账本及两条部分唯一索引。

## 1. 部署前门禁（全绿才开工）

- [x] P0-C2 实施独立复审 **PASS 限定范围**（Rev6，2026-12-11；Rev5 REVISE 为历史轮次）——仍须阶段放行+用户批准才可部署
- [ ] ChatGPT 给出阶段放行（生产部署审批，阶段 7）；用户明确批准生产迁移+部署（单独批准，不由自动循环代行）
- [ ] CI 状态如实记录：CI 已解锁并有真实绿跑：实现仓 `yspeng0366/amos-hub-impl` workflow `ci` run `48710369593`，head `27ba32d4867c89fd646a6d7f5cc95e9473a031f4`，conclusion success（job test，含 PG integration 步）；但其后 head（1d2a6ea/1bcd2df/8ba3716/0a84d51）run 均为 failure，当前 HEAD 未绿，不得称当前 CI PASS；落地定版 SHA 须有对应绿跑，不得以旧 head 绿跑冒充
- [ ] PG 状态如实记录：当前 **PARTIAL**；部署前至少在隔离 PG16 上完整跑 005→008 升级 + 关键矩阵（见 §2 演练）
- [ ] 目标代码固定 SHA 已定版（实现仓 HEAD + 交付仓报告 SHA 双记录）；镜像以该 SHA 构建并打不可变 tag（禁止只用 latest）
- [ ] 变更窗口已定：通知用户、预留回滚时间；确认无在途真实任务（查 tasks 非终态计数）
- [ ] 执行人/复核人分工明确；全程命令与输出留日志（脱敏，不含密钥值）

## 2. 隔离演练（生产动手前必做）

- [ ] 用生产同版本镜像（postgres:16.16 / redis / Silo / caddy 钉 digest）在隔离环境起栈
- [ ] 恢复一份脱敏/合成的 005 状态库（或空库升至 005 后灌代表性数据：含历史任务、Artifact 元数据+对象）
- [ ] 逐步升级并逐级验证：`alembic upgrade 006` → 校验 → `007` → 校验 → `008` → 校验（不要只跑 `upgrade head` 一把梭，失败时定位到级）
  - 006 校验：principals 等新表存在；历史 tasks owner=NULL；复合幂等唯一生效
  - 007 校验：task_type 回填只取 payload 内合法非空值；claim/lease/限流/长轮询表存在
  - 008 校验：artifacts.owner 已按 task 回填（无 task 的历史行留 NULL）；`uq_artifact_task_idem` 部分唯一；`artifact_reclaim_ops` 及两索引存在
- [ ] 离线 SQL 审阅：`alembic upgrade 005:008 --sql` 通读，确认无意外 DDL/DML、无全表锁长事务风险点
- [ ] 新代码对 008 库冒烟：/health、/ready、建任务→claim→result、Artifact 上传/下载/幂等重放、取消路径
- [ ] 回滚演练：在演练栈实际走一遍 §6 的应用回滚与 §7 的数据恢复，计时并记录
- [ ] 演练结论写回交付仓，ChatGPT 复核后再约生产窗口

## 3. 备份（部署窗口内、停写后执行）

顺序：先停写（§4 步骤 1–2）再备份，保证 PG 与 MinIO 两半一致。

- [ ] PostgreSQL 逻辑备份：`docker compose exec -T postgres pg_dump -U amos -d amos` → 加密、限权存放；记录文件大小 + SHA256
- [ ] 备份可恢复性验证：`pg_restore --list`（自定义格式）或在隔离库试恢复并查 `alembic_version=005`、tasks/artifacts 计数与生产一致
- [ ] MinIO/Silo：镜像/快照 `minio_data` 卷（或 mc mirror 到备份桶）；记录对象数与总字节；抽样对象 SHA256
- [ ] Redis：`redis_data` 卷快照（非真源，丢失不丢任务状态；仍备份以便原样回退投递状态）
- [ ] 代码与配置：`/opt/amos` 全目录 tar（排除 .env 值外泄风险——.env 单独加密备份、与普通归档分开）；记录逐文件 SHA256 清单，与证据 V3 清单比对漂移
- [ ] 现行镜像留档：`docker images` 记录 api/worker 镜像 ID 并打回滚 tag（如 `amos-api:pre-008-<日期>`）；第三方镜像 digest 已钉，确认本地仍在
- [ ] compose 现行文件 + `docker-compose.yml.candidate` 一并归档（candidate 内容部署前须读清：是废弃还是待用，避免误用）
- [ ] 备份清单（路径/大小/SHA256/时间）写入部署日志；备份未验证可恢复 = 不许继续

## 4. 部署执行顺序（窗口内）

1. [ ] 复核基线新鲜度：`docker ps`、/health、/ready、`alembic_version`（应为 005；若不是，停——基线已漂移，先查清）
2. [ ] 停写：停 worker 与 amos-api（`docker compose stop worker amos-api`），caddy 保留或一并停；确认无在途请求/任务执行中
3. [ ] 执行 §3 全部备份并验证
4. [ ] 放入新代码（固定 SHA 对应快照），`docker compose config --quiet` 校验渲染配置与端口（仍只 127.0.0.1:8080）
5. [ ] 构建新镜像并打不可变 tag：`docker compose build`（api/worker 同镜像）
6. [ ] 起基础服务并等 healthy：`docker compose up -d postgres redis minio`
7. [ ] 逐步迁移（每步留输出、查版本）：
   - `docker compose run --rm --no-deps amos-api alembic upgrade 006` → 校验（§2 清单）
   - `... alembic upgrade 007` → 校验
   - `... alembic upgrade 008` → 校验
   - 任一步失败：**立即停**，保全卷与日志，按 §6/§7 决策，不删库、不 `down -v`、不盲目重跑
8. [ ] 身份初始化：按 P0-B 设计执行 bootstrap（建 admin/chatgpt/muse principals 与凭据；凭据只经安全通道录入，不进日志/聊天/文件）；确认旧单一 ADMIN Bearer 旁路已关闭
9. [ ] 起应用：`docker compose up -d amos-api worker caddy`，等全部 healthy
10. [ ] 冒烟验收（§5）全过后才宣布落地；不过则回滚决策（§6）

## 5. 冒烟验收清单

- [ ] `/health` 200、`/ready` 200（经 SSH 隧道 127.0.0.1:18080）
- [ ] 6 容器 healthy（caddy 无 healthcheck，看进程与端口）；无新增宿主机发布端口
- [ ] `alembic_version=008`
- [ ] 认证矩阵抽查：无效 token 401、过期 410 credential_expired、scope 不足 403、越权 404
- [ ] 任务闭环（内部安全路径）：建任务→claim（租约/fencing）→progress→result→查状态；取消 queued 与 running 各一例
- [ ] Artifact：上传→下载字节一致（SHA256）、同键重放 200、超限/魔数不符拒绝、result 引用绑定
- [ ] 审计：成功与拒绝均有 audit 记录，audit_outbox 无积压异常
- [ ] 历史数据完好：迁移前 tasks/artifacts 计数与抽样行比对一致；历史 owner=NULL 行不对外暴露
- [ ] 日志无密钥明文、无持续报错；磁盘/内存水位正常（6 容器内存上限合计 1344MiB）
- [ ] 验收证据（命令输出脱敏版）写回交付仓，请 ChatGPT 复审落地结论
- [ ] 注意：冒烟通过 ≠ Cue 正式闭环；Manus Key 注入与真实派活是独立授权、独立验收，不在本次默认范围

## 6. 回滚决策与应用回滚（优先路径）

触发条件（任一）：迁移失败、应用起不来、冒烟关键项失败、数据校验不一致。

- [ ] 先停 api/worker 保全现场：保全卷、日志、失败输出；**禁止** `docker compose down -v`、禁止删卷/删库/删部署目录清错
- [ ] 判断回滚层级：
  - **仅应用问题、schema 已升且新旧代码兼容性未证**：不要假设旧代码能在 008 schema 上跑——006 改了幂等唯一约束、008 加了列与账本，旧代码（005 时代）大概率不兼容。优先修新代码前滚（fix-forward），或走 §7 数据恢复
  - **迁移中途失败**：查 `alembic_version` 停在哪一级、该级 DDL 是否部分生效（PG DDL 事务性通常整级回滚，但须实查）；决策是修因后重跑该级，还是 §7 恢复
- [ ] 应用回滚（仅当已验证旧镜像+当前 schema 兼容时）：切回 §3 留档的回滚 tag 镜像，`up -d amos-api worker caddy`，复跑 §5 基础项
- [ ] Alembic downgrade 警示（默认不用）：
  - 008 downgrade 会删 `artifact_reclaim_ops` 与 artifacts 新列——上线后产生的回收账本/owner 数据将丢
  - 006 downgrade 在存在跨 owner 重复 idempotency_key 时**主动拒绝**（设计如此）；且删 principals/credentials/audit_outbox，身份数据全丢
  - 005 downgrade 在有新毫秒时间戳时可能失败（既有文档警示）
  - 结论：生产回滚以「备份恢复」为主，downgrade 只作演练栈验证过的最后手段，且须单独批准

## 7. 数据恢复（最后手段，单独批准）

- [ ] 停 api/worker/caddy，保留故障现场快照（当前卷另行快照后再动）
- [ ] PG：用 §3 验证过的备份恢复到受控栈（先隔离验证再切生产）；恢复后查 `alembic_version=005`、计数一致
- [ ] MinIO：恢复 `minio_data` 备份，与 PG 元数据成对（两半必须同一时间点，禁止只恢复一半）
- [ ] Redis：恢复快照或接受投递状态重置（任务状态以 PG 为准，worker 重启会重排队合格任务）
- [ ] 代码/配置：还原 `/opt/amos` 归档与 .env（加密备份），镜像切回回滚 tag
- [ ] 起栈后复跑 §5 基础项 + 历史 Artifact 下载抽查（字节+哈希）
- [ ] 写事故/回滚报告入交付仓，ChatGPT 复审后再定重试窗口；同一失败不原样重跑

## 8. 落地后收尾

- [ ] 观察期：落地后首日盯 /ready、容器健康、audit_outbox、回收账本 pending 数、磁盘水位
- [ ] 更新台账：生产版本指纹（新逐文件 SHA256）、Alembic 008、镜像 tag/digest、备份位置与保留期
- [ ] 备份转常态：PG 定期 pg_dump + MinIO 镜像 + 恢复演练排期（本次手动备份不算常态机制）
- [ ] 后续阶段另行授权：Gateway 真实连通、Cue Key 注入与正式闭环、CI 当前 HEAD 绿跑、PG 全覆盖——均不在本 runbook 授权内

## 附：已知缺口（写清单时未验证项）

- 生产现状为 2026-12-11 01:15 CST 快照，之后是否变化未复核（部署前 §4-1 复核）
- `docker-compose.yml.candidate` 内容未读；.env 键值未读（只知键名存在）
- 006/007/008 在真实生产数据量下的锁表时长未测（tasks 采集时为 0，数据量小，但 artifacts 量未知）
- CI 仅旧 head 27ba32d 绿跑、当前 HEAD 未绿，PG PARTIAL（2026-12-11 12:15 修订）；本清单不把它们写成已通过
