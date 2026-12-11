# AMOS Cue 扩围第二批方案（小批量真实任务，方案+就绪核查，未派发）

- 日期：2026-12-11 23:53 CST。授权口径：用户 2026-12-11 23:52 授权继续推进；Cue 灰度首批 1 个真实任务已成功（Step3，parent `07234860…` / child `da79d643…`，恰好一次对账成立）。
- 本文件只做方案与就绪核查：**未派发任何任务、未改生产**。实际派发等 unknown 续驱修复复审 PASS 后由主线统一执行。
- 边界不变：仅 Cue 单账号；不接其他 agent、不多账号、不部署候选代码（候选写路径与生产 Alembic 005 不兼容，见 R5 复审，扩围只用生产现行代码）、不做 schema 迁移、不重复注入凭据。

## 1. 就绪核查结论（2026-12-11T15:53Z 只读实测，证据 `evidence/cue_expansion_batch2_readiness.txt`）

| 项 | 实测 | 判定 |
|---|---|---|
| /health、/ready | 均 200 ok/ready | ✅ |
| 六容器 | 6/6 Up、RestartCount 全 0、仅 caddy 绑 127.0.0.1:8080 | ✅ |
| Registry Cue | API+DB 双路一致 healthy、revision=6、submit/manual_handoff verified=true | ✅ |
| DB 计数 | tasks\|dispatches\|turns\|unknown\|在飞\|alembic = 16\|6\|12\|0\|0\|005，与首批事后计数完全一致，无多余写入、无 unknown 积压 | ✅ |
| 回滚点 | Step12 备份 dump 38094B 哈希与台账一致；六容器运行镜像 ID 与回滚记录逐一相等 | ✅（限宿主机本地镜像，无异地导出） |
| 资源 | 磁盘 31%/可用 20G；内存 used 1358/1967MB | ✅（内存为观察项） |

结论：生产侧就绪，唯一前置门是 unknown 续驱修复 PASS（首批暴露：非 marker 任务首轮 poll provider 未完成即落 `adapter_unknown`、worker 停驱，靠人工 `POST /coordinator/run/{parent}` 收口；扩围前必须修，否则每任务都要人工收尾且对账窗口拉长）。

## 2. 第二批任务设计（4 个真实非 marker 任务，串行）

全部为无害只读文本产出、不执行任何操作、末尾单独一行注明唯一工单号（对账锚点）；`required_agents=["cue"]`，requester=`prod-wiring-batch2-grayscale`。工单号派发时生成 `AMOS-OPS-20261212-<8位随机>`，逐个登记台账。

1. **日志脱敏巡检清单**：列 5 类 AMOS 日志中不得出现的敏感字段及各自脱敏方式，每项一句话。
2. **备份恢复演练步骤**：基于现有 pg_dump 备份，列隔离环境恢复演练的 6 步及每步验收标准。
3. **Registry 条目分类说明**：对注册表现状（healthy 1 / unverified 9 / revoked 5 的分类口径）写一段运维说明草稿，含 revoked 条目保留理由。
4. **扩围风险登记表**：列 Cue 单账号扩围的 5 项风险（重复派发、unknown 卡死、额度、凭据、回滚）及各自监测信号与停步动作。

任务间无依赖，但**强制串行**：前一任务终局（succeeded/failed 明确）+ 对账通过后才派下一个，避免并发下对账归因不清。

## 3. 限额与停步条件

- 批次上限：4 个任务（硬顶 5，含任何补派；补派须新工单号并说明原因）。并发=1。
- 单任务超时：派发后 10 分钟未达终局即停批核查（首批 provider 实际约 11 秒完成，10 分钟已极宽裕）；unknown 续驱修复后应自动 poll/collect，超时仍 unknown 按异常处置。
- 额度下限：派发前读 Manus credits（首批前后均为 total=1300，未见扣费读数）；任一任务后 credits 跌破 1000 或单任务扣费 >100 即停批报告。
- 立即停批（任一触发）：health/ready 非 200；registry Cue 非 healthy 或 revision 变化；出现 401/限流；对账任一项不符（见 §4）；provider 侧出现第二条同工单 user_message；容器重启计数变化。
- 停批动作：不再派新任务，已派任务只 poll/collect 对账不重派，报告主线并附回滚点状态；回滚本身（恢复 dump / 切回旧镜像）须主线另行决策，不自动执行——本批只读文本任务无生产数据污染风险，预期不需要回滚。

## 4. 恰好一次对账方法（每任务三路，全部通过才派下一个）

1. **DB 路**：child dispatches 恰 1 条且 completed、adapter_turns 恰 1 条且 delivered、provider_ref 三处一致；同 parent children=1。
2. **全局增量路**：事后计数较派发前基线严格 tasks+2 / dispatches+1 / turns+1 / delivered+1 / succeeded+2，无多余写入（首批已验证此口径）。
3. **Provider 路**（Manus 连接器只读）：绑定任务内工单号恰出现 user_message×1 + assistant_message×1，无第二任务产生；credits 前后读数记录。

任一路不符：停批、不重派、保留现场证据报告。unknown 场景：只走正式 `POST /coordinator/run/{parent}` 续驱（dispatch 记录防重派），严禁新建 plan 盲发同一工单。

## 5. 派发前置清单（主线执行时逐项打勾）

- [ ] unknown 续驱修复复审 PASS（硬门，未 PASS 不派）。
- [ ] 派发当日新做一份 DB 冻结备份（pg_dump -Fc 落 `/root/amos-backups/`，记大小+sha256+pg_restore --list 可解析），不沿用 Step12 旧备份作本批回滚点。
- [ ] 每任务派发前留 contemporaneous 人工确认记录（确认人/时间/工单号/任务摘要），补上 R5 指出的首批确认证据缺口，不事后补造。
- [ ] 派发前基线快照：health、registry Cue、DB 计数、credits、容器重启计数（口径同 §1）。
- [ ] 逐任务：派发→等终局→三路对账→登记台账（parent/child/provider_ref/工单号/事件链/credits）→下一任务。
- [ ] 批后：事后读回 health/registry/计数，写批次证据入 `evidence/` 并更新 manifest，送复审。

## 6. 成功标准与后续

4/4 succeeded 且三路对账全过、零人工 run 收口（验证 unknown 修复）、零停步触发 → 扩围第二批通过，可议第三批（建议仍 ≤10/批、逐步放宽并发至 2）。任一任务靠人工收口或对账不符 → 停在当前规模，先修机制再扩。
