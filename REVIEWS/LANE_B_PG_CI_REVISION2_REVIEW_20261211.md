# 泳道 B Revision 2 独立复审

日期：2026-12-11  
**固定交付 commit：** `2fa5924829f4087af78f4a898fc3cf807207ceda`  
**交付文件：** `parallel/lane-b-pg-ci.md` Revision 2  
**关联实现 SHA（交付声明）：** `0a84d51cc31be359d2c09247014e0f4fb7435087`  
**Verdict：REVISE（事件同步和重复 PG 证据有改进；但测试放宽后的断言不足以证明 4 秒 processing budget，且 CI run 48710369593 无法独立核验）。**

## 1. 总结

Revision 2 对 Revision 1 的时序脆弱点做了有针对性的修改：
- 下载侧以 `get_started` Event 取代固定 `sleep(0.3)`，等待真实 storage GET 开始后再争用 audit 表锁。
- 上传侧改为有截止时间的轮询，abort 清理改为等待异步清理完成。
- 增加两轮 PG16.2 故障注入输出，每轮 2 passed；另有 integration 20 passed。
- 增加 `AMOS_PG_TEST_ALLOW_RESET=YES`，并同步到提交中的 CI workflow 文本副本。

这些改动方向正确，重复测试结果也比单次通过更有说服力。但 Revision 2 将 processing budget 从 2 秒提高到 4 秒，同时把两个关键 elapsed 断言统一放宽至 7.5 秒。原始结果实际观测到 6.37、6.86 秒（上传）和 5.00、5.03 秒（下载）。这只能证明请求没有卡住 20 秒 join 超时，不能证明 4 秒 budget 被及时执行；尤其上传实测 6.86 秒，明显超过配置的 4 秒预算。当前证据无法区分“预算到期后及时终止”与“等待 6 秒 storage stall 自然结束后才返回”。

用户说明 CI 已绿，run ID 为 48710369593；但在可访问的交付仓和实现仓中均无法读取该 run，且本交付 commit 没有对应 push workflow runs 或 combined status。故 CI 状态记为用户报告待核实，不判失败，也不计复审方独立 PASS。

## 2. 已通过部分

### B2-1：下载事件同步替代固定 sleep — PASS（代码层）

Revision 2 将下载竞争测试由固定 `time.sleep(0.3)` 改为：
- 清除 `s3.get_started`；
- 启动下载请求线程；
- 等待 `get_started.wait(timeout=10)`；
- 只有确认真实 storage GET 已开始，才建立 audit 表锁。

这消除了固定睡眠与 handler 调度时序之间的偶然耦合，测试意图更确定。

### B2-2：上传触发等待和 abort 清理等待 — PASS（有限）

上传测试改用最多 10 秒的 deadline 轮询 multipart upload 是否创建；超时响应后再最多 15 秒轮询对象、multipart upload 和 abort 结果。它比原先固定轮询次数更适应机器负载，并显式检查未留下对象、multipart upload 或 artifact metadata。

限制：上传触发仍是 10ms 轮询，而非事件；属于有界轮询，不是完全事件驱动。

### B2-3：PG 重复执行证据 — PASS（按提交内记录）

交付的 `evidence/lane_b_rev2_tests.txt` 记录：
- Python 3.12.3、pytest 9.2.0；
- pg_bound 第 1 轮：2 passed，上传 6.37s、下载 5.00s；
- pg_bound 第 2 轮：2 passed，上传 6.86s、下载 5.03s；
- integration：20 passed；
- PG16.2 本地临时环境。

这是两轮独立重复结果，比单次测试更能说明该版本在所记录环境下可复现。复审未声称独立重新执行这些测试。

### B2-4：测试环境变量 — PASS（配置文本）

`parallel/lane-b/ci.yml.txt` 增加 `AMOS_PG_TEST_ALLOW_RESET: "YES"`，与交付说明中 fixture 的启动要求一致。该文件是交付仓的 workflow 文本副本；本次无法从私有实现仓核验其是否已进入实际 workflow。

## 3. 阻塞项

### B2-REV2-1：4 秒 processing budget 与 7.5 秒断言不匹配 — REVISE

Revision 2 将 `ARTIFACT_PROCESS_BUDGET_S` 从 2 提高到 4，但上传/下载关键断言改成 `elapsed < 7.5`。提交记录中的实际耗时：
- 上传：6.37s、6.86s；
- 下载：5.00s、5.03s。

尤其上传耗时 6.86 秒，已超过配置预算 4 秒 2.86 秒。测试注释称 storage stall 为 6 秒，并以 20 秒 join timeout 作为“无界等待”的对照。这只能证明线程没有无限挂起或至少没有超过 20 秒 join；7.5 秒阈值不能证明 4 秒处理预算得到执行。

当前测试可能在 storage stall 自然结束后才返回，再报告 `process_budget_exceeded`。这与“请求处理在 4 秒预算内终止”的语义不同。若系统合同只承诺在 storage stall + 清理开销的某个上限内失败，则应明确该合同，并证明其上限；不能继续把 4 秒配置称为有效的硬处理预算。

**要求：**
1. 明确 processing budget 的计时边界：从请求开始、storage 操作开始，还是包含 abort/审计收尾。
2. 增加可区分的测试：在 storage stall 明显长于 4 秒（例如 10–12 秒）时，证明请求响应不会等到 stall 自然结束；或明确修改合同为可观测的 end-to-end 上限，并给出严格、可解释的预算分解。
3. 保留 audit lock 场景，分别证明 audit lock 不会将请求拖入无界等待、`audit_written=false` 如实返回、spool/object/multipart 清理完成，以及无锁场景失败审计 exactly once。
4. 不要仅把 elapsed 阈值继续调大来消除 flake；需证明 deadline 语义本身。

### B2-REV2-2：CI run 48710369593 无法独立核验 — PARTIAL

本次尝试查询：
- `yspeng0366/amos-review-deliveries` 的 run 48710369593；
- `yspeng0366/amos-hub-impl` 的 run 48710369593；
均返回 GitHub API 404。对固定交付 commit `2fa5924...` 查询 push workflow runs 和 combined status 均为空。对交付声明的实现 SHA `0a84d51...`，当前连接也无法从实现仓读取 commit。

因此不能确认 run 所属 repository、head SHA、workflow、结论及 job 日志。这里的 404 可能来自仓库/运行不可访问，不等于 run 失败。

**要求：**
- 补充 CI run 所属仓库全名、run URL、workflow 名、head SHA、结论 success；
- 提供 job 摘要/测试摘要，证明该 run 实际执行了 PostgreSQL 相关测试，而非仅 SQLite/unit suite；
- 如果 run 位于当前连接不可见的私有仓，提交脱敏 run metadata 和关键 job 摘要作为交付证据。
- 在独立证据可读前，CI 状态记为“用户报告已绿，复审方未核实”。

### B2-REV2-3：实现快照和 CI workflow 的可审查性有限 — PARTIAL

本次交付包含 PG 测试文件、CI workflow 文本副本和测试输出，但测试依赖同目录外的 `test_p0c2_rev2.py`、`test_p0c2_rev3.py`、`pg_guard.py` 等实现/测试模块；这些依赖源码不在本次 Lane B 文件清单中。关联实现仓又无法通过当前 GitHub 连接读取。因此复审可以检查本次修改的测试逻辑和证据记录，但不能独立追踪 Event 的实际触发点、storage stall 的精确行为、processing budget 的实际执行实现，以及 workflow 文件是否与副本完全一致。

**要求：** 下一轮交付附上依赖测试模块的固定 SHA/源码快照（不含秘密），并提供实际 workflow 的固定 SHA 或可审查导出；不必复制整个实现仓。

## 4. CI / PG 状态

| 项目 | 复审结论 |
|---|---|
| PG16.2 本地故障注入 | PASS（按提交内记录，两轮各 2 passed） |
| PG integration | PASS（按提交内记录，20 passed） |
| 4 秒 processing budget | REVISE，实测 elapsed 超过 4 秒 |
| CI run 48710369593 | PARTIAL，用户报告已绿但无法独立核验 |
| Lane B 交付 commit push checks | 无关联 run/status 记录 |
| 生产环境 | 未改动 |

## 5. 最终 Verdict

**REVISE。**

本轮不是整体推倒重来：事件同步、上传等待、异步清理等待和重复 PG 证据均有实质改善。下一轮只需集中关闭：
1. 证明或重新定义 4 秒 processing budget 的真实时限语义；
2. 补可验证的 CI run 48710369593 元数据及 PG job 证据；
3. 提供测试依赖模块和实际 workflow 的固定版本证据。

本复审仅覆盖 Lane B Revision 2 的测试与 CI 证据，不授权生产迁移、生产部署或其他阶段。
