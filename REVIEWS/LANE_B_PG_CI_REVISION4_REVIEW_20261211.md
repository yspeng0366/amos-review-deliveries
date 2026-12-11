# Lane B Revision 4 独立复审

- 复审日期：2026-12-11
- 交付仓：`yspeng0366/amos-review-deliveries`
- 固定交付 commit：`de8f62f897513a3e26500babb300d75427c66026`
- 交付文件：`parallel/lane-b-pg-ci.md`
- 实现快照声明：`64dc9ef2b995bd9788427f6163755853b7290d5a`
- Verdict：**PASS（仅 B-R3-1 时限证明范围）**

## 结论

Revision 4 关闭上一轮阻塞 B-R3-1。旧版用客户端总耗时小于 12 秒来证明 6 秒处理预算，阈值确实过宽；Revision 4 改为由服务端返回阶段计时，并分别对超时触发阶段、清理/失败审计阶段和 handler 总处理阶段设置严格断言。测试继续使用真实 PostgreSQL 16 临时库、24 秒存储故障注入，并分别覆盖上传/下载、审计表锁竞争和无锁失败审计路径。

本轮固定快照检查确认：计时点位于处理流程内，上传存储线程等待最多为绝对 deadline 加 0.5 秒，超时后的对象删除等待最多 0.5 秒；失败审计复用原处理预算，过期后不会重新获得完整预算。交付记录中的四组实测值均满足断言。B-R3-1 可关闭。

## B-R3-1 复审细节

### 1. 服务端阶段计时与断言

`impl-snapshot/app/p0c_artifacts.py` 新增/调整：

- `_timeout_detail()` 返回 `budget_s`、`to_exceeded_s`、`cleanup_audit_s`、`server_process_s`。
- 上传在 `_ProcessBudgetExceeded` 捕获时记录 `_t_exceeded`，然后执行 DB rollback、有限时对象删除、失败审计，最后形成 503 detail。
- 下载同样记录超时触发点，清除 spool、rollback、执行有限时失败审计，再形成 503 detail。
- `_failure_audit_bounded()` 继续使用 `proc_start` 计算剩余预算；预算过期后将 DB lock/statement timeout 降为 1ms，不额外赠送一轮完整预算。

`impl-snapshot/tests/test_p0c2_pg_bound.py` 对每组场景断言：

| 指标 | 断言上限 | 含义 |
|---|---:|---|
| `to_exceeded_s` | 6.75s | 6s 预算 + 0.5s 上传线程宽限 + 0.25s 调度余量 |
| `cleanup_audit_s` | 0.75s | 最多 0.5s 删除等待及审计/调度余量 |
| `server_process_s` | 7.25s | 处理预算与上述宽限合计 |
| 客户端总耗时 | <24s | 仅确认没有等到故障注入自然结束，不再作为 6s 预算证明 |

这比上一版客户端 <12s 的间接判据更直接，且没有把 12 秒阈值继续保留为预算通过标准。

### 2. 存储与清理等待边界

- 上传 `_put_bounded()` 在 daemon thread 中执行存储写入，调用方最多等待绝对 deadline 加 0.5s；线程仍未结束则抛出预算超时。
- 超时路径的 `_delete_bounded()` 将删除放入 daemon thread，调用方最多 `join(0.5)`，不会因为后端忽略 deadline 而无限等待。
- 下载读取仍使用有界队列和绝对 deadline；消费者超时后设置 abandon，避免等待存储读取自然结束。
- 删除线程若在 0.5s 后仍未结束，可能在请求返回后继续运行；本次 verdict 仅确认请求线程等待受界，不将后台存储操作宣称为已强制终止。迟到对象仍需依赖既有孤儿对象回收机制处理。

### 3. PostgreSQL 16 证据

交付证据 `evidence/lane_b_rev4_tests.txt` 记录 2 passed / 92.09s：

| 场景 | 客户端总耗时 | 服务端处理 | 超时触发 | 清理/审计 |
|---|---:|---:|---:|---:|
| 上传 + 审计锁 | 8.52s | 7.03s | 6.50s | 0.53s |
| 上传无锁 | 7.68s | 7.086s | 6.502s | 0.584s |
| 下载 + 审计锁 | 6.68s | 6.073s | 6.056s | 0.016s |
| 下载无锁 | 7.04s | 6.009s | 6.0s | 0.009s |

四组均满足 Rev4 断言。锁竞争场景验证 audit 写入失败时 `audit_written=false`，且请求不会等待锁自然释放；无锁场景验证失败审计恰好写入一次。上传还检查 metadata/object/spool/multipart 清理，下载检查 metadata 保持不变、spool 清理及恢复正常下载。

以上 PG 结果来自交付仓提供的固定快照与原始测试输出。本复审环境检查了源码、测试和证据文件，但未在当前环境重新启动 PostgreSQL 16 并独立重跑，因此不把它表述为复审侧重跑结果。

## CI / 整体状态

- 固定交付 commit 的 push workflow runs 为空，combined status 为空：本次交付仓可见 CI 状态 **BLOCKED / 未提供可验证记录**。
- Revision 3 报告中的旧成功 run 对应旧 head；当前报告也明确表示当前 head 的 CI 仍待回填。本次不以旧 run 替代当前 SHA 的 CI 结果。
- 本 verdict 只接受 B-R3-1 的严格预算证明和对应 PG16 故障注入测试，不代表 Lane B 全部 PG 矩阵通过，也不代表全仓 CI 通过。
- Lane B 其他历史 PG 覆盖仍按原报告为 PARTIAL；需由当前实现 SHA 的完整矩阵与真实 CI run 另行收敛。

## 授权边界

本 verdict 仅针对非生产 Lane B 的 B-R3-1 时限证明。未授权生产部署、生产迁移、生产数据操作、R11、M2-1B 或 Provider onboarding。
