# 零费用四车道 Revision 2 — 关闭复审 REVISE（P0/P1）

日期：2026-12-11（Asia/Shanghai）
复审：`REVIEWS/ZERO_COST_FOUR_LANE_REVIEW_20261211.md`（d834a80，REVISE）
状态：**PARTIAL / 非生产未改生产**。P0（B-1/B-2/B-3/A-1）与 P1（C-1）已修复并隔离实测；
P2 云电脑部署与真实演练本轮未做（复审要求 P0/P1 后才进），E2E 未验收，不冒充 runner-ready。
边界：未改生产、未注入密钥、未部署真实 UI 发送路径、未付费。
实现提交（交付仓内源码即正本）：车道 B `081e7b4f0b602ea4c7fb2092cd7d48787a5c946a`、
车道 A `bf75710050411417be2dbdeaa837d0db918dd19b`、车道 C `fc2a3d8`（见 git log 全 SHA），
三分支合并入 master 后全套重跑。

## Revision 2 节：逐项关闭

### B-1 过期 claim 接管区分 UI 是否已提交（watcher/runner_state.py）
- 持久化 phase：claimed_not_submitted → submission_started → submitted → replied → done，
  另 submission_unknown / legacy_unknown；阶段落盘 API mark_submission_started（点击发送前，
  返回 False 不得点击）/ mark_submitted / mark_replied / mark_submission_unknown / renew_lease，
  全部原子校验 fencing + lease_until>now + 前置 phase。
- 租约过期只自动接管 claimed_not_submitted；submission_started 过期就地转
  failed/SUBMISSION_UNKNOWN（可审计）人工核对；submitted/replied 永不重 claim 重发；
  submission_started 期间 finish 报错强制归一 SUBMISSION_UNKNOWN。fail closed。

### B-2 failed 重试门禁
- 持久化 error_code/retryable/attempt/next_retry_at；分类表与合同 ERROR_CODES 对齐，
  未知码默认不可重试，SUBMISSION_UNKNOWN 强制不可重试（显式 retryable=True 也压不住）。
- 自动重试须全满足：提交前失败 + retryable + attempt<5 + 过退避（30s→60s→120s→240s，cap 900s）；
  提交后失败不自动接管；过期接管同受 attempt 上限。

### B-3 finish 校验 lease_until
- BEGIN IMMEDIATE 内原子校验 fencing + lease_until>now（等于到期也失败）；
  含「过期无人接管旧 owner finish 必须失败」测试。

### A-1 claimed→pending 未提交证明（channel/validate_pointer.py，合同 v1.1）
- 新增 submission:{phase, attempt_id, evidence:{kind, at, detail}} 严格字段集，
  attempt_id 必须 = run_id，kind 与 phase 一一对应；write-ahead 生命周期
  not_started（claim 时）→ started（点击前）→ submitted（UI 确认），phase 永不回退、
  证明永不删除/改写/换绑，禁止 not_started 直跳 submitted。
- claimed→pending 仅当显式 not_submitted 证明原样带入；仅 last_error=null 不再通过；
  缺证明/改证明/started/unknown 一律拒绝，唯一出口 failed+SUBMISSION_UNKNOWN（retryable=false）。
- v1.0 在途 claimed 无证明 fail closed 人工核对，不自动迁移。schema allOf 镜像，examples 同步。

### C-1 SQLite schema migration 并发竞态（channel/protocol.py）
- _migrate()：BEGIN IMMEDIATE + busy_timeout 串行化，事务内复查 table_info，
  对端已加列本端 no-op；建表/ALTER/回填（WHERE env_id IS NULL，自愈半迁移）/唯一索引同事务。
- busy_timeout 提前到 journal_mode=WAL 之前，WAL locked 做 30s 重试；初始化失败关连接。

### 崩溃窗口测试（新测试在旧代码上红）
- B：22 项新测试旧代码 22/22 红（failures=3, errors=19）；覆盖点击前可接管 /
  submission_started 后 unknown 不可接管 / submitted·replied 不可重发 / 响应丢失 unknown /
  B-2/B-3 门禁 / 旧库迁移并发升级。修复后 watcher 46 tests OK。
- A：19 tests 旧代码 10 failures（三故障例全红）；修复后 19 tests OK，
  CLI 冒烟 valid-claimed exit 0 / invalid-claimed-without-submission exit 1。
- C：4 项新测试旧代码 4/4 红（duplicate column name: env_id / WAL locked / 半迁移 NULL）；
  修复后连跑 3 轮全绿。

## 合并后全套实测（P1 要求）
命令：`pytest channel/tests/ channel/test_validate_pointer.py watcher/tests/ -v
-W error::pytest.PytestUnhandledThreadExceptionWarning`
结果：**107 passed，EXIT=0，零 unhandled thread warning**（原 P1 channel 38 passed + 1 warning）。
原始输出：`evidence/zero_cost_rev2_full_tests.txt`；各车道原始输出：
`evidence/zero_cost_rev2_a_tests.txt`、`evidence/zero_cost_rev2_b_tests.txt`、
`evidence/zero_cost_rev2_c_tests.txt`。Manifest：`evidence/MANIFEST_ZERO_COST_REV2.sha256`。

## 残留边界（未做）
- B-4/P2：runner 未接入云电脑 probe/UI 发送路径，未部署；mark_submission_started
  「先落盘后点击」靠调用方纪律，本层保证落盘失败返回 False；submitted 后崩溃续等回复
  无 API，fail closed 人工处理。真实重启/断网演练未做，E2E NOT ACCEPTED 不变。
- C-2 CI workflow patch 仍 BLOCKED（token 缺 workflow scope）；C-3 PG 范围限定不变。
- Cue 注入、生产接线仍等用户授权。

## Revision 3 节：关闭 Rev2 复审新开 A-2/B-4/B-5（031c15c）

B-3/C-1 已 PASS 未动。P2 未部署、未接真实 UI 发送、E2E NOT ACCEPTED 不变。

### A-2 submitted 历史禁止 failed→pending（channel/validate_pointer.py + schema）
- `failed -> pending` 仅允许 not_started proof 原样保留（或从未 claim）；submitted/
  started/unknown/无证明一律拒绝，whatever retryable claims；提交后回写失败走人工恢复。
- pending（attempt>=1）phase 只许 not_started，submitted 历史坐 pending 即 invalid；
  schema pending phase enum 同步收为 const not_started；新增 invalid example
  `channel/examples/invalid-pending-submitted-history.json`。
- `decide_action` 纵深防御：pending 带非 not_started phase 返回 SKIP_SUBMITTED_HISTORY，
  永不 EXECUTE。合法边保留：not_started+retryable failed→pending→claimed 新 run 仍通。

### B-4 finish 成功仅 replied→done（watcher/runner_state.py）
- 成功 finish 在 claimed_not_submitted/submission_started/submitted 返回 False 且状态不变；
  成功 UPDATE 条件含 fencing+state='claimed'+phase='replied'+lease_until>now 原子校验。
- 旧测试三处编码旧旁路（claimed 直 finish done）已改为先 drive_to_replied，断言不降。

### B-5 retryable=True 不得放宽分类（watcher/runner_state.py）
- 分类表为上限：retry = taxonomy AND (显式值，缺省 True)；显式 False 可收紧，
  True 不能把 SHA_MISMATCH/RESULT_MISMATCH/未知码改可重试；SUBMISSION_UNKNOWN 仍强制不可重试。

### 旁路回归（新测试旧代码红）
- 新增 12 项（channel/test_validate_pointer_rev3.py 4 + watcher/tests/test_runner_state_rev3.py 8）：
  Rev2 代码上 9 failed / 3 passed（3 项为合法边守卫），证据
  `evidence/zero_cost_rev3_red_on_rev2.txt` EXIT=1。
- 合并全套：`pytest channel/tests/ channel/test_validate_pointer.py
  channel/test_validate_pointer_rev3.py watcher/tests/ -v
  -W error::pytest.PytestUnhandledThreadExceptionWarning`
  结果 **119 passed，EXIT=0**（Rev2 107 + 新 12），证据
  `evidence/zero_cost_rev3_full_tests.txt`。Manifest：
  `evidence/MANIFEST_ZERO_COST_REV3.sha256`。

## Revision 4 节：关闭 Rev3 复审 A-3（9b3b321）

B-4/B-5 已 PASS 未动，B-3/C-1 沿用 PASS。P2 未部署、未接真实 UI 发送、
E2E NOT ACCEPTED 不变；未改生产、未注入密钥。

### A-3 decide_action 独立 fail closed（channel/validate_pointer.py）
- 此前 decide_action 只跳过 phase 存在且非 not_started 的 pending；attempt>=1
  但 submission 缺失/非 dict/缺字段/attempt_id 错绑/evidence.kind 错误/
  时间戳无效时，单独调用仍可能 EXECUTE，与其纵深防御声明不符。
- 修复：attempt==0 仅当 submission 为 null 才 EXECUTE；attempt>=1 必须通过
  `_has_not_submitted_proof`（完整结构、phase=not_started、attempt_id=run_id、
  evidence.kind=claim_checkpoint、时间戳有效、detail 合法），否则
  `SKIP_INVALID_OR_UNPROVEN`；started/submitted/unknown 历史保留 distinct
  `SKIP_SUBMITTED_HISTORY`；attempt 畸形（非 int/bool/负数/>MAX_ATTEMPT/缺失）
  与非 dict pointer、缺 dedup 键一律 fail closed，不抛异常退化为 EXECUTE。
- 合法边保留：attempt=0 初始 pending、attempt>=1 完整 not_started proof 均 EXECUTE。

### 直接负例（新测试旧代码红）
- 新增 channel/test_validate_pointer_rev4.py 18 项（29 subtests）：覆盖复审
  要求的 submission 缺失/非 dict/缺字段、attempt_id 不匹配、evidence.kind
  错误、时间戳无效，外加 evidence 缺字段/非 dict、detail 无效、extra field、
  run_id 缺失、attempt=0 带 submission、attempt 畸形 8 值+缺失、逐组件删除
  永不 EXECUTE。
- Rev3 代码上：35 failed（含 subtests）/ 9 passed，EXIT=1，证据
  `evidence/zero_cost_rev4_red_on_rev3.txt`。
- 合并全套：`pytest channel/tests/ channel/test_validate_pointer.py
  channel/test_validate_pointer_rev3.py channel/test_validate_pointer_rev4.py
  watcher/tests/ -v -W error::pytest.PytestUnhandledThreadExceptionWarning`
  结果 **137 passed，29 subtests passed，EXIT=0**（Rev3 119 + 新 18），证据
  `evidence/zero_cost_rev4_full_tests.txt`。Manifest：
  `evidence/MANIFEST_ZERO_COST_REV4.sha256`。
