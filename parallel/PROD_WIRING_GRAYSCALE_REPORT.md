# 生产接线灰度报告 — Cue 单账号（2026-12-11）

**授权**：项目所有者 2026-12-11 23:16 Asia/Shanghai 指令「授权生产接线灰度」，三步于
2026-12-11 15:17–15:24 UTC 在该指令下执行。所有者授权声明已在本 ChatGPT 对话内以用户
消息发出（2026-12-11 约 15:29 UTC，r1 BLOCKED 之后、r2 指针之前；复审者可核对原文：
范围 Cue 单账号 Stage4 §5 三步、排除项、回滚条件、逐步固定 SHA 送审），复审方已在对话内
确认收到并按其为本轮执行边界。范围仅 Cue 单账号、Stage4 决策包 §5 三步；其他 agent、
重复注入/新凭据处理、扩围、L4/L5 与 Gateway E2E 验收声明均不在授权内。异常立即回滚（判据见 §5）。

**r1 处置（Rev2 新增）**：r1 delivery `2a6246df1e85a7ad47360db4854a3f2de2577bd2` 复审
verdict BLOCKED（review commit `a3bf891d41275731fef4b84f572c799cd96ef4fb`），唯一阻塞为
授权未在对话内可核验。根因（如实）：r1 指针被常驻 watcher 自动领取发送，先于所有者授权
声明消息，顺序失败；报告中「授权声明先于指针」的表述在 r1 实际发送时不成立，Rev2 已更正
为上文实际时序。处置：①所有者授权声明已补发入本对话并获确认（见上）；②r1 BLOCKED 后
未再做任何生产写入/派发/重试/凭据操作，本 Rev2 仅改报告与证据绑定文件；③watcher 已暂停，
r2 指针由 operator 手动发送（可见 composer、未清空不重发），inbox 回写 replied 后再恢复
watcher，防重复领取。技术证据（§1–§7）与 r1 相同，未改动实测数字。

**基线**：Stage4 r3 PASS delivery `e91102df7e1e20ccd61d9ae15146ab9135f3dd0c`；
Cue Rev14 PASS delivery `67986e7fe22a0e34ddf4f8826f5427fe48332537`（L1–L3，registry healthy / submit_verified）。
r1 基线 HEAD `2bd5be7dbfaffaf3f213c4d93d4a508777bd68e7`；Rev2 基线 HEAD（r1 inbox 回写）
`53a3afabd38c6f31fa261a42516796e19b91236c`。
本轮无生产代码变更：生产侧新增文件仅 DB 备份一份（§1），派发仅 §3 一次正式任务；
未改生产代码、未重启容器、未改 registry、未读/未打印任何密钥值（.env 只记指纹）。

状态口径：灰度三步实测完成（下文逐项证据）；观察项 1 条（§3 unknown 需人工 coordinator/run
收尾）如实保留，未声称生产常态接线就绪，整体仍 PARTIAL（见 §6）。

**r4 处置（Rev5 新增）**：r4 delivery `1451d4dcd3f542f33e2cb4fb12225f5594a1132d` verdict
REVISE（review commit `dee08c8`，Rev5 基线 `f69f83e74ede6f53ccca95cea6dce356b222591f`），
余候选×生产 schema 配对一项。Rev5 已实跑（新增
`evidence/prod_wiring_grayscale_candidate_005.txt`）：候选 `766a598` 对隔离恢复的生产
005 副本克隆跑适用子集 test_postgres_integration（排除会降级 schema 的 migration_002/003
生命周期 2 项），schema 全程钉在 005（alembic before/after=005）：**9 passed, 9 failed**。
9 失败全部为候选模型写路径引用 006/007 新增列（owner_principal_id 等 UndefinedColumn）——
即候选代码可读生产 005（r4 ORM 探针），但写路径不兼容 005，候选部署必须先跑迁移
006–008。N/A 映射不变（p0b=006、p0c=007、p0c2/pg_bound=008、pg12=audit_outbox）。
据此 Stage4 §5 步2 明确保持 **PARTIAL**：影子兼容结论为「候选读兼容、写需迁移」，
不声称步2 完整通过；步3 首批确认未 evidenced、PARTIAL 接受不变；整体灰度 PARTIAL。
本轮请求按此有界范围裁决，不再以补证据为由扩围或重派。

**r3 处置（Rev4 新增）**：r3 delivery `88ccd4854d6e9705493a4e78d89b0994fabe85a2` verdict
REVISE（review commit `e9cde07`，Rev4 基线 `bcb898581b3a2089fbe1910cddd1531dcd777aa2`）；
R2-1/R2-4 已接受（回滚 host-local 限制保留），余影子配对与首批确认两项。Rev4 处置：
- 影子配对（新候选代码 × 生产 DB 副本）：新增
  `evidence/prod_wiring_grayscale_candidate_shadow.txt`、
  `evidence/prod_wiring_grayscale_candidate_005.txt`。候选源 = amos-frr-wt HEAD
  `766a598cc3c3027ad414552d191ba9decf5f680e` 干净 worktree（关键文件 sha256 入证据）；
  生产 DB 备份副本恢复进隔离 PG（alembic 005、cue healthy rev6、计数 15|14）；
  候选代码以 `default_transaction_read_only=on` 原生 SQL + ORM 读取生产副本成功
  （cue healthy rev6、tasks=14）；候选完整 Stage2 矩阵（含 pg_bound）**27 passed EXIT=0**
  （候选代码×候选 schema，隔离 PG）。分类映射：候选迁移 006_p0b_identity /
  007_p0c_claim / 008_p0c2_artifacts 与 audit_outbox 为候选独有功能，不在生产（005）、
  不在本灰度接受范围内；r3 的 4 项矩阵失败即此映射（生产代码缺候选功能），不重标为通过。
  生产副本只读、未写生产、副本用完删除。
- 首批人工确认：无同期逐任务确认 artifact 存在（已核查），不补造、不重派；
  该控制记为**未 evidenced**，Stage4 §5 步3 接受范围据此限定：单任务派发事实与
  恰好一次对账成立，但「首批人工确认」控制不声称已满足。限额已用满。
- 回滚限制保留：api/worker 镜像仅本机保留、无仓外导出，非 PostgreSQL 卷无独立快照，
  不声称可移植灾备。

**r2 处置（Rev3 新增）**：r2 delivery `22f3a53da12cc233c6dc3ec0a0bd47191a7367a8` verdict
REVISE（review commit `660ec05`，inbox 回写 `d04da7dfe749a312ab62fb720b54a87ebf01f1af` 为
Rev3 基线），授权阻塞已关闭，余 R2-1~R2-4 证据补齐项。Rev3 逐项处置（全程只读/影子，
未再派发、未写生产、未碰凭据）：
- R2-1 回滚点可复现：新增 `evidence/prod_wiring_grayscale_rollback_point.txt`——六容器
  container ID / 不可变 image ID（digest）/ 挂载卷 / 本机保留镜像清单（image ID 与运行容器
  一致）/ compose 快照哈希 / DB 备份复核哈希；恢复演练已在隔离影子副本完成（见 R2-2），
  生产未恢复。限制如实：api/worker 为本机自建镜像、无仓外导出，回滚依赖本机镜像保留。
- R2-2 影子验证：新增 `evidence/prod_wiring_grayscale_shadow.txt`——生产代码副本
  （app/api.py sha256 与生产一致）+ DB 备份副本恢复进隔离 PG（pg_restore exit 0，
  alembic 005、11 表、cue healthy rev6 submit verified、计数 15|14|5|11 与快照一致）；
  全套回归（生产 tests/）**261 passed, 1 skipped, EXIT=0**；Stage2 矩阵对生产代码
  **21 passed, 4 failed**——4 失败均为候选代码独有功能在生产缺失（迁移 006/007、
  audit_outbox），非生产 schema 不兼容；test_p0c2_pg_bound 因依赖候选新模型类
  （ArtifactReclaimOp）未纳入，如实排除。影子期生产写入 = 0（副本在本地隔离实例，
  用完删除）。
- R2-3 首批人工确认：确认链为所有者 2026-12-11 23:16 Asia/Shanghai（15:16 UTC）指令
  「授权生产接线灰度」→ 执行简报在派发前（15:19:45 UTC POST /coordinator/plan 之前）
  明确限额「仅 Cue、首批 1 个真实任务、异常立即停」→ step3 证据文件头同期记录该限额。
  如实声明：不存在独立的逐任务人工点击确认记录，确认即上述所有者指令 + 派发前限额简报，
  绑定本轮唯一任务 parent `07234860d4474912b9714af85b5e43f4` / child
  `da79d6435b034e3ebfcce1375c248e98` 与 1 任务上限（已用满，未再派发）。
- R2-4 游标链对账：新增 `evidence/prod_wiring_grayscale_cursor_chain.json`——只读重拉
  provider task.listMessages 全分页 13 页、618 事件去重 618、末页 has_more=false、
  相邻页游标哈希链相等、工单号 AMOS-OPS-20261211-8c3a378f 事件恰 2
  （user_message fWNeHYqdHg2DCIkUOnkMKA ×1 + assistant_message oWzhieBpBO0FpOdna0m1Hl ×1），
  无正文/URL 入档。

## 1. 冻结与备份（§5 步 1，回滚点先行）

证据：`evidence/prod_wiring_grayscale_step12.md`（2026-12-11 15:17 UTC 快照，15:17:49 UTC 备份）。

- 生产六容器 6/6 Up、重启计数均为 0：amos-api / worker（Up 3h healthy，2026-12-11T12:38Z 起）、
  postgres:16.16 / redis:7.4.12-alpine / minio(pgsty/silo) / caddy:2.11.9（Up 26h）；
  仅 caddy 绑 `127.0.0.1:8080->80`，其余端口未对外发布。
- 健康端点：`GET /health` 200 `{"status":"ok"}`，`GET /ready` 200 `{"status":"ready"}`，
  备份后复查仍 200、六容器不变。
- registry 读回（API + DB 双路一致）：Cue `status=healthy`，`revision=6`，
  `verified_at=2026-12-11T12:39:39.822323+00:00`，capabilities manual_handoff verified=true、
  submit verified=true（submit_verified=true）；注册表全量 15 条 = healthy 1（cue）/
  unverified 9 / revoked 5（fake-* 测试条目）。
- .env 指纹（未读值）：`/opt/amos/.env` size=525 mode=600，
  sha256=`371a3bd5b343d778c64fe3536aa8e609facea614be8ab8883f8a9f92ec0ef323`；
  docker-compose.yml sha256=`1f7c70311de4156e7954185872ab7655a5c694f0dbef82ac369ef0fa76849608`。
- DB 备份：`/root/amos-backups/amos-db-prod-wiring-step12-20261211T151749Z.dump`，
  38094 bytes，sha256=`ae74f9c6ef13847d5023d07e4719e278afa471766195b47eec859d3f36b0c266`，
  mode=600（目录 700），`pg_dump -Fc --no-owner --no-privileges`；
  `pg_restore --list` 可解析（TOC Entries=45，TABLE DATA 11 条对应 11 张表）。
  灰度当步未做恢复演练；Rev3 已在隔离影子副本完成恢复演练（pg_restore exit 0，
  见 r2 处置 R2-2），生产未恢复/未写。
- Rev14 追认补丁清单在位核对：现行已打补丁 6 文件（app/api.py、registry.py、schemas.py、
  coordinator.py、worker.py、task_state.py，2026-12-11 mtime，sha256 逐项见证据文件），
  对应 .bak 回滚备份件全部在位，另 `review/git-diff.patch`（4404B）在位。

## 2. 影子接线（§5 步 2，只读，不写生产）

证据：`evidence/prod_wiring_grayscale_step12.md` 影子核验节。全部 DB 查询以
`default_transaction_read_only=on` 执行，影子期生产写入数 = 0（本步仅新增 §1 备份文件）。

- PostgreSQL 16.16，DB 大小 8608791 bytes；Alembic `alembic_version=005`，磁盘 migrations
  001–005 齐全，head=`005_submitted_ms_bigint.py`，无迁移漂移。
- 表 11 张：adapter_turns, agent_capabilities, agent_conversation_locks, agents,
  alembic_version, artifacts, audit_log, dispatches, manual_handoffs, task_events, tasks。
- 关键列兼容：agents(status/verified_at/revision/secret_ref)、
  agent_capabilities(name/direction/verified/supports_*)、
  tasks(parent_task_id/idempotency_key/lease_owner/lease_expires_at/fencing_token)、
  dispatches(submit_status)、adapter_turns(delivery_status/submitted_ms)，
  与 registry 读回字段对齐，未发现结构性不兼容。
- 行数快照：agents=15，agent_capabilities=26，tasks=14，dispatches=5，adapter_turns=11，
  audit_log=42，task_events=317，artifacts=0，manual_handoffs=0。
- 回归口径（Rev3 更新）：灰度当步未重跑；Rev3 已补影子验证
  （`evidence/prod_wiring_grayscale_shadow.txt`）：DB 备份副本恢复进隔离 PG 核验通过，
  生产代码全套回归 261 passed/1 skipped EXIT=0，Stage2 矩阵 21 passed/4 failed
  （失败均为候选迁移 006/007 与 audit_outbox 在生产 005 代码缺失，见 r2 处置）。
  Stage4 305 passed 仍为引用基线（`evidence/stage4_regression.txt`）。
  R-1 并发 flake 本轮影子回归未复现。

## 3. 单 agent 灰度（§5 步 3，仅 Cue，真实任务非 marker）

证据：`evidence/prod_wiring_grayscale_step3.md`。执行窗口 2026-12-11 15:19:45–15:24:20 UTC。

- 限额：首批 1 个真实任务、并发 1、全程只派发 1 次无重试盲发；本轮限额已用满，未再派发。
  credits 派发前 total=1300（free=1000/refresh=300）→ 事后 total=1300，未见扣费读数变化
  （usage={}，扣费口径仍未文档化，与闭环报告口径一致）。
- 派发：正式 `POST /coordinator/plan`（required_agents=["cue"]）→ 201，status=planned，
  selected=["cue"]，problems=[]；其余 agent 均按既有规则 excluded（manual_handoff 非自动派发 /
  fake-* revoked / hark·today·xiaodou blocked），其他 agent 零派发。
  parent_task_id=`07234860d4474912b9714af85b5e43f4`，
  child_task_id=`da79d6435b034e3ebfcce1375c248e98`（agent_id=cue），
  provider_ref=`dTxmctzOmfzDs4dmjLqQ1N`，requester=`prod-wiring-step3-grayscale`。
  任务为非 marker 真实小任务（5 项 AMOS 运维巡检清单，工单号 AMOS-OPS-20261211-8c3a378f）。
- 终局：**parent succeeded，child succeeded**，completed_at 2026-12-11T15:24:17Z；
  Cue 产出 5 项清单且末尾单独一行注明工单号，与要求一致；evidence kind=manus_task。
- 恰好一次对账：child dispatches 1 条 completed、adapter_turns 1 条 delivered（provider_ref
  一致）、同 parent children=1；全局计数基线 tasks|dispatches|turns|delivered|succeeded
  `14|5|11|2|6` → 事后 `16|6|12|3|8`，增量 tasks+2/dispatches+1/turns+1/delivered+1/
  succeeded+2，与单次派发严格对应；provider 侧工单号 user_message×1 + assistant_message×1，
  同一绑定任务，无第二任务。
- unknown 实例（如实）：child 首轮 poll 时 provider 尚在运行，adapter 映射 `adapter_unknown`，
  worker 对非 marker unknown 停驱冻结（防盲重发设计），child 停在 unknown；未重派，
  经 provider 只读核验（task stopped、工单号恰 2 次）后走正式
  `POST /coordinator/run/{parent}`（unknown 只 poll/collect、dispatch 记录防重派）→ 200，
  约 4.5 分钟后人工触发 run 收口至 succeeded。
  **观察项**：非 marker 真实任务首轮 poll 未完成即落 unknown、worker 不自动续驱，
  生产常态接线前建议修 adapter poll 映射（running 不应映射 unknown）或 worker unknown 续驱，
  否则每个真实任务都要人工 coordinator/run 收尾。本轮未改此代码（不在授权内）。
- registry 终态读回：`GET /agents/cue` 200，healthy，revision=6 未变，
  submit/manual_handoff verified=true；`GET /health` 200 ok。
- 无重复注入/凭据操作：本轮未做任何凭据注入或密钥处理，管理员令牌仅在 VPS 本机脚本内
  读取使用，未读出/未打印。

## 4. 健康与异常

- 灰度窗口 2026-12-11 15:17–15:24 UTC；六容器健康、重启计数 0，备份后与派发后
  /health 均 200；无 401、无限流、无重复派发、无 registry 异常。
- 限流/计费异常：无（credits 1300 未变）。
- 观察项（非异常）：主机内存/Swap 占用偏高（used 1349/1967MB，Swap 706/2047MB，
  load 0.64/0.45/0.63 正常）；注册表含 5 条已 revoked fake-* 条目；
  §3 unknown 需人工 run 收尾（见上）。

## 5. 回滚判据与执行记录

- 触发判据（任一即停派发并回滚）：恰好一次对账失败 / registry 异常 / 限流计费异常 /
  回归或健康检查不通过。
- 本轮未触发：对账恰好一次成立、registry healthy rev6 不变、credits 未变、健康 200；
  未执行回滚。回滚点在位：DB 备份（§1，38094B）+ 6 个 .bak 补丁备份件。
- 钥匙处置：未轮换，未确认泄露，无凭据操作。

## 6. 边界与未验收项（不扩大声称）

- 本报告只声称 Cue 单账号灰度三步范围内的实测结果；L4（429 backoff/有效取消/SIGKILL 恢复）、
  L5/Gateway E2E、其他 agent、生产全面就绪/常态接线均未验收、未授权。
- DB 备份恢复演练仅在隔离影子副本完成（Rev3），生产未恢复；Stage2 矩阵 4 项候选功能
  测试在生产代码不适用（见 r2 处置）；CI 仍 UNVERIFIED；真实故障注入未声称。
- unknown 人工收尾观察项未修复（§3），常态接线前须另行授权修复 + 复审。
- 扩围/下一步须用户另行明确授权 + 独立任务书 + GPT 复审。

## 7. 证据与 manifest

- `evidence/MANIFEST_PROD_WIRING_GRAYSCALE.sha256`：9 条，含本报告、step12/step3 证据、
  引用的 stage4 回归原始输出、Rev3 新增回滚点/影子验证/游标链证据；
  `evidence/prod_wiring_grayscale_hashcheck.txt` 记录 `sha256sum -c` 全 OK + EXIT=0。
- `evidence/prod_wiring_grayscale_log_binding.txt`：各证据文件哈希与本轮 run
  （prod-wiring-grayscale-cue-20261211-r5）/基线 commit 绑定（含 manifest 自身哈希），
  防证据滞后循环。
- 原始证据文件：`evidence/prod_wiring_grayscale_step12.md`、
  `evidence/prod_wiring_grayscale_step3.md`、`evidence/stage4_regression.txt`（引用基线）、
  `evidence/prod_wiring_grayscale_rollback_point.txt`、
  `evidence/prod_wiring_grayscale_shadow.txt`、
  `evidence/prod_wiring_grayscale_cursor_chain.json`、
  `evidence/prod_wiring_grayscale_candidate_shadow.txt`、
  `evidence/prod_wiring_grayscale_candidate_005.txt`。
  凭据/原文密钥不入仓，.env 只记指纹。
- delivery-gate：本轮无代码变更，gate 的 source/test 槽位以本报告与 step3 证据文件声明
  （交付物本身），evidence 槽位为 step12 证据（含引用回归行 305 passed）；
  gate 输出 PASS 后才发指针（命令与结果见送审记录）。
