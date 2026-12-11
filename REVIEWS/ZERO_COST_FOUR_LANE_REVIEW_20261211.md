# 零费用正式通道四车道独立复审

日期：2026-12-11  
固定交付 commit：4b3fe0605118c93fd218be665ec0e6457cdc6485  
仓库：yspeng0366/amos-review-deliveries

审查对象：
- parallel/ZERO_COST_CONTRACT_REPORT.md（车道 A）
- parallel/ZERO_COST_RUNNER_REPORT.md（车道 B）
- parallel/ZERO_COST_RELIABILITY_REPORT.md（车道 C）
- parallel/ZERO_COST_OPS_REPORT.md（车道 D）
- 协议、Schema、校验器、runner 状态层、Rev5/P1 通道实现、演练脚本及证据输出

**Verdict：REVISE（合同设计与可靠性补强有实质进展；runner 状态层存在重复 UI 提交风险，当前不得部署接入或宣称可无人值守执行）。**

## 1. 总结

四车道方向与零费用任务书一致，且整体状态诚实标为 PARTIAL / E2E 未验收。平台原生 MCP / Work 事件已移出关键路径；没有生产改动、密钥注入、付费服务或真实 UI E2E 的虚假声明。

| 车道 | Verdict | 复审结论 |
|---|---|---|
| A：指针合同 | PASS（合同/校验器限定范围） | Schema、校验器、目录/状态合同和正反例已形成；仍有一处 claimed→pending 证明门缺失 |
| B：常驻 runner | REVISE | 原子心跳、SQLite 去重账本、串行锁有隔离测试；账本恢复规则可能在 UI 已提交后自动重发，且未部署/未接入 |
| C：通道可靠性 | PARTIAL / REVISE | 持久幂等、fencing、不可变 envelope id、anchor 和 schema 有实质修复；迁移并发警告未清 |
| D：运维与演练 | PASS（隔离模拟/文档范围） | 运维口径、故障分类、看板和 13 项模拟演练交付；不构成真实云电脑/UI/断网验收 |
| 总体 E2E | NOT ACCEPTED | 常驻 watcher 未部署、UI 提交未亲验、真实恢复未演练 |

本次读取了固定交付 SHA 的报告、源码、测试和日志；没有在独立运行环境重新执行四车道全部测试，也未独立重算所有 manifest 条目。测试数量与退出码均按交付证据引用，不写成独立复跑结果。

## 2. 车道 A：指针合同 — PASS（限定范围），保留一项修正

通过项：
- pointer.schema.json 采用严格字段集合；完整 40 位小写 SHA、任务身份、结果回链和状态字段均有约束。
- validate_pointer.py 补充 JSON Schema 无法表达的凭据排除、路径白名单、大小上限、状态迁移与去重决策。
- 15 项合同测试覆盖正反例、状态推进、重放、身份不变、凭据过滤及体积/路径约束；报告记载 15 tests OK。
- 协议区分指针层与 Rev5 信封层，并明确 Muse 回读验证后才可标 committed。

**A-1：claimed→pending 的“未提交证明”没有被实现。**

channel/validate_pointer.py 的 validate_transition() 对 claimed -> pending 只检查新指针的 last_error.code 不是 SUBMISSION_UNKNOWN。它没有要求显式、可审计的“从未点击发送/从未提交”证明；测试 test_claimed_back_to_pending_only_when_never_submitted 也只用 last_error=null 作为通过条件。

因此，任何 claimed 指针都能在没有证据的情况下退回 pending。若 UI 点击发送后、状态更新前崩溃，错误恢复可能把不确定提交状态当成“从未提交”。

要求：加入可审计的 submission phase/attempt evidence；只有明确的 not_submitted 证据可退回 pending；一旦进入提交中或结果未知，必须进入不可自动重发的 SUBMISSION_UNKNOWN。补充“点击发送前崩溃 / 点击发送后状态未落盘 / 响应丢失”三种故障测试。

## 3. 车道 B：常驻 runner — REVISE（部署阻塞）

通过项：
- runner_state.py 将 probe 状态映射为 idle/busy/login_required/degraded/offline，心跳采用 tmp + os.replace 原子写。
- SQLite WAL TaskLedger 按 (task_id, delivery_sha, review_round) 去重；SerialLock 使用 flock；隔离测试覆盖跨对象重启、锁持有者进程死亡、租约接管和旧 fencing 拒绝。
- 报告明确说明本轮没有把状态层部署到云电脑，也未亲验 UI 提交与 WAKE_TEST；此披露正确。

**B-1：过期 claim 自动接管不区分 UI 是否已提交，可能重复发送。**

TaskLedger.claim() 对任何过期的 state == claimed 直接 fencing+1 接管。该账本没有 submitted/submission outcome 字段，也没有与指针合同的 SUBMISSION_UNKNOWN 状态联动。

危险窗口：runner 已点击 ChatGPT 发送，随后在将状态更新为 submitted 前崩溃；租约过期后，新 runner 会自动接管并再次执行 UI 提交。这个行为与协议“提交结果不明不可自动重发”以及 OPS_RUNBOOK“已提交 UI 消息永不自动重发”冲突。

要求：把 claim 生命周期拆分为至少 claimed_not_submitted、submission_started/unknown、submitted、replied、done。租约过期只允许自动接管可证明未开始提交的 claim；提交开始后崩溃必须进入人工核对，不得自动点击第二次。提交动作与阶段落盘之间的原子性无法保证时，必须 fail closed。

**B-2：failed 任务不论错误是否可重试，都会被自动重新 claim。**

TaskLedger.finish(..., error=...) 只写入错误字符串；TaskLedger.claim() 对任何非 done、非有效 claimed 的既有行都会 fencing+1 并接管。它没有 retryable 字段、错误码策略、attempt 上限或退避。因此包括不可重试错误在内，都会在下一次扫描时被自动重试，和合同中仅 retryable 且 attempt<5 才能恢复的规则不一致。

要求：持久化标准化 error_code/retryable/attempt/next_retry_at；claim 必须按错误分类、attempt 上限和退避门禁执行。不可重试错误及 SUBMISSION_UNKNOWN 必须阻止自动接管。

**B-3：finish 未检查 lease_until。**

TaskLedger.finish() 的 UPDATE 条件检查 fencing 和 state='claimed'，但没有 lease_until > now。若租约已过期而新 owner 尚未接管，旧 runner 仍能成功 finish；这与通道 watcher 本轮已补的“租约过期即拒绝旧 owner transition”规则不一致。

要求：finish 原子校验租约仍有效；增加“过期但无人接管，旧 owner finish 必须失败”的测试。

**B-4：未接入、未部署是明确的当前边界。**

runner_state.py 目前只是隔离状态层，未接入云电脑 probe、指针发送脚本或 systemd watcher；没有真实 UI 超时/错误分类与重启/断网演练。因此 B 车道当前只能算组件原型，不是常驻 runner 可用。

## 4. 车道 C：自研通道可靠性 — PARTIAL / REVISE

通过项：
- DurableExecutor 将 SQLite effects 与幂等结果放在同一事务；补充多进程同 key、响应丢失后重放、同 key 异意图冲突和 fencing 正整数校验。exactly-once 边界限定在同事务执行端，外部系统仍要求原生幂等/事务适配，表述正确。
- watcher transition 增加 lease_until 校验；旧 owner 在租约过期后即使无人接管也不能迁移状态；fencing E2E 补测覆盖接管后旧 token 被拒。
- envelope id 加入唯一约束；同 id 异内容拒绝；anchor 使用专用 ref、fresh fetch、单调 seq、非快进重试和只含 anchor 文件的 plumbing commit。
- schema 增加时间戳时区、id/idem 字符集和 blockers 上限。
- PG Hub 集成证据为 23 passed；通道本身仍是 SQLite 单机实现，报告未外推 PG 通道能力。
- CI 有实现 SHA 766a598 的 run 48734004693 success 证据；workflow patch 因 token 缺 workflow scope 被拒，未谎称已修复。免费额度余量因 API 404 未能核实，也如实披露。

**C-1：SQLite ledger schema migration 存在并发启动竞态，且本轮测试输出已经暴露。**

channel/protocol.py 的 Channel.__init__() 先读取 PRAGMA table_info，若未见 env_id 就执行无条件 ALTER TABLE ledger ADD COLUMN env_id TEXT。两个首次启动的进程可能同时读到列不存在，随后第二个 ALTER 得到 sqlite3.OperationalError: duplicate column name: env_id。

evidence/zero_cost_p1_channel_tests.txt 的 38 passed 输出仍有 PytestUnhandledThreadExceptionWarning，堆栈正是多 watcher 测试中的 duplicate column name。这个 warning 不是可忽略的装饰性 warning，而是迁移竞态已发生的证据；当前测试虽然总体 EXIT=0，但不能称并发初始化完全干净。

要求：将迁移做成事务化/可重入的 schema migration，或在 ALTER 冲突后重新读取 schema 并仅在列确实缺失时继续；加入两个独立进程/连接同时从旧 schema 首次升级的测试。回归应无 unhandled thread exception warning。

**C-2：CI workflow patch 仍 BLOCKED。**

实现仓的 workflow 修复没有推送，原因是当前 token 缺 workflow scope。免费额度余量未知。将 workflow 修复保留为 BLOCKED，不得把这轮 CI 成功扩展到交付仓四车道 commit 或所有未来提交。

**C-3：PG 范围严格限定。**

23 项 PG 测试属于 AMOS Hub 实现仓隔离环境；channel/ 通道层没有 PostgreSQL 后端。因此 PG Hub PASS 不代表通道层支持 PG、多主机或生产部署。

## 5. 车道 D：运维与演练 — PASS（文档/隔离模拟范围）

通过项：
- 状态看板明确交付仓为审计真相、本地状态为可重建缓存，并将云电脑当前状态标成 offline / NOT YET VERIFIED。
- OPS_RUNBOOK 明确已提交 UI 消息不自动重发、提交不明人工核对、登录失效排队、GitHub 写冲突禁止强推。
- 架构图将 MCP/Work/Cue 标为 optional/future，不放关键路径；生产 Hub/VPS 接线保持未授权。
- 隔离模拟输出为 13 passed / 0 failed，覆盖 happy path、重复指针、模拟崩溃、登录失效、SHA mismatch 和有界 GitHub 重试。

限制：ops_drill_sim.py 是内存/临时文件模拟，不连接 GitHub、浏览器、ChatGPT UI 或真实 watcher；它不能证明真实故障恢复。报告对此已明确标注，故不因此否定模拟本身。

## 6. 修复顺序与下一轮验收门

**P0 — 先修 runner 防重复提交（阻塞部署）**
1. B-1 submission phase + unknown outcome fail-closed。
2. B-2 retryable/error_code/attempt/backoff 门禁。
3. B-3 finish 校验租约有效。
4. A-1 claimed→pending 必须有可审计的未提交证明。
5. 为 UI 提交前后每个崩溃窗口增加测试，确保“结果不明不自动重发”。

**P1 — 清理通道并发迁移**
6. C-1 schema migration 并发首次升级无竞态；清除 unhandled thread warning。
7. 对上述修复重跑 channel 全套测试并保存原始输出、manifest、固定 SHA。

**P2 — 才进入云电脑部署与真实演练**
8. 将 runner 状态层接入云电脑 probe/指针脚本并版本化；部署前先完成隔离测试和回滚方案。
9. 云电脑 profile 登录由用户本人初始化后，做静态检出、唯一 WAKE_TEST、结果回写、Muse 回读确认。
10. 做真实 watcher 重启/短暂断网恢复演练；完成前保持 E2E 未验收。

Cue 注入、生产接线仍按用户授权门处理；本复审不要求越过该边界。

## 7. 最终 Verdict

**REVISE。** 四车道在合同冻结、可靠性补强、运维文档和隔离模拟上取得实质进展；车道 A 的主体合同可接受，车道 D 的文档/模拟可接受，车道 C 多项修复有明确证据。但 runner 状态层的过期 claim 自动接管、无条件重试 failed、租约过期仍可 finish，以及合同 claimed→pending 缺少未提交证明，组合起来会破坏“已提交不重发”的关键安全性质。另有 schema migration 并发竞态已在测试 warning 中暴露。

在 B-1/B-2/B-3/A-1 修复并通过针对性故障测试前，**不得把 watcher/runner_state.py 接入真实云电脑 UI 发送路径**。现有交付仓轮询与回写历史仍可继续使用，但本轮四车道不能标为 runner-ready 或 E2E PASS。
