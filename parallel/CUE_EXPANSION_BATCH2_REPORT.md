# AMOS Cue 扩围第二批执行报告（4 个真实只读任务，串行）

- 日期：2026-12-12 CST（执行窗口 2026-12-12T00:29:59+08:00 起，批后 2026-12-12T00:38:43+08:00）。
- 授权：用户 2026-12-11 23:52 继续推进、23:55 同意两仓操作；方案 `parallel/CUE_EXPANSION_BATCH2_PLAN.md` 全文执行。
- 交付基线：交付仓 master `ab31e0dba48b7767033b650ab70f64cc96c6bc1f`（含 R2 PASS review `1a56d42` 与 inbox 回写）。
- 前置门：unknown 续驱修复 R2 复审 PASS（review `1a56d42`）。**修复代码未部署生产**（候选写路径与生产 Alembic 005 不兼容）；本批以生产现行代码派发，人工 `coordinator/run` 收口如实记录（见下），不声称零人工收口，整体仍 PARTIAL（常态接线待修复部署+迁移决策）。
- 边界：仅 Cue 单账号；其他 agent 零派发（plan selected=["cue"]）；不重复注入、不部署候选、不改 schema（alembic 全程 005）；4 个任务均为只读文本产出。
- 状态口径：4/4 succeeded、三路对账全过、零停步触发；每任务均落 unknown 后经 1 次正式 `POST /coordinator/run/{parent}` 人工续驱收口（生产现行 worker 停驱行为，与首批一致），未盲重派、未新建 plan 重发同一工单。

**r1 处置（Rev2 新增）**：r1 delivery `5b22c0114f4485b2d638cb629b7edd9ff5bf2a63` verdict REVISE
（review `7ca216fff2bb2fbc15a355f7a5f0a37ce28cfb01`，inbox 回写 `c13defc2a3b7401a7f85d32059edc0abaf65d798` 为 Rev2 基线）。
逐项接受并更正：①方案 §6「零人工 run」成功标准本批**未满足**——4/4 succeeded 与恰好一次三路对账
成立，但批次验收不通过，状态 PARTIAL；不据此批准第三批、不增加并发、不宣称 unknown 自动续驱已验证；
扩围停在当前规模，先部署与生产 schema 兼容的自动续驱修复（连同 006-008 迁移决策）再以新固定 SHA
提交不依赖人工 run 的验证证据。②观察间隔按事件时间更正（见 §3，不再用统一概数）。
③确认人身份澄清（见 §1）。④监控失效列为后续批次明确停步条件（见 §4）。
本 Rev2 仅改报告与 manifest/hashcheck，未再派发、未写生产、未碰凭据；不把本批改记为零人工收口。
请求按此有界范围裁决。

## 1. 派发前冻结备份与基线

- 新 DB 冻结备份：`/root/amos-backups/amos-db-cue-batch2-20261211T163006Z.dump`，41588 bytes，mode 0o600，
  sha256=`54a4ea5c4a57c5a564eb26162ddef30e37e76b283452b5652afaf4e2ffdcfbcb`，`pg_restore --list` exit 0，
  ;     TOC Entries: 45，TABLE DATA 11 条。备份后计数与备份前一致。
- 基线（2026-12-11T16:30:02.456460+00:00）：health [200, 'ok']、ready [200, 'ready']；
  Cue healthy/revision 6/adapter rest，
  capabilities DB ['manual_handoff|t', 'submit|t']；registry ['healthy|1', 'revoked|5', 'unverified|9']；
  DB 计数 {'tasks': 16, 'dispatches': 6, 'turns': 12, 'delivered': 3, 'succeeded': 8, 'unknown': 0, 'in_flight': 0, 'alembic': '005'}；tasks_by_status ['approval_required|1', 'cancelled|5', 'planned|2', 'succeeded|8']；
  六容器 restart_count 全 0；Manus credits total=1300
  (free=1000, refresh=300)。
- 每任务派发前 contemporaneous 确认记录见 `evidence/cue_expansion_batch2_confirmations.md`
  （确认人/时间/工单号/摘要，派发前落笔，非事后补造）。确认主体澄清（r1 处置）：
  记录者为执行本批的 MM 子代理 operator，依据用户 2026-12-11 23:52「继续推进」与 23:55 两仓操作同意
  两项批次级授权，在每任务派发前逐项核对工单号/摘要/限额后落笔；这不是用户逐任务点击确认，
  不声称独立人工逐任务确认控制已满足——该控制的实际形态为「用户批次授权 + operator 逐任务同期记录」，
  接受范围据此限定。

## 2. 四任务结果与三路对账（串行，前一终局+对账全过才派下一）

| 任务 | 工单号 | parent | child | provider_ref | 终局 | 三路对账 | credits | 人工 run |
|---|---|---|---|---|---|---|---|---|
| 1 日志脱敏巡检清单 | `AMOS-OPS-20261212-b897c93c` | `588a9295908b48c999efd93ab2330512` | `3debd004a6914e8884dd1d5824a7a036` | `dTxmctzOmfzDs4dmjLqQ1N` | parent/child succeeded | DB dispatch1 completed/turn1 delivered/children1; delta {'tasks': 2, 'dispatches': 1, 'turns': 1, 'delivered': 1, 'succeeded': 2, 'unknown': 0, 'in_flight': 0}; provider user1+assistant1 (pages 13, events 622, task stopped) | 1300->1300 | 1 |
| 2 备份恢复演练步骤 | `AMOS-OPS-20261212-a5c91043` | `9b4909d050f14af493d2d59aef0c16a7` | `385822dc3cb142d4a15f7e8333bd5181` | `dTxmctzOmfzDs4dmjLqQ1N` | parent/child succeeded | DB dispatch1 completed/turn1 delivered/children1; delta {'tasks': 2, 'dispatches': 1, 'turns': 1, 'delivered': 1, 'succeeded': 2, 'unknown': 0, 'in_flight': 0}; provider user1+assistant1 (pages 13, events 626, task stopped) | 1300->1300 | 1 |
| 3 Registry 条目分类说明 | `AMOS-OPS-20261212-f6bebf3b` | `9e2a1acaf5054dc1be30021450a31e4c` | `7855245223194d8dbe573278b6d01761` | `dTxmctzOmfzDs4dmjLqQ1N` | parent/child succeeded | DB dispatch1 completed/turn1 delivered/children1; delta {'tasks': 2, 'dispatches': 1, 'turns': 1, 'delivered': 1, 'succeeded': 2, 'unknown': 0, 'in_flight': 0}; provider user1+assistant1 (pages 13, events 630, task stopped) | 1300->1300 | 1 |
| 4 扩围风险登记表 | `AMOS-OPS-20261212-7988f0c2` | `5dfe7981c8c4489e81c5189190ed2f28` | `cff2145d1d874e13b3a297d0b83c9e9c` | `dTxmctzOmfzDs4dmjLqQ1N` | parent/child succeeded | DB dispatch1 completed/turn1 delivered/children1; delta {'tasks': 2, 'dispatches': 1, 'turns': 1, 'delivered': 1, 'succeeded': 2, 'unknown': 0, 'in_flight': 0}; provider user1+assistant1 (pages 13, events 634, task stopped) | 1300->1300 | 1 |

对账口径（方案 §4）：DB 路 child dispatches 恰1 completed、adapter_turns 恰1 delivered、
provider_ref 三处一致、同 parent children=1；全局增量路每任务严格
tasks+2/dispatches+1/turns+1/delivered+1/succeeded+2/unknown+0/in_flight+0；
provider 路全分页扫描工单号恰 user_message×1 + assistant_message×1。
四任务逐项满足（reconciliation_problems 均为空，原始台账
`evidence/cue_expansion_batch2_ledger.json`）。

事件链与确认时点：
- task1 `AMOS-OPS-20261212-b897c93c` confirm 2026-12-12T00:30:10+08:00; plan http 201 selected=['cue']; unknown_first_seen 2026-12-12T00:30:17+08:00 (adapter_unknown event); manual_run ['2026-12-12T00:31:12+08:00']; events: created -> enqueued -> lease_acquired -> queued -> submitted -> dispatched -> running -> polled -> adapter_unknown -> lease_released -> lease_acquired -> polled -> adapter_succeeded -> result_collected -> result_applied -> lease_released
  result excerpt: 1. API/HTTP 访问日志不得记录 `Authorization`、Cookie 或含令牌的查询参数，写入前删除凭据头并移除敏感查询参数。 / 2. PostgreSQL/Redis 日志不得出现连接串密码、认证口令或完整绑定参数值，保留非敏感主机与错误类型并将凭据和参数替换为 `[REDACTED]`。 / 3. Silo/S3 日志不得包含 Access Key、Secret Key、会话令牌或预签名 URL 签名，统一隐藏凭据字段并删除 URL 中的签名查询串。 / 4. SSH/系统认证日志不得包含密码、私钥内容或一次性验证码，凭据完全替换为 `[REDACTED]`，必要时将 IPv4 地
- task2 `AMOS-OPS-20261212-a5c91043` confirm 2026-12-12T00:31:54+08:00; plan http 201 selected=['cue']; unknown_first_seen 2026-12-12T00:31:58+08:00; manual_run ['2026-12-12T00:33:32+08:00']; events: created -> enqueued -> lease_acquired -> queued -> submitted -> dispatched -> running -> polled -> adapter_unknown -> lease_released -> lease_acquired -> polled -> adapter_succeeded -> result_collected -> result_applied -> lease_released
  result excerpt: 1. 在一次性隔离环境准备恢复目标，禁用生产网络路由并使用独立临时凭据；验收：该环境无法连到生产 VPS、生产数据库或公网服务。 / 2. 将 `pg_dump` 文件复制到隔离存储并核对清单中的 SHA-256，同时用 `pg_restore --list`（自定义格式）或格式检查确认备份可读；验收：文件非空、哈希一致且格式识别成功。 / 3. 安装与备份兼容的 PostgreSQL 主版本及所需扩展，创建空白测试数据库和最小权限恢复账号；验收：版本/扩展匹配、数据库为空且恢复账号不能访问生产资源。 / 4. 按备份格式执行恢复（自定义格式用 `pg_restore`，纯 SQL 用 `psql`）并保
- task3 `AMOS-OPS-20261212-f6bebf3b` confirm 2026-12-12T00:34:09+08:00; plan http 201 selected=['cue']; unknown_first_seen 2026-12-12T00:34:13+08:00; manual_run ['2026-12-12T00:35:46+08:00']; events: created -> enqueued -> lease_acquired -> queued -> submitted -> dispatched -> running -> polled -> adapter_unknown -> lease_released -> lease_acquired -> polled -> adapter_succeeded -> result_collected -> result_applied -> lease_released
  result excerpt: AMOS 注册表当前共有 15 条：healthy 1 条、unverified 9 条、revoked 5 条。 /  / healthy 表示已完成规定核验、当前状态有效且可按授权范围使用；unverified 表示记录已存在，但身份、授权或必要证据尚未完成核验，因此暂不应视为可信或投入使用；revoked 表示授权已撤销、失效或被明确停用，不得继续使用。 /  / revoked 条目保留为只读历史记录，便于审计授权变更、追溯曾发生的使用，并防止删除后重复登记或丢失与历史任务、事件的关联；保留记录不代表授权恢复。 /  / AMOS-OPS-20261212-f6bebf3b
- task4 `AMOS-OPS-20261212-7988f0c2` confirm 2026-12-12T00:36:31+08:00; plan http 201 selected=['cue']; unknown_first_seen 2026-12-12T00:36:35+08:00; manual_run ['2026-12-12T00:38:03+08:00']; events: created -> enqueued -> lease_acquired -> queued -> submitted -> dispatched -> running -> polled -> adapter_unknown -> lease_released -> lease_acquired -> polled -> adapter_succeeded -> result_collected -> result_applied -> lease_released
  result excerpt: | 风险 | 监测信号 | 停步动作 | / |---|---|---| / | 重复派发 | 同一任务出现多个派发记录、重复副作用或幂等键冲突 | 暂停新派发与自动重试，冻结队列并核对任务状态和副作用后再恢复 | / | unknown 卡死 | 任务长期停留在 `unknown`、心跳缺失或远端结果无法确认 | 暂停扩围和重派，先对照数据库、Worker 与远端记录完成对账，禁止盲目重试 | / | 额度 | 调用量接近预设预算、速率限制增多或用量异常跳升 | 停止非必要调用与扩围，关闭自动重试，待额度和预算获批后再继续 | / | 凭据 | 凭据缺失、越权、失效，或日志/异常中发现疑似密钥内容 | 立即停止

## 3. unknown 与人工收口（如实）

每任务 child 首轮 poll 时 provider 未完成，落 `adapter_unknown`，生产现行 worker 停驱冻结；
先 provider 只读核验（task stopped、工单 user1+assistant1），
再走正式 `POST /coordinator/run/{parent}` 续驱 1 次收口至 succeeded。
unknown 事件至人工 run 发起的准确间隔（r1 更正）：task1 约 55 秒
（adapter_unknown 00:30:17 CST -> run 00:31:12 CST；该任务因监控脚本事故走恢复路径，
未执行编排器原定的 60 秒观察窗）、task2 约 95 秒（00:31:57 -> 00:33:32）、
task3 约 93 秒（00:34:13 -> 00:35:46）、task4 约 88 秒（00:36:35 -> 00:38:03）；
task2-4 间隔含 60 秒观察窗 + provider 全分页核验耗时，期间 worker 均未自动续驱。
这验证了修复未部署时的人工收口路径恰好一次成立，但**未验证修复本身**；
方案 §6「零人工 run」成功标准本批不成立，扩围第三批前应先部署修复（连同 006-008 迁移决策）或继续接受人工收口规模。
任务1 监控曾因编排脚本查询列类型错误中断一次（派发后、未重派、修复查询后恢复监控并收口），台账 `orchestrator_incident` 如实记录。

## 4. 停步条件核查（方案 §3）

未触发：health/ready 全程 200；registry Cue healthy revision 6 未变；
无 401/限流；对账无不符；provider 无第二条同工单 user_message；容器重启计数全程 0 未变；
credits 每任务 1300 未变（未跌破 1000、单任务扣费 0）；
单任务均在 10 分钟内终局；批次 4 任务未超上限、无补派。
批后计数 {'tasks': 24, 'dispatches': 10, 'turns': 16, 'delivered': 7, 'succeeded': 16, 'unknown': 0, 'in_flight': 0, 'alembic': '005'}（较基线 tasks+8/dispatches+4/turns+4/delivered+4/succeeded+8）。
后续批次停步条件增补（r1 处置）：派发后监控/可观测性失效（状态查询持续失败、事件链不可读）
即停批核查，不在失去可观测性时继续派发下一任务；已派任务只 poll/collect 对账不重派。

## 5. 证据与 manifest

- `evidence/cue_expansion_batch2_ledger.json`：全量台账（基线/备份/确认/plan/事件链/三路对账/credits/provider 分页摘要；provider 正文不入档，仅事件 id 与哈希）。
- `evidence/cue_expansion_batch2_confirmations.md`：逐任务派发前确认记录。
- `evidence/MANIFEST_CUE_EXPANSION_BATCH2.sha256` + `evidence/cue_expansion_batch2_hashcheck.txt`。
- 凭据/密钥不入仓；管理员令牌仅在 VPS 本机脚本内读取使用，未读出未打印。
