# AMOS Cue 扩围第三批报告（6 个真实任务，零人工收口）

- 日期：2026-12-12 CST（批次窗口 01:03:44–01:13:50 CST，Asia/Shanghai UTC+8）。
- 授权：用户 2026-12-12 01:03 CST「继续扩围第三批」（选项确认）。前置：unknown-recovery + parent 自动合成修复已部署生产（impl `3c53e1b` + `ad9f5e4`，完整 SHA 见下），部署验证 r2 PASS（review `7b0e1c6`，交付 `3a07b14`）；第二批 4/4 succeeded 但人工收口、整体 PARTIAL（r2 PASS 有界，`1d6d9ca`）。
- impl 完整 SHA：unknown recovery `3c53e1b6317384d84f8c97644744f058282238b8`、parent 自动合成 `ad9f5e4d39813aa7be8c6955cb534ff660bd36bd`；本批未改代码、未部署新代码，生产 schema alembic 全程 005。
- 边界：仅 Cue 单账号；其他 agent 零派发零改动；不重复注入、不读密钥值；不做 schema 迁移；并发=1 串行；硬顶 6 个、无补派。

## 1. 规模与标准

第二批 4 个 → 第三批 **6 个**真实只读文本任务串行派发（规模递进，仍在 batch2 方案 §6 建议的 ≤10/批内；并发保持 1，未放宽至 2，以保对账归因清晰）。每任务：派发前 contemporaneous 确认记录（`evidence/cue_expansion_batch3_confirmations.md`）→ 正式 coordinator plan（`required_agents=["cue"]`，requester=`cue-expansion-batch3`）→ 等 parent+child 双终局 → 三路恰好一次对账全过才派下一个。

- **零人工标准**：编排器无 manual `POST /coordinator/run` 路径，6 任务 manual_run_calls 合计 0；unknown 持续 ≥240s 或 parent 合成 >300s 只停批不人工（本批均未触发）。
- **停步条件**（任一触发停批）：health/ready 非 200；registry Cue 非 healthy 或 revision≠6；401/403/429；对账任一路不符；provider 同工单第二条 user_message；容器重启计数变化；credits <1000 或单任务扣费 >100；单任务 10 分钟未终局。**本批零触发。**
- **回滚点**：批前新冻结备份 `/root/amos-backups/amos-db-cue-batch3-20261211T170350Z.dump`（59731B，sha256 `b7bd4595…2724`，pg_restore --list exit 0，TOC 45）；异常停批后回滚须另行决策，本批未触发、未回滚。

## 2. 基线与终局

- 批前基线（01:03:48 CST）：health/ready 200/200；Cue healthy revision 6；六容器 running restart 0；计数 tasks 28/dispatches 12/turns 18/delivered 9/succeeded 22/unknown 0/in_flight 0/alembic 005；credits 1300。备份后计数复核不变。
- 批后终局：tasks 40/dispatches 18/turns 24/delivered 15/succeeded 34/unknown 0/in_flight 0/alembic 005；credits 1300→1300 全程未变；health/registry/容器重启计数全程正常。

## 3. 逐任务结果（6/6 succeeded，零人工）

| # | 任务 | 工单号 | parent/child（短） | 终局耗时 | manual run | 对账 |
|---|---|---|---|---|---|---|
| 1 | 任务队列健康巡检清单 | AMOS-OPS-20261212-dc16e94e | 3bcac883/38a28f44 | 80.9s | 0 | PASS |
| 2 | 凭据轮换演练步骤 | AMOS-OPS-20261212-6879325d | 4b2e3def/af5785f6 | 80.1s | 0 | PASS |
| 3 | 多副本一致性核查说明 | AMOS-OPS-20261212-cf53d996 | 07299154/f34a587e | 79.0s | 0 | PASS |
| 4 | 扩围停步条件登记表 | AMOS-OPS-20261212-c154cd30 | 87340af6/b3d181b5 | 79.0s | 0 | PASS |
| 5 | 备份保留策略草稿 | AMOS-OPS-20261212-f38a60c6 | ec2626a9/ac715c1a | 82.8s | 0 | PASS |
| 6 | 零人工收口周报模板 | AMOS-OPS-20261212-a90b4b90 | 96dde791/ab32d2b1 | 16.7s | 0 | PASS |

每任务三路对账全过（reconciliation_pass=True、problems=[]）：

1. **DB 路**：children=1，dispatch 恰 1 条 completed，adapter_turn 恰 1 条 delivered，provider_ref 三处一致，parent+child 双 succeeded，结果文本含工单号。
2. **全局增量路**：每任务严格 tasks+2/dispatches+1/turns+1/delivered+1/succeeded+2/unknown+0/in_flight+0，alembic 005 不变；批总增量 tasks+12/dispatches+6/turns+6/delivered+6/succeeded+12，与 6 任务预期一致，无多余写入。
3. **Provider 路**（Manus 只读全分页）：每工单 user_message×1 + assistant_message×1，无第二条同工单消息；分页 13–14 页、事件总数 646→666 逐任务 +4（user+assistant 及附带事件），credits 每任务前后均为 1300。

事件链观察：本批 6 任务均未出现 `adapter_unknown` 事件（部署验证批曾出现 unknown→running 自动续驱）；前 5 任务事件链含一次 lease_released→lease_acquired 的 worker 续驱周期后 adapter_succeeded，终局耗时约 79–83s；第 6 任务单租约周期内收口，16.7s。parent 合成全程自动（child 终局后 parent 同步 succeeded），无滞留 planned。

## 4. 结论与限定（PARTIAL 口径保留）

- 第三批 6/6 succeeded、零人工收口、三路恰好一次对账全过、零停步触发——batch2 方案 §6 成功标准（零人工 run）在 6 任务规模上达成，规模由 4 递进至 6。
- 限定：Cue 单账号、串行并发=1、只读文本任务；不构成并发放宽、其他 agent 接入、候选全量部署或 006–008 迁移批准；L4/L5、Gateway E2E 仍 PARTIAL；整体仍 PARTIAL。后续扩围（更大批量/并发 2/其他 agent）须另行授权。

## 5. 证据

- `evidence/cue_expansion_batch3_ledger.json`（基线/备份/逐任务 plan、事件链、三路对账、provider 分页摘要）
- `evidence/cue_expansion_batch3_confirmations.md`（派发前确认记录）
- `evidence/cue_expansion_batch3_orchestrator.log`（编排器原始输出，BATCH COMPLETE 6/6）
- `evidence/MANIFEST_CUE_EXPANSION_BATCH3.sha256` + `evidence/cue_expansion_batch3_hashcheck.txt`
