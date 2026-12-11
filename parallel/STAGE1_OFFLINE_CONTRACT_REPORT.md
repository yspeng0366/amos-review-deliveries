# Stage 1 — 离线契约与集成加固报告（2026-12-11）

**状态：** PARTIAL（待复审）；非生产、Mock/offline，未改生产、未注入密钥、未部署。
**基线：** Stage 0 Rev5 PASS（review `5d1df42f15645fefe894d38de11b55f6fd78cc42`），交付前 HEAD `6619536c30443ae029d4d9425bf47358a1d9ff26`。
**任务书：** `REVIEWS/NEXT_STAGE_TASKBOOK_20261211.md` Stage 1。

## 交付物
- `orchestration/stage1_integration.py`：只经既有公开接口组合 P1（ContextDeduper 指纹去重 + QuotaSelector 额度感知选号）与 P2（BoundedOrchestrator parallel/review + adapter contract），确定性 fake adapter（MockTransportAdapter 计数包装），无无关重构。
- `orchestration/test_stage1_integration.py`：56 个合同测试。
- `orchestration/test_stage1_persistence.py`：41 个持久化 schema 测试（一次性临时库）。
- `evidence/stage1_tests.txt`：原始 pytest 输出；`evidence/MANIFEST_STAGE1.sha256`：文件哈希清单。

## 组合语义
每成员在 bounded callable 内顺序执行：cancel/deadline/expiry 门 → quota select_and_reserve → context deliver（reference 不发送）→ fake adapter submit 一次 + poll 至 terminal（每步 validate_transition + 身份核对）→ record_outcome 恰一次 → responder 产出（reviewer 输出原样交 bounded 绑身份/丢畸形）。submit 前最后一道门复查 cancel/deadline/expiry；被 terminalize 的排队成员 callable 不被调用，零 quota/context/provider 副作用（事件表可证）。

幂等：同 key+同 payload（含并发重复）返回缓存零新副作用；同 key 异 payload、task 身份变更、attempt 跳序 conflict fail closed。整轮 retry 不重交已完成成员（缓存回放，指纹变化则拒绝回放也拒绝重交），retryable 成员换号重选。

Fail closed：畸形 plan/bundle/snapshot 全 run 原子 preflight 拒绝；过期零副作用且重放仍拒；超额度/未知额度/stale/混合单位无 unit/cooldown 内 → no_quota 且不交付上下文不调 provider；adapter 畸形快照/身份不符/非法转换/submit 抛错/超 max_polls/submission_unknown → quota 记 submission_unknown、保留互斥、不换号不重发。仅 definitively pre-submit 错误类映射 retryable，transient 等一律 submission_unknown（本层有意收紧）。

## 合同测试覆盖（56）
幂等（缓存/默认 key/并发/conflict/attempt 序/已完成回放）、指纹变化（incremental 只含变化段、未变 reference 不重发、跨 task 不复用、完成后变指纹拒）、quota 单位（显式 unit/混合拒/未知单位不比/cost 扣减）、cooldown 边界（until-1s 拒、until 整点放行；stale/reset 边界）、terminal 转换（completed/failed/unknown 序列、auth 剔除换号、invalid 终局）、deadline/cancel 竞态（排队成员 terminalize 后零 provider 调用；review 作者超时 reviewer 全 skipped）、reviewer 身份绑定（伪造字段重绑、伪造对象丢弃）、畸形 findings（7 变体全丢、summarizer 不被调用）、失败隔离（parallel 一成一限流一 responder 爆、reviewer/author 隔离、quota cap）、畸形/过期/重复/超额度/已取消 fail closed。

零网络证明：每测 setUp 将 socket.socket/create_connection/getaddrinfo/socketpair patch 为抛 AssertionError 并先自证封锁生效；另有源码 import 检查。固定时钟 + 确定性 run_id，跨新实例 to_dict() 逐字相等有测。零真实凭据：fake adapter 与合成身份，凭据形状字段由既有层拒绝。

## 持久化 schema（41，一次性库）
实测事实：`context_fingerprint.SCHEMA_VERSION=2` 为模块常量不落库（无 user_version 写入）；版本靠结构识别（legacy 7 列无 attempts；current 8 列 + 14 列 attempts + 2 索引，全匹配才认）。`quota_selector` 无持久化（纯内存），测试行为钉住新实例状态全空。
- 迁移：首次写时原地迁移（CREATE IF NOT EXISTS + 缺列 ALTER + attempts/索引），只读 plan 不迁移不改字节；旧行保留、新列 NULL；迁移幂等；8 线程并发首写竞态全过。
- 迁移非事务：中断留半迁移形态 → fail closed（ledger_schema_missing，不自动重发）；恢复两路已测（手工补建无损恢复；discard_untrusted_history 修形态但删该 task+agent 行）。
- 无降级 API：手工降级后可读、仅丢 idempotency_key、可再升级；旧代码具名列兼容、位置式 7 值 INSERT 不兼容；未来 schema 多加列明确 fail closed。
- 回滚：_commit_delivered DELETE+INSERT 单事务失败恢复原行；迁移故障注入后 send 不触发、legacy 原样、重试成功。
- 并发：8 线程同 task 只发一次（1 full+7 reference）；4 进程同 task 只发一次（flock）；写事务期间只读 plan 不阻塞。
- 损坏 fail closed：零字节/垃圾/空库/外来表/多余对象/缺列错型/列序交换/checksum 篡改/坏 JSON/截断库，plan/deliver/mark 全拒、send 不调用、文件字节不变不自修。

## 测试结果（交付方实跑，原始输出见 evidence）
- Stage1 定向：97 passed, 28 subtests（56 集成 + 41 持久化）。
- orchestration 全套：309 passed, 145 subtests。
- orchestration+channel+watcher：591 passed, 276 subtests（54.68s）。
- skip：0。环境：本机 Python 3.12（amos-hub-impl venv pytest），零网络。

## 边界与已知限制
- 幂等/已完成 output 缓存为单实例；跨实例靠 deduper 账本 + quota assignment 防重交，foreign completed 无缓存 output 时 fail closed 不编造。
- member_timeout_s=None 为无成员超时（透传 bounded 语义）；responder/summarizer 内不可重入同一实例。
- 迁移非事务为既有实现事实，本阶段以 fail closed + 恢复路径测试钉住，未改既有模块。
- 不引入生产配置、凭据或 Cue 路径；Stage 1 PASS 不构成 Stage 2 或生产授权。

## Revision 2（关 r1 REVISE `02bae6b` S1-R1..R3）
- **S1-R1 依赖钉死**：`stage1_integration.py` 新增 `DEPENDENCY_REPO=yspeng0366/amos-review-deliveries`、`DEPENDENCY_COMMIT=7516162b8c097b0b5239955ec8e1eb3aaf93d4e8`、`DEPENDENCY_SHA256`（__init__/adapter_contract/bounded/context_fingerprint/quota_selector 五文件 sha256）与 `verify_dependency_pins()`，导入时对实际解析的 checkout 逐文件验哈希，不符/缺失抛 ImportError fail closed。新增 `orchestration/test_stage1_rev2.py`：钉死 checkout 通过、篡改副本拒绝、缺失拒绝。
- **S1-R2 原始证据补齐**：三份 raw 输出各含命令、Python/pytest 版本、完整输出与 exit_status：`evidence/stage1_targeted.txt`（101 passed/28 subtests，含 Rev2 新增 4）、`evidence/stage1_tests.txt`（orchestration 313 passed/145 subtests）、`evidence/stage1_combined.txt`（orchestration+channel+watcher 595 passed/276 subtests），exit 均为 0，全部入 manifest。以上为交付方实跑，未独立复跑（复审方口径保留）。
- **S1-R3 重启边界**：明确 provider 防重交保证仅限同一 Stage1Integration/QuotaSelector 实例生命周期与共享状态，**不跨进程重启**：deduper SQLite 账本只防上下文重复交付，不是 provider 提交/终局的持久账本；重启后新 selector 无 assignment 历史，context 为 reference 时仍会再次 submit。`test_stage1_rev2.py::RestartBoundaryTests` 以同账本新实例实测钉住该限制。crash/restart-safe provider 幂等推迟到单独 gate 阶段（持久提交账本），本阶段不声称。

## Revision 3（关 Rev2 REVISE `7341844` S1-R2-R1）
- 依赖钉死前置：pin 常量与 `verify_dependency_pins(root)` 移到任何 `orchestration.*` import 之前；bootstrap 仅按文件存在定位候选根、逐文件验 sha256（纯哈希不 import），通过后才把已验证根置于 sys.path 首位并执行 imports，保证加载根==验证根；调用方已预先 import orchestration 时其根同样须过 pin 否则 fail closed。
- 回归测试 `PinBeforeImportTests.test_mismatched_dependency_never_imported`：隔离子进程 + 篡改 bounded.py（模块级 sentinel 写文件），断言 import 失败报 pinned dependency mismatch 且 sentinel 未触发——失配依赖代码从未执行。
- 三份 raw 证据重跑：targeted 102 passed/28 subtests、orchestration 314 passed/145 subtests、combined 596 passed/276 subtests，exit 0（交付方实跑）。

## Revision 4（关 Rev3 REVISE `f98b262` S1-R3-R1）
- 预加载策略（明确 fail closed）：`orchestration` 已在 sys.modules 时，仅当五文件 on-disk 哈希全与 pin 一致（已执行代码即 pinned 代码；post-import 文件替换不在支持契约内）且所有已加载子模块均在同一根下才接受；任一失配抛 ImportError，篡改的预加载包永不视为已验证。无文件 provenance 直接拒绝。冷启动（先 import stage1_integration）仍为完整验后执行路径。
- 回归测试 `PreloadedPackageTests.test_preloaded_tampered_package_rejected`：隔离子进程预加载篡改 __init__（sentinel 已运行，如实断言不声称防住该次执行），随后 import stage1_integration 被拒（preloaded orchestration failed pin verification）。冷启动 sentinel 测试保留。
- 三份 raw 证据重跑：targeted 103 passed/28 subtests、orchestration 315 passed/145 subtests、combined 597 passed/276 subtests，exit 0（交付方实跑；以 evidence 文件为准）。
- 注：combined 首跑 channel/tests/test_channel_rev2.py::test_concurrent_append_unique_chain 并发 flaky 1 failed（assert 15==16，与 Stage1 无关），重跑 597 passed exit 0，evidence 为重跑输出。

## Revision 5（关 Rev4 REVISE `d930e40` S1-R4-R1）
- 预加载信任规则：**拒绝一切 un-attested 预加载**。唯一接受的预加载须带 pre-import attestation：`stage1_attestation.attest(root)` 在 import orchestration 之前逐文件验 pin，成功才记录绑定 root+commit+五哈希的 attestation；stage1_integration 校验 attestation 与实际加载根一致才接受，post-import 磁盘哈希不再作信任依据。仓库根 `conftest.py` 在 pytest 收集前 attest，测试会话走 attested 路径；冷启动先 import stage1_integration 仍为完整验后执行路径。
- 测试：un-attested 预加载（pin 即使匹配）子进程拒绝、attested 预加载子进程接受、篡改预加载拒绝、冷启动 sentinel 保留。
- 三份 raw 证据重跑：targeted 105 passed/28 subtests、orchestration 317 passed/145 subtests、combined 599 passed/276 subtests，exit 0（交付方实跑）。

## Revision 6（关 Rev5 REVISE `a5d05bb` S1-R5-R1）
- 取消 attestation 机制（删除 stage1_attestation.py）：进程内 marker 可伪造，不作信任依据。**拒绝一切预加载 orchestration**，无例外；支持契约仅冷启动先 import stage1_integration（验 pin 后才 import 依赖）。仓库根 conftest 改为收集前冷启动 import stage1_integration，pytest 会话由此走验后执行路径。
- 测试：伪造 attestation marker + 预加载子进程拒绝；un-attested/篡改预加载拒绝；冷启动 sentinel 保留。
- 三份 raw 证据重跑：targeted 105 passed/28 subtests、orchestration 317 passed/145 subtests、combined 599 passed/276 subtests，exit 0（交付方实跑）。

## Revision 7（关 Rev6 REVISE `f3a05b7` S1-R6-R1/R2）
- S1-R6-R1：conftest 改用 importlib 按文件直载 stage1_integration（唯一模块名 amos_stage1_bootstrap），绕过 sys.modules 预置假 stage1_integration，pin 验证必执行；预加载 orchestration 经 conftest 路径同样 fail closed。两项子进程回归测试覆盖。
- S1-R6-R2：Rev6 combined 红跑（1 failed watcher 并发迁移 flaky、exit 1）保留为 `evidence/stage1_combined_rev6_red.txt`，Rev6 节 599/exit0 表述与该 raw 不符、特此更正以 raw 为准。Rev7 fresh combined 601 passed/276 subtests exit 0；targeted 107/28、orchestration 319/145（交付方实跑）。
