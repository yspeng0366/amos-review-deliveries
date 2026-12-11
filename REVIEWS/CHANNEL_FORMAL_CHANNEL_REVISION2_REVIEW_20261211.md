# 自研正式通道 Revision 2 独立复审

日期：2026-12-11  
固定交付 commit：`06284385ecb3b05472b0489025759f18ba1b861e`  
审查对象：`channel/CHANNEL_REPORT.md` Revision 2、协议规范、protocol.py、watcher.py、两组测试、manifest 与原始测试输出。  
Verdict：**REVISE（CH-2 原子追加通过；CH-1、CH-3、CH-4 仍未达到正式通道验收标准）**

## 1. 总结

Revision 2 比原型有明显进步：引入 actor HMAC、SQLite `BEGIN IMMEDIATE`、多进程追加测试、实际目录轮询 watcher、签名 checkpoint 和 payload 字段 allowlist。交付的 11 项测试通过，且报告如实保留 CI BLOCKED、PG PARTIAL，并明确 ChatGPT 侧仍依赖仓库写入/指针加速，不能宣称平台无人值守唤醒。

但测试覆盖仍停留在成功路径与完整执行后重启。Watcher 在 executor 已产生副作用、但 result/outbox/seen 尚未全部落盘时崩溃，会再次执行同一任务；这与“重启不重执行”的交付声明不符。Checkpoint 只是写入本地文件，尚未证明其存储域独立于 ledger 数据库。HMAC 认证也没有配套 actor→kind/action 授权规则、密钥部署/轮换证据；payload 类型校验不完整。

因此不能接受为正式通道完成。CH-2 局部通过，其余关键项需修订。

## 2. 分项 Verdict

### CH-1：身份认证与 Actor 授权 — PARTIAL / REVISE

**已通过部分：**
- 每个 actor 从 `keys[actor]` 取 key，HMAC-SHA256 覆盖除 signature 外的完整 envelope。
- `hmac.compare_digest` 比较签名。
- 缺 key、伪造 admin 签名、签名后篡改 payload 会被拒绝。
- actor 字段不再是可任意自报的纯 enum。

**未关闭问题：**
1. 代码只证明“持有某 actor key 的调用者可以签发该 actor 信封”，没有 actor→kind/action 权限矩阵。比如 ChatGPT key 可以签发 `review` 或 `cancel`，Muse key 也可签发任何 kind；没有明确谁能创建任务、交付、提交裁决、取消任务，以及 admin 的权限边界。
2. `keys` 是构造参数字典，代码没有密钥来源、权限隔离、轮换/撤销、最小权限、泄漏恢复或生产注入机制。当前测试 key 是硬编码短字符串，不能作为密钥强度或部署证据。
3. 没有跨 actor 权限负向测试；“伪造 admin”仅证明错误 key 不能冒充 admin，不证明一个合法但越权的 ChatGPT/Muse actor 会被拒绝。
4. envelope 的 `created_at` 只校验非空字符串，不解析时间、不限制未来/过期窗口；nonce 只检查长度，未要求足够随机性/格式。虽有 nonce 唯一约束，但弱 nonce 可被预测或冲突。

**要求：**
- 定义并强制 actor→kind/action 矩阵，至少覆盖 ChatGPT、Muse、admin 的 task/delivery/review/cancel/result 权限。
- 为每种越权组合增加拒绝测试。
- 明确密钥管理与轮换方案；测试密钥与部署密钥分离，不将真实 key 放入仓库。
- 增加时间戳与 nonce 格式/强度验证。

### CH-2：SQLite 原子追加与多进程链 — PASS（限定范围）

**通过：**
- `submit()` 在检查 idempotency、nonce、读取 tail、计算 prev/hash、INSERT 期间使用 `BEGIN IMMEDIATE`，提交/回滚路径清楚。
- SQLite WAL、busy_timeout 已配置。
- 16 个独立进程并发写入后，测试检查 16 条连续记录且 `verify_chain()` 为真。
- IntegrityError 路径显式 rollback；幂等键相同内容 replay_ok、不同内容拒绝。

**范围限制：**
- 这是 SQLite 本地文件的并发证据，不是 PostgreSQL 或多主机共享数据库证据。
- 默认 DB 仍为 `:memory:`；若忘记显式传入持久路径，重启后 ledger 消失。
- 现有测试未覆盖进程在 INSERT/COMMIT 临界点被杀、磁盘满/只读、WAL 恢复等故障场景。

结论：CH-2 在 SQLite 单文件多进程追加场景 PASS；不得外推为 PG/生产数据库验收。

### CH-3：真实 watcher、可靠派发与结果回写 — REVISE

**已通过部分：**
- watcher 可轮询 inbox 目录、调用 Channel 验证认证、派发 executor、签名 result 并写 outbox。
- seen 表持久化，完整成功后重启不会再次执行同一文件。
- 测试确实运行 `poll_once()`，不再只是纯函数 scan helper。
- 报告正确说明 ChatGPT 侧并未实现平台级自动唤醒。

**阻塞 CH-3-1：副作用与 seen/result 不具备原子恢复语义。**

当前顺序：
1. `channel.submit(task)`
2. `executor(env)`（可能已经产生外部副作用）
3. `channel.submit(result)`
4. 写 outbox 文件
5. 写 seen 表

若在步骤 2 后、步骤 5 前进程崩溃，重启会重新执行 executor。若 result 已写入 ledger、但 outbox 或 seen 尚未写入，重启仍会重新执行 executor；若第二次 executor 结果不同，result 的幂等键冲突，watcher 可能持续卡住。

因此现有测试“成功跑完后重启不重执行”不足以证明崩溃恢复不重复派发。需要显式 task 状态机/claim lease、幂等执行键与持久化 outbox；或要求 executor 本身支持幂等键，并验证外部副作用只发生一次。至少要在 executor 返回后、result ledger commit 后、outbox 写入后、seen commit 前分别注入进程终止并验证恢复。

**CH-3-2：watcher 缺少并发消费者控制。**

两个 watcher 实例可同时查询同一个未 seen 文件，并同时调用 executor。seen 的 PRIMARY KEY 只在最后写入时去重，不能阻止前面的双重派发。需要数据库原子 claim/lease 或单消费者锁，并做双进程竞争测试。

**CH-3-3：输入/输出文件持久性与安全边界未验证。**

当前直接读取目录项并以原文件名写 outbox，没有原子临时文件+fsync+rename，没有处理半写入文件、symlink、文件大小限制、JSON 深度/字段长度上限，也没有 inbox 文件 hash/cursor。应补齐安全文件处理与异常恢复测试。

### CH-4：独立审计锚点 — PARTIAL / REVISE

**已通过部分：**
- checkpoint 包含 ledger head seq/hash，并用独立于 actor key 的 checkpoint_key 做 HMAC。
- 测试先创建 checkpoint，再整体重写 ledger body/hash；普通链校验仍通过，但对旧 checkpoint 的校验失败。证明 checkpoint 对给定内存锚点可检测重算链。

**未关闭问题：**
1. checkpoint 目前由 `checkpoint()` 返回对象，再由 watcher 写入 `checkpoint_path` 本地 JSON 文件。ledger DB 与 checkpoint 文件均位于同一运行环境；没有独立信任域、远端只追加存储、外部签名服务或离线保管证据。注释称“independent domain”并不等于实际实现独立存储。
2. watcher 每次 poll 后直接覆盖 checkpoint 文件，非原子写入；没有 fsync、版本历史、回滚保护或单调序号存储。攻击者若能同时替换 ledger 与 checkpoint 文件，可用本地 checkpoint_key 重建锚点。
3. `verify_chain(checkpoint)` 只验证调用方传入的 checkpoint；没有启动时自动从受信外部存储加载并校验，也没有验证 checkpoint 来源、最新性或防止回滚的外部单调状态。
4. checkpoint_key 仍以普通构造参数传入，未展示与 actor keys 的独立权限隔离和轮换流程。

**要求：**
- checkpoint 写入独立于 ledger 主机/目录权限的可信存储（例如远端只追加对象、独立审计服务或离线签名保管），并提供实际读回验证。
- checkpoint 更新采用原子写入并保留不可回滚版本/单调序号。
- watcher 启动和周期校验自动读取受信 checkpoint；增加 ledger+本地文件同时被篡改、旧 checkpoint 回滚、checkpoint 丢失/损坏等测试。
- 证明 checkpoint key 与 ledger/actor key 的权限分离。

## 3. Schema 与协议补充问题

Payload allowlist 已有进步，但仍不是完整 schema：
- task.objective、delivery.summary、result.summary、cancel.target_id 未强制为字符串/长度范围。
- review.verdict 未先做字符串类型校验；传入不可哈希 JSON 类型时可能抛出 TypeError，而非稳定 ProtocolError。
- id、idempotency_key 没有格式/长度上限；nonce 只有最小长度。
- created_at 不解析、不校验时区或时间窗口。
- signature 未限制为 64 位十六进制。
- `base_sha` 仅部分 kind 支持，需明确每种 envelope 的必填合同与语义。

建议使用严格的 Pydantic/JSON Schema 模型，统一返回协议级验证错误，并对所有字段设类型、长度、格式和嵌套限制。

## 4. 测试与交付证据

- 固定交付 SHA：`06284385ecb3b05472b0489025759f18ba1b861e`
- 原始输出：`evidence/channel_rev2_tests.txt`，11 passed / 0.70s。
- 测试包含：伪造 admin/篡改、16 进程并发追加、checkpoint 检测重写、watcher 完整成功后重启、payload 未知字段拒绝。
- 未包含：actor-kind 权限矩阵、watcher 崩溃窗口、双 watcher 竞争、真实外部副作用幂等、checkpoint 独立存储/回滚、密钥轮换、持久化部署/备份恢复。
- Manifest 已交付；本轮审查依据固定交付快照，不声称在独立环境重新执行全部测试。
- CI：BLOCKED；PG：PARTIAL。没有真实 ChatGPT 平台无人值守唤醒证据。

## 5. 最终 Verdict 与下一步

**REVISE。**

| 项目 | 本轮结论 |
|---|---|
| CH-1 身份认证/授权 | PARTIAL，需 actor-kind 权限和密钥生命周期 |
| CH-2 原子追加 | PASS，仅 SQLite 单文件多进程范围 |
| CH-3 watcher 派发/恢复 | REVISE，崩溃窗口可能重复执行，双 watcher 竞争 |
| CH-4 独立审计锚点 | PARTIAL，本地 checkpoint 文件不构成独立信任域 |

下一版按顺序处理：
1. CH-3：先解决重复派发与双 watcher 竞争，补崩溃点故障注入。
2. CH-4：将 checkpoint 放到独立可信存储，补启动校验与防回滚。
3. CH-1：补 actor-kind 授权矩阵、密钥生命周期和严格 schema。
4. 保留 CH-2 已通过实现，不必重做现有 16 进程测试；后续可补提交崩溃恢复。

状态保持非生产。未授权生产部署或把此通道宣称为 ChatGPT 平台自动唤醒；本轮 PASS 的 CH-2 不代表整体正式通道验收。
