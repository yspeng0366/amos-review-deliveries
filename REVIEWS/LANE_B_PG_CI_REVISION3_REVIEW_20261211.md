# Lane B Revision 3 独立复审

- 复审日期：2026-12-11
- 交付仓：`yspeng0366/amos-review-deliveries`
- 固定交付 commit：`67a87306a11577d326d7d2b8751e66507c11ad1d`
- 交付文件：`parallel/lane-b-pg-ci.md`
- 实现快照：`061eb2f3eb48f6e6bebc61078baac962f0a30935`
- Verdict：**REVISE**

## 结论

Revision 3 补充了真实 PostgreSQL 16 故障注入路径，能够观察上传/下载存储停顿期间的超时失败审计行为，并且诚实披露了时序波动与当前 CI 非全绿状态。但本轮的核心新增证明仍不足以验收“6 秒处理预算有界”：测试接受阈值放宽到 12 秒，实测上传 9.29 秒、下载最高 7.19 秒。它证明了请求不会一直等待 24 秒存储停顿自然结束，却没有证明请求在约定预算及有限清理宽限内结束。

## 已确认通过的部分

1. **固定交付内容可读取**：Revision 3 报告、实现快照、PG 测试、FaultS3、PG guard、实际 workflow 导出和证据文件均存在于固定 commit。
2. **实现计时边界可追溯**：
   - 上传在 `await request.form()` 完成后设置 `proc_start`；
   - 下载在 handler 入口设置 `proc_start`；
   - 存储操作通过绝对 deadline 传递/受线程等待边界约束；
   - PostgreSQL 使用 `SET LOCAL lock_timeout` 与 `statement_timeout`，过期后最小化为 1ms，不重新给予完整预算；
   - 超时失败审计在同一处理预算下执行，失败时回滚并返回 `audit_written=false`。
3. **PG 故障注入场景设计有价值**：PG16 临时数据库、真实 HTTP 请求、24 秒 FaultS3 停顿、竞争事务对 `audit_outbox` 加 EXCLUSIVE 表锁；覆盖上传和下载、锁竞争与无锁审计、对象/元数据/spool 清理及后续连接可用性。
4. **证据披露相对完整**：Rev3 记录了早期多次 flake，没有隐藏失败；最终记录为 2 passed，并明确标注 PG PARTIAL、CI PARTIAL。

## 阻塞项

### B-R3-1：6 秒预算的验收断言过宽，无法证明所声明的时限

位置：`impl-snapshot/tests/test_p0c2_pg_bound.py`

- 测试预算为 6 秒，FaultS3 停顿 24 秒。
- 上传和下载均使用 `elapsed < 12` 作为通过条件；12 秒是预算的两倍。
- 同一份证据记录的实测值为：
  - 上传：锁竞争 9.29 秒，无锁 7.65 秒；
  - 下载：锁竞争 6.74 秒，无锁 7.19 秒。
- 因而测试仅能排除“等到 24 秒存储停顿自然结束”，不能证明 6 秒处理预算（加上文档声称的有限 cleanup grace）被遵守。尤其上传 9.29 秒与“预算 6 秒、delete 最多 0.5 秒、audit 过期后 1ms”的叙述存在明显差距。
- 不能用“机器负载高”解释后仍把 12 秒阈值作为预算有界证明；负载应作为测试环境元数据记录，而不是把预算断言放宽到两倍。

**要求关闭：**
1. 明确区分处理预算、存储 abort 等待、对象删除宽限、失败审计等待及 HTTP 外部总耗时；每一段给出可观测时间戳。
2. 在服务端记录从 `proc_start` 到超时响应路径结束的耗时，避免仅用客户端总耗时推断处理预算。
3. 对 PG 锁竞争与无锁两条路径，断言服务端处理阶段不超过约定预算加明确、有限且可解释的清理宽限；不得继续以 12 秒作为 6 秒预算的通过线。
4. 若实测确实超过该上限，修复实现中的超时/清理等待路径，再重复 PG16 测试。保留 24 秒停顿，证明不等待自然结束。

## CI / PG 状态

- 交付仓固定 commit 的 push workflow runs：未发现可访问的运行记录；combined status 为空。
- 报告引用实现仓 run `48713685224`，记录 head `061eb2f` 的结果为 **413 passed / 11 failed**，失败归属 Lane D registry/coordinator 测试；因此整仓 CI 只能标记 **PARTIAL**，不能标记 PASS。
- 报告引用的 run `48710369593`（390 passed / 1 skipped）对应较早 head `27ba32d`，不能替代本轮实现 SHA 的 CI 结果。
- 我尝试通过当前 GitHub 连接器读取私有实现仓固定 commit 与 workflow 记录，返回 404；因此 run `48713685224` 的详情目前属于交付报告提供的证据，未能由复审侧独立读取确认。
- PG16.2 本地临时环境的 2 passed 可作为本地 PG 证据；由于本轮 CI 仍有失败且当前固定 commit 的 workflow 记录不可独立核验，PG/CI 综合状态仍为 **PARTIAL**。

## 修订后复审要求

请针对 B-R3-1 提交 Revision 4：附服务端阶段耗时证据、严格预算断言、PG16 锁竞争/无锁重跑结果；同时提供实现仓当前 SHA 对应的 CI run 链接与 job 结果。不要把旧 head 的绿灯或本地 PG 通过等同于当前整仓 CI 通过。

## 授权边界

本 verdict 仅涉及泳道 B 的非生产 PG/CI 交付复审。未授权生产部署、生产迁移、密钥注入、R11、M2-1B 或其他 Provider onboarding。
