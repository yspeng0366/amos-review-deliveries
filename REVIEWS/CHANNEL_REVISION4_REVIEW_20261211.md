# 自研通道 Revision 4 独立复审

- Review date: 2026-12-11
- 固定交付 commit：`636194632b01a510fc219e9fcaaba8a4bb902195`
- 审查文件：`channel/CHANNEL_REPORT.md` Revision 4、`channel/executor.py`、`channel/watcher.py`、`channel/anchor.py`、`channel/protocol.py`、Rev4 tests、manifest、协议文档与测试输出。
- Verdict：**REVISE**
- 范围：固定交付快照静态独立审查；未在本审查环境重新执行 26 项测试。

## 通过项

1. Rev4 引入独立执行进程和 SQLite WAL 持久化，测试输出覆盖提交前进程退出、提交后响应丢失、8 进程同 key 并发、watcher/executor 重启恢复。
2. watcher job identity 改为 `(filename, content_hash)`，同名文件内容变化会形成新 job；状态迁移增加合法前置状态及 owner/fencing 条件。
3. 锚点提交改用 Git plumbing 构造只含锚点文件的 tree，并推送专用 `refs/heads/channel-anchor`；测试覆盖未推本地提交不搭车、stale clone fetch 最新锚点、回滚拒绝及远端锚点缺失 fail closed。
4. 信封 schema 补充时间戳解析、nonce/signature 格式和 payload 类型/长度限制；文档同步 v2.0。
5. 报告如实声明非生产、密钥生命周期/轮换未实现、托管侧 ref protection 未配置、外部系统副作用不自动获得 exactly-once。

## 阻塞发现

### CH4-R4-1 — DurableExecutor 的 fencing 没有记录更高 token，旧 owner 可在新 owner 重放后继续通过

`channel/executor.py::DurableExecutor.execute()` 对已存在的 idempotency key 只检查：
- 若传入 fencing 小于数据库中的 fencing，则拒绝；
- 否则直接 COMMIT 并返回旧 result。

当旧记录 fencing=5，新 owner 使用 fencing=6 重放同一 key 时，代码没有把已存 fencing 更新为 6。之后旧 owner 再以 fencing=5 调用，仍与数据库中的 5 相等而通过。由此，“executor records max fencing seen”及“低于已见最大值拒绝”的协议保证不成立。

修复要求：
- 在同一 `BEGIN IMMEDIATE` 事务内，对已存在 key 的更高 fencing 原子推进持久化最大值，即使该次调用只是返回既有结果。
- 之后任何低于最大值的 token 必须拒绝。
- 增加序列测试：fencing=5 首次执行 → fencing=6 重放返回相同结果并推进最大值 → fencing=5 再调用必须 stale 拒绝；另加多进程竞态测试。

### CH4-R4-2 — Watcher 将 executor 内部 TypeError 当作签名不兼容并自动二次调用

`channel/watcher.py::poll_once()` 使用：
`try: self.executor(env, key, fencing) except TypeError: self.executor(env, key)`

这会捕获 executor 实现内部抛出的任何 TypeError，而不只是参数数量不兼容。如果执行端已产生副作用后抛出 TypeError（例如副作用适配器或结果序列化阶段），watcher 会以旧签名再次调用执行端。该回退还丢弃 fencing token，可能绕过执行端 fencing。DurableExecutor 当前示例自身不太可能触发此路径，但通用 executor 契约允许任意实现，因此这是危险的通用恢复逻辑。

修复要求：
- 移除通过捕获运行时 TypeError 判断函数签名的回退。
- 统一 executor 接口，强制显式接收 fencing；如需兼容旧适配器，在初始化/注册阶段通过显式版本或签名适配器判定，不得在执行副作用后自动重试。
- 增加 executor 已记录副作用后抛 TypeError 的故障注入测试，证明 watcher 不会再次调用或丢失 fencing。

## 重要限制（非本轮独立阻塞，但生产前必须关闭）

- DurableExecutor 的“副作用”当前是同一 SQLite 数据库中的 `effects` 表插入，用于证明本地事务原子性；这并不证明任意外部 API、Cue 或其他 Provider 副作用能与幂等记录处于同一事务。协议文档已对此作出边界说明，外部副作用仍须原生幂等键或可恢复的事务型适配器。
- `channel-anchor` 的分支保护/禁强推仍是 GitHub 托管侧配置，当前只写入文档，尚无配置证据。HMAC checkpoint key 的注入、轮换、访问控制也未实现。
- `read_anchor()` 只检查 checkpoint 的 seq/hash 基本类型；真实性最终依赖 `verify_chain()` 的 HMAC 校验。调用方必须确保每次信任锚点前都执行完整签名与链验证。
- 测试证据为交付仓保存的输出：26 passed / 70.68s；本审查未重新运行。
- 对固定交付 commit 查询到的 push workflow runs 与 combined status 均为空：CI **BLOCKED**，不是 PASS。PG 仍 **PARTIAL**；该自研通道本身使用 SQLite，不能据此声称整体 PG 验收完成。

## 下一步

只需围绕 CH4-R4-1 与 CH4-R4-2 做小范围 Revision 5 修复及负向/并发测试；保留现有崩溃恢复、专用锚点 ref 和诚实边界，不必重写整个通道。生产密钥治理、托管 ref protection、外部副作用幂等适配仍作为独立生产前置项。

## 最终裁定

**REVISE。** Rev4 在执行进程崩溃恢复、内容寻址 job、独立锚点 ref 和 schema 严格化方面有实质进展，但执行端 fencing 最大值未真正单调推进，watcher 的 TypeError 兼容回退可能导致副作用后二次调用并丢失 fencing。两项修复前，不接受 Rev4 作为自研通道的稳定执行基线，更不构成生产部署许可。
