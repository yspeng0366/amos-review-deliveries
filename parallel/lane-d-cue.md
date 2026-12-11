# 泳道D Cue 准备：R10.3 Fix3 复审准备 + Adapter 验证 + 注入脚本审计（2026-12-11）

状态：未注入 Key、未调用真实 Manus、未改生产。Cue 仍 unverified，L1 FAILED、L2–L5 UNVERIFIED。

## 注入脚本审计（VPS 只读取回，/root，700）
- `amos-cue-inject.sh` 170 行 sha256 a6a85010…ca39d；`amos-cue-verify.py` 530 行 sha256 57a75488…aa2c41。bash -n / py_compile 通过，脚本内无硬编码 Key。
- inject：隐藏读入、Key 只走 stdin（不进 argv/env/历史/日志/临时文件）、.env 类型/owner/mode/符号链接检查、O_NOFOLLOW 防 TOCTOU、原子替换 600+fsync、重复定义拒绝、备份 600、只重建 api+worker、健康 60s、verify exit3 自动回滚 / exit4,5 保留配置待恢复、--rollback 路径齐。
- verify：状态机 intent→provisional→submitting→planned→done|failed 原子持久化+flock；marker 先落盘再翻 PROVISIONAL；submitting 不确定一律 outcome_unknown 永不自动重 POST；definitive reject 白名单（401/403/422/201-blocked）；验收须 DB 证据（恰 1 delivered turn + 1 completed dispatch + 结果 marker）；终局失败 revert 注册表并回读，revert 失败明示不假报。
- 命名差异：脚本头注释标 R3，与台账「R10.3 Fix3」口径不一致，复审时以 sha256 锁定版本为准，建议统一标注。

## Adapter 验证（本地假传输）
- 实现仓 HEAD c985a1d，`tests/test_manus_adapter.py + test_adapters.py` **50 passed**（5.27s）。覆盖 BaseAdapter 全接口与错误映射；真实 Manus 未调用。

## 复审准备清单（给 ChatGPT）
1. 锁定两脚本 sha256（上）复审，重点：Key 通道、原子替换、回滚分级、outcome_unknown 不重派、DB 恰好一次证据。
2. 复审 PASS + 用户批准后，用户本人 VPS 注入（新 Key 名 amos-vps，与连接器分开）。
3. L1 绑定→L2 派发→L3 回收→L4 异常（错 Key/429/取消/SIGKILL）→L5 三次 E2E，口径见 cue-adapter.md。
- 当前阻塞：脚本独立复审未过、生产注入未授权。今日到「一键注入就绪」为止。

## Revision 1 补交（2026-12-11，REVISE 证据链修复）
- 脚本原文入仓：`lane-d/amos-cue-inject.sh`（170 行，sha256 a6a850105f8607e7bee98eae2f893e548e71509fe084095be3e0ed87328ca39d）、`lane-d/amos-cue-verify.py`（530 行，sha256 57a754889dfbdec45e5920ebd47eef7acb466e57083c6e364d6e3c7b89aa2c41），VPS 只读取回，与上文锁定哈希一致。
- 入仓前扫描：无硬编码 Key（仅变量插值写 MANUS_API_KEY=），bash -n / py_compile 通过。
- Adapter 源码 `impl-snapshot/app/adapters/`（5 文件）与 50 测源码 `impl-snapshot/tests/test_manus_adapter.py + test_adapters.py` 已在仓，与实现仓 HEAD 22b88eb 逐字节一致（cmp 验证）。
- 原始输出 `evidence/lane_d_adapter_tests.txt`：Python 3.12.3 / pytest 9.2.0，50 passed 重跑。
- 清单 `lane-d/MANIFEST_LANE_D_REV1.sha256`。
- 状态不变：未注入 Key、未调用真实 Manus、未改生产；脚本独立复审+生产注入授权仍为阻塞。

## Revision 2（2026-12-11，Rev1 REVISE 三阻塞修复）
- **D-REV1-1 provisional verified**：provisional/configured 改 `submit.verified=false`（机器可读）；`set_registry` 硬守卫：verified=true 只许 final healthy、healthy 只许 verified=true，调用方纪律不再是唯一防线。回归测试断言全流程每个中间注册表快照 verified 恒 false、仅最后 (healthy,true)。
- **D-REV1-3 注册表非原子**：Hub 无原子操作，改安全顺序——降级/provisional 先 PUT verified=false 再 POST status；升级先 POST status、verified=true 最后写（commit point），PUT 失败自动补偿 status 回原值。任一请求失败中间态恒 verified=false，rerun 幂等重断言恢复（verified_ready resume）。逐请求失败注入测试覆盖。
- **D-REV1-2 脚本行为测试**：新增 `lane-d/tests/test_lane_d_verify.py` + `test_lane_d_inject.py` 共 **28 passed**（原始输出 `evidence/lane_d_rev2_script_tests.txt`）。verify：内存假 Hub+失败注入（provisional/promotion/revert 各步失败、outcome_unknown/malformed 永不重 POST、planned/verified_ready 恢复、终局失败 revert、DB 证据失败阻断升级、状态原子落盘 600+崩溃保旧、非法 child id 不进 subprocess、Key 不进日志）。inject：临时目录+stub docker/curl/sleep/date/verify（Key 只走 stdin、不进子进程 argv/env/日志、symlink/重复定义/弱 Key 拒绝、备份碰撞不覆盖、compose/健康超时/verify exit3 回滚、exit4/5 保配置、--rollback+symlink 源拒绝、不可写目录 replace 前失败保原件）。
- inject 为隔离测试参数化路径/owner（环境变量，默认即生产路径 /opt/amos、root、127.0.0.1:8080，生产调用不得设置）；备份同秒碰撞改唯一后缀不覆盖；writer mkstemp 失败归入 exit11 原件不变。两脚本头标统一 R10.3 Fix3 Rev2。
- Adapter 50 passed 重跑（`evidence/lane_d_rev2_adapter_tests.txt`），快照与实现仓 cmp 一致。清单 `lane-d/MANIFEST_LANE_D_REV2.sha256`。
- 状态不变：未注入 Key、未调用真实 Manus、未改生产；Cue unverified、L1 FAILED、L2–L5 UNVERIFIED。脚本复审 PASS + 用户单独授权前不注入。

## Revision 3（2026-12-11，Rev2 REVISE D1/D2/D3 修复）
- **D1 响应丢失模糊失败恢复**：`set_registry` 改观察态对账循环——每次 mutation 结果模糊（传输丢失/408/429/5xx，服务器可能已提交）后必先 GET 回读，以服务器实际状态决定下一步，绝不凭传输结果推断提交与否、绝不盲目补偿。消费者不变量明示：分发只认 `submit.verified` 标志；`(healthy,false)` 是明确允许的过渡态；`(非healthy,true)` 永不可观察（降级先清 verified、升级 verified 最后写、陈旧 verified 先清再重建）。确定性拒绝（4xx）先对账回安全态（verified=false+原 status）再报错；对账轮次耗尽/回读丢失抛 Uncertain 且保留可恢复 phase（intent/provisional/verified_ready 不再被打成 outcome_unknown），rerun 从观察态续跑。
- **D2 退出码原样传递**：inject 保留 verifier 精确退出码 4（waiting）/5（outcome_unknown）及其他非 3 码，配置保留；3=确定性失败回滚；**6=回滚/恢复失败**（含 registry revert 失败、--rollback compose 失败），与确定性失败明确区分。
- **D3 测试矩阵**：假 Hub 新增 apply-then-response-loss 注入（`apply_uncertain`/`apply_500`：先提交+快照、再丢响应/回 500），覆盖 promotion 两请求、provisional 两请求、downgrade/revert 两请求、持续模糊耗尽保 phase+rerun 恢复、对账回读丢失+rerun 零重复 mutation、确定性 422 对账安全态、陈旧 verified 清除顺序；全部断言 observer 不变量。inject 新增退出码 4/5/2/7 精确传递、回滚失败 exit6、revert 失败 exit6 测试。脚本测试共 **46 passed**（`evidence/lane_d_rev3_script_tests.txt`），Adapter 50 passed 重跑（`evidence/lane_d_rev3_adapter_tests.txt`）。新测试在 Rev2 代码上应红：apply_uncertain promotion PUT 会走旧补偿路径产生 (configured,true)，exit4/5 旧断言即 3。
- 脚本 sha256：inject `5d2253140cf5d84c88119332aa6c3d14e51146a8418b5f0f34d8ea778a271043`、verify `1ca2a827a25eb98e0816dea4045fe1ff815934e115109bdc296d7145d70de9c4`；清单 `lane-d/MANIFEST_LANE_D_REV3.sha256`（源码+测试+原始输出逐字节）。
- 状态不变（诚实标注）：未注入 Key、未调用真实 Manus、未改生产，非生产隔离证据；Cue unverified、L1 FAILED、L2–L5 UNVERIFIED；CI BLOCKED、PG PARTIAL 与本泳道无关照实保留。脚本复审 PASS + 用户单独授权前不注入。
- 实现 SHA 说明：两脚本正本即交付仓 `lane-d/`（非实现仓代码）；Adapter 快照与实现仓逐字节 cmp 一致，Adapter 源码最后变更实现 SHA `974f6c3914291ec1d4635af7ea33b2addf7cf211`。

## Revision 4（2026-12-11，Rev3 REVISE D-REV3-1 修复）
- **Hub 原子 CAS 注册表接口**（实现 `1d2a6ea318e885b80c12589ebe2d2a69dcfb822a`）：`POST /agents/{id}/transition`，body 带 `expected_revision`+`expected_status`+目标 `status`+`capabilities`；服务端单事务条件 UPDATE（agent_id+revision+status，revoked 除外）+capability 替换+审计，冲突回 **409 registry_conflict** 带当前 revision/status 供客户端回读对账。`submit.verified=true` 且 status≠healthy 服务端直接拒绝。
- **旧写入路径同守不变量**：`set_status` 离开 healthy 同事务清 submit.verified；`PUT capabilities` 非 healthy 拒绝 verified=true。并发第二写入者无论走哪条路都不能留下（非healthy,true）。
- **verifier 改单次 CAS**：`set_registry` 每轮 GET 后一次 transition 直达目标态（无读后写窗口、无中间态）；409 回读对账，模糊结果（传输丢失/408/429/5xx）仍按 Rev3 观察态对账。verify sha256 `c8e347eb2ff2fd26a6243df87617549e91bdf9cf416dc4c0d3e216bcad8b879c`，inject 不变 `5d2253140cf5d84c88119332aa6c3d14e51146a8418b5f0f34d8ea778a271043`。
- **双进程并发测试** `impl-snapshot/tests/test_lane_d_rev4_cas.py` **4 passed**（`evidence/lane_d_rev4_cas_tests.txt`）：两独立进程同 expected_revision 竞争 promotion vs downgrade，恰一 WIN 一 CONFLICT、revision 只 bump 一次、不变量成立；第二写入者在读与 CAS 间降级→409 不覆盖；旧路径不变量。脚本测试 **47 passed**（`evidence/lane_d_rev4_script_tests.txt`，含 CAS 冲突对账新测）。清单 `lane-d/MANIFEST_LANE_D_REV4.sha256`。
- 状态不变（诚实标注）：未注入 Key、未调用真实 Manus、未改生产；Cue unverified、L1 FAILED、L2–L5 UNVERIFIED；CI/PG 状态以泳道B为准。复审 PASS + 用户单独授权前不注入。

## Revision 5（2026-12-11，Rev4 REVISE D-REV4-1 修复）
- **所有 registry 写入口统一 CAS/行锁 claim**（实现 `8598f9e374211752f900eb18a5a3aa2bef2f447a`）：`update_agent`/`set_status`/`replace_capabilities`/`disable_agent`/`revoke_agent` 与 transition 共用 `_claim()`——单条条件 UPDATE 原子 bump revision 并持行写锁（PG 行锁/SQLite 写锁）至事务提交，session 先 expire 杜绝 stale ORM 快照写回。带 `expected_revision` 的 stale writer 匹配 0 行→`RegistryConflict`（API 409 带 current_revision/status）；不带 revision 的旧客户端由服务端原子 claim 后在 fresh 状态上串行更新（不静默降级为无锁写）。API：PATCH/status body 与 PUT capabilities query 均接受 `expected_revision`。capability 不变量改在 claim 后按 fresh status 校验。
- **legacy-vs-CAS 双进程交错测试** `impl-snapshot/tests/test_lane_d_rev5_registry_cas.py`：进程 A 先读旧 revision 并暂停→进程 B CAS commit→A 以 stale expected_revision 走 legacy `set_status` 必须 CONFLICT 不覆盖；断言 status/capability/revision（只 bump 一次）/审计一致。SQLite **7 passed, 1 skipped**（含 Rev4 4 测，`evidence/lane_d_rev5_sqlite_tests.txt`）；**PostgreSQL 16 同测试 1 passed**（pg_guard 临时库，`evidence/lane_d_rev5_pg16_tests.txt`）。五种 legacy writer stale revision 全冲突另有单测。
- 已知既有冲突（如实）：`test_m1_fixes`/`test_m1_round3` 两测期望「unverified+verified=true 带证据可接受」，与 Rev4 起 submit 不变量冲突，Rev5 未弱化不变量。
- 清单 `lane-d/MANIFEST_LANE_D_REV5.sha256`。状态不变：未注入 Key、未调用真实 Manus、未改生产；Cue unverified、L1 FAILED、L2–L5 UNVERIFIED。复审 PASS + 用户单独授权前不注入。

## Revision 6（2026-12-11，Rev5 REVISE D-R5-1 修复）
- **D-R5-1 真 legacy 交错测试**（实现 `5beb3a98a4d83513a487ad0d2933bfd4dcbf27ae`，仅新增测试、无源码改动）：`impl-snapshot/tests/test_lane_d_rev6_legacy_interleave.py`。进程 A 读并持有旧 ORM 快照（unverified、submit.verified=false、旧 revision）暂停→进程 B CAS transition 提交 healthy/verified=true→A 以**无 expected_revision** 的 legacy `set_status("degraded")` 恢复。断言文档化 no-revision 策略：原子 claim 串行到 fresh 状态写成功（非 stale 快照覆盖）、离开 healthy 同事务清 verified、revision 恰 rev+2（每提交写者 bump 一次）、审计恰 3 条且动作集合恰 {agent.register, agent.transition, agent.status.degraded} 各一次（审计 id 为随机 UUID，按动作集合精确断言非只打印计数）。
- **证据**：SQLite **4 passed**（Rev6 真 legacy + Rev5 stale-revision 双进程冲突 + 五 writer stale 冲突 + sequential no-revision，`evidence/lane_d_rev6_sqlite_tests.txt`，Python 3.12.3/pytest 9.2.0）；**PostgreSQL 16 2 passed**（Rev6 真 legacy + Rev5 stale 双进程，pg_guard 临时库，`evidence/lane_d_rev6_pg16_tests.txt`）。stale-`expected_revision` 冲突测试保留为独立用例未删。
- 清单 `lane-d/MANIFEST_LANE_D_REV6.sha256`。状态不变（诚实标注）：未注入 Key、未调用真实 Manus、未改生产，非生产隔离证据；Cue unverified、L1 FAILED、L2–L5 UNVERIFIED；CI/PG 全局状态以泳道B/H 为准，本交付不宣称 CI PASS。复审 PASS + 用户单独授权前不注入。
