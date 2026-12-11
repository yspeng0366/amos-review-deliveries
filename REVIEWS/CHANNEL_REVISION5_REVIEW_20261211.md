# 自研通道 Revision 5 独立复审报告

日期：2026-12-11  
固定交付 commit：`afdde7a54b4ac4c8cdcf36e0ae6a941e0c3a3cbd`  
审查文件：`channel/CHANNEL_REPORT.md` Revision 5 节  
实现文件：`channel/executor.py`、`channel/watcher.py`、`channel/protocol.py`、`channel/anchor.py`、`channel/CHANNEL_PROTOCOL.md`  
测试：`channel/tests/test_channel_rev5.py`、`evidence/channel_rev5_tests.txt`  
**Verdict：PASS（仅限 CH4-R4-1 / CH4-R4-2 两项修复及非生产自研通道 Rev5 交付；不构成生产验收）。**

## 1. 总体结论

Revision 5 对 Revision 4 复审提出的两个阻塞项作出了针对性修复，源码逻辑与新增测试相互吻合：

- **CH4-R4-1 fencing 持久推进：PASS。** 对已存在 idempotency key 的重放，如果新 fencing 高于已存值，执行端在 `BEGIN IMMEDIATE` 事务内条件更新持久化 fencing，提交后才返回原结果；随后较低 fencing 被拒绝。没有重复产生副作用。
- **CH4-R4-2 TypeError 不二次调用：PASS。** watcher 不再捕获执行器运行期间的 `TypeError` 并尝试旧签名。当前接口统一为 `(env, idempotency_key, fencing)`；兼容旧双参数执行器的适配发生在初始化/注册阶段，不会因执行器内部异常而再次调用。
- Rev5 测试输出为 **30 passed / 49.27s**。其中新增 4 项测试覆盖上述两项修复。
- 本次检查了交付固定 SHA 的源码、测试、证据输出和 manifest；未在独立环境重新执行整套测试，因此测试结果属于交付证据，源码结论属于本次静态复审。
- 固定交付 SHA 的 GitHub push workflow runs 为 0，combined status entries 为 0：CI 仍为 BLOCKED / 未取得本 SHA 绿灯证据。
- 本通道仍是 SQLite 实现；没有 PostgreSQL 验证，PG 仍为 PARTIAL。

## 2. CH4-R4-1：fencing 最大值持久推进

检查文件：`channel/executor.py`。

现有 key 的处理顺序：

1. 在 `BEGIN IMMEDIATE` 事务中读取已存 fencing 和结果。
2. 若传入 fencing 小于已存 fencing，回滚并抛出 `StaleFencing`。
3. 若传入 fencing 大于已存 fencing，执行条件更新：
   `UPDATE executions SET fencing=? WHERE idem=? AND fencing<?`。
4. 要求更新行数恰好为 1；否则回滚并 fail closed。
5. 只有 fencing 更新成功后才提交事务并返回原结果。

这解决了 Rev4 的核心缺陷：高 fencing 重放旧结果不再只是读取并返回，而是推进执行端持久化的最大 fencing。事务使用 SQLite `BEGIN IMMEDIATE` 串行化同 key 并发调用，更新和结果重放不会留下“新 owner 已成功重放，但旧 fencing 仍被接受”的窗口。

新增测试：

- `test_fencing_replay_advances_max_then_old_owner_stale`：5 首次执行、6 重放并推进最大值、5 再调用被拒绝；副作用计数仍为 1。
- `test_fencing_advance_multiprocess_race`：通过多个线程并发启动独立 Python 子进程，对同 key 提交 6/7/8；最终持久化最大值为 8，7 和 5 被拒绝，副作用计数为 1。

**结论：Rev4 CH4-R4-1 已关闭。**

## 3. CH4-R4-2：移除运行时 TypeError 回退

检查文件：`channel/watcher.py`。

- `poll_once()` 现在只执行一次 `self.executor(env, idempotency_key, fencing)`。
- 不再使用 `try/except TypeError` 判断参数数量，也不再在异常后调用双参数版本。
- `adapt_executor()` 在 Watcher 构造/注册时使用 `inspect.signature().bind()` 判断接口形态。
- 旧双参数 callable 只会被显式包装为三参数适配器；完全不兼容的 callable 在构造期报错。
- 对无法 introspect 的 callable，代码保留原 callable 并按当前三参数契约调用；若实际不兼容，错误会在调用时传播，但不会触发第二次调用。

新增测试：

- `test_executor_internal_typeerror_no_second_call`：执行器先记录一次副作用，再抛内部 TypeError；断言 watcher 只调用一次，且传入 fencing=1。
- `test_legacy_executor_adapted_at_registration_only`：验证旧双参数 callable 可在注册阶段适配；不兼容的一参数 callable 在构造期失败。

旧双参数适配器本身不把 fencing 传给底层旧 callable。因此它只适用于明确接受旧契约、并自行保证幂等的兼容执行器；需要执行端 fencing 保证的生产执行器必须使用三参数接口和能持久校验 fencing 的执行端。协议文档已将新旧接口边界写明，未把兼容适配器描述成具备独立 fencing 能力。

**结论：Rev4 CH4-R4-2 已关闭。**

## 4. 回归与协议一致性

- Rev5 报告记载总计 30 项测试（Rev1 6 + Rev2 5 + Rev3 8 + Rev4 7 + Rev5 4），交付输出确认为 30 passed。
- `CHANNEL_PROTOCOL.md` 已同步说明更高 fencing 重放必须原子推进持久化最大值，以及统一三参数 executor 契约和旧双参数注册期适配规则。
- `CHANNEL_REPORT.md` 对 CI BLOCKED、PG PARTIAL、非生产状态及外部副作用 exactly-once 边界继续如实披露。
- Manifest 为 Rev5 源码、测试与证据列出 SHA-256。此次审查未独立下载完整快照后重新计算 manifest 全部条目，因此不将 manifest 声明写成独立完整性验证 PASS。

## 5. 仍然存在的边界（不阻塞本轮两项修复验收）

| 项目 | 状态 | 说明 |
|---|---|---|
| Rev5 两项修复 | PASS | CH4-R4-1、CH4-R4-2 已关闭 |
| 本轮测试证据 | PASS（交付证据） | 30 passed，未独立重跑 |
| CI | BLOCKED | 本固定 SHA 无 push workflow run、无 combined status |
| PostgreSQL | PARTIAL | 当前通道为 SQLite，无 PG 运行证据 |
| 外部副作用 exactly-once | 有条件 | 只对 DurableExecutor 同事务副作用成立；外部系统须提供原生幂等键或事务适配 |
| 旧双参数 executor | 兼容模式 | 注册期适配不提供底层 fencing 校验；生产执行器应采用三参数接口 |
| anchor ref protection | 未验证 | `channel-anchor` 远端保护仍须托管侧配置，不能由仓库代码代替 |
| checkpoint key 治理 | 未完成 | 密钥注入、轮换、访问控制仍是生产前置项 |
| 真实 ChatGPT 无人值守唤醒 | 未实现 | 仍依赖仓库写入/指针触发；不代表平台级自动唤醒已打通 |
| 生产部署 | 未授权/未执行 | 本轮没有生产变更 |

## 6. 最终 Verdict

**PASS（范围受限）。** Revision 5 已修复上一轮明确指出的 CH4-R4-1 与 CH4-R4-2 阻塞，源码和新增测试相互对应；没有发现需要继续阻塞这两个修复项的问题。

本 PASS 只表示自研通道 Revision 5 的非生产交付通过复审，不代表 CI、PostgreSQL、真实外部副作用、GitHub anchor ref 保护、密钥治理、真实 ChatGPT 自动唤醒或生产部署已经验收。后续可在保留现有实现的基础上推进集成验证，不需要为这两个已关闭问题再做一轮重构。
