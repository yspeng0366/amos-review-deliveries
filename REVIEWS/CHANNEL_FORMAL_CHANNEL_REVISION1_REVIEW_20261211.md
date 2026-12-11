# 自研正式通道 v1.0 独立复审

日期：2026-12-11  
固定交付 commit：`0d6b7d1c6194781d9373eee36ded817de1507fe8`  
审查对象：`channel/CHANNEL_REPORT.md`、协议规范、实现源码、测试、manifest 与原始输出。  
Verdict：**REVISE（协议原型可保留；正式通道未验收）**

## 1. 结论

用户决定不升级套餐、允许自研，这条路线可以继续，且本次交付提供了一个轻量协议原型：信封校验、SQLite ledger、防重放键、哈希链验证和 inbox 扫描函数。六项单元测试的交付记录可见，非生产边界也写得清楚。

但当前代码还不是可运行的正式双向通道。它没有身份认证/签名、没有将 GitHub inbox 与 SQLite ledger/watch loop 接通，也没有任务消费和结果回传执行器。关键安全与并发保证尚未成立。故本次不能判 PASS，也不能把“真实 ChatGPT 写仓已多轮实测”归因于本次 channel 实现。

## 2. 阻塞项

### CH-1：actor 是调用方自报字段，不是身份认证

`validate_envelope()` 仅检查 actor 是否属于 `chatgpt/muse/admin`，没有签名、MAC、凭证校验或可信传输身份绑定。任何能够构造信封的调用者都可以直接把 actor 写成 `admin`。nonce 和 idempotency_key 也由调用方任意指定；长度至少 16 不等于不可预测或已认证。

**要求：** 明确每个 actor 的身份来源；采用可验证的签名/MAC 或等价认证机制，将 actor 与密钥/凭证绑定；拒绝未认证及身份错配信封。补充伪造 admin、篡改 payload、错误签名、重放旧签名信封测试。不得把 JSON 中的 actor 当作授权事实。

### CH-2：ledger 写入不是原子并发链追加

`submit()` 的“查 idempotency → 查 nonce → 读取末尾 hash → INSERT/COMMIT”没有包在同一显式写事务中。多连接/多进程可同时读取同一个 prev，再分别追加两条记录，形成同一父节点的分叉链；按 seq 验证时其中一条会失败。唯一约束只能保护 nonce/idem 唯一性，不能保证 prev 链追加串行化。当前六项测试没有并发提交覆盖。

**要求：** 使用数据库级写锁/事务（例如 SQLite `BEGIN IMMEDIATE`）将幂等检查、nonce 检查、读取 tail、插入和提交作为一个原子操作；处理唯一键竞争时回滚并按既定语义返回 replay 或冲突。补充多进程/多连接并发追加测试，断言所有成功记录构成唯一连续链，重复请求仅产生一条记录。

### CH-3：watcher 只是纯函数，不是自动触发器

`scan_inbox(files, seen)` 只接收内存中的 dict 和 set，返回文件名列表。交付中没有 GitHub API/Connector 轮询、文件读取、seen 持久化、任务分派、状态回写或结果回传，也没有可运行的 1 分钟 watcher 进程/服务。协议文档提到“1分钟轮询”，但代码没有实现这个循环。

**要求：** 交付可执行 watcher：读取真实约定的 inbox（或通过已授权 GitHub 接口拉取），校验并持久化消费游标/去重状态，将 task 分派给 Muse；收集 delivery/result 并写回仓库。提供端到端证据：新 task 文件出现→watcher 自动发现→Muse/执行器处理→result 文件回写；重启后不重复执行。若仍依赖手机浏览器指针，需明确它只是触发加速器，不得宣称无人值守自动唤醒。

### CH-4：审计哈希链缺少可信锚点

`verify_chain()` 能发现只改 body 而不重算 hash 的简单篡改；但若攻击者可修改 SQLite ledger，可以重写 body、hash、prev 后重新计算整条链，验证仍会通过。当前“commit SHA 为仓级审计”没有被代码绑定到 ledger，也没有外部可信 checkpoint、签名 checkpoint 或只追加远端副本。哈希链本身不提供防止有写权限者整体重写的不可抵赖性。

**要求：** 定义威胁模型；周期性将 ledger head（seq/hash）签名并锚定到独立权限域/不可变存储或受保护 Git commit；验证时对比可信 checkpoint。测试需证明重写历史链但不控制 checkpoint 密钥/权限时会被检测。

## 3. 重要的 schema 与语义缺口

1. 文档声称“未知字段拒绝”，代码只拒绝 envelope 顶层未知字段；payload 内未知字段没有按 kind 做 allowlist。各 kind 的必填/可选字段也未形成完整 schema。
2. `created_at`、`id`、`idempotency_key` 没有格式、长度、时间窗或类型校验；nonce 只检查 `len(str(...))`，非字符串值也可能通过。
3. `blockers` 未先验证为数组；delivery_sha/base_sha 的值类型未显式检查，异常类型可能抛出非 ProtocolError。
4. `Channel()` 默认使用 `:memory:`；未展示持久化 DB 路径、权限、备份、恢复或多进程连接配置。
5. 幂等键冲突时，内容 hash 比较的是整个信封；这意味着 nonce/created_at 等元数据变化也会被视为不同内容。需明确这是有意的精确重放语义，还是应按业务 payload 计算 request fingerprint。
6. `except sqlite3.IntegrityError` 后未显式 rollback；连接可能保留失败事务状态，后续操作行为应由测试确定。
7. 仓库交付包含 `__pycache__/*.pyc`，应从交付中移除并加入 ignore。

## 4. 测试与 CI 证据

- 交付原始输出：6 passed，0.44s，Python 3.12.3 / pytest 9.2.0。
- 覆盖：基本 envelope、review verdict/SHA、同信封幂等重放、nonce 冲突、未知顶层字段/actor 枚举、纯函数 inbox scan、body 篡改检测。
- 未覆盖：认证/签名、actor 授权、payload schema、并发追加、进程重启持久性、真实 GitHub inbox 读取、真实 watcher 循环、任务分派、结果回写、checkpoint 锚定、故障恢复。
- 本固定交付没有 GitHub Actions workflow 实际运行证据；CI 维持 BLOCKED。
- PG 证据未提供；PG 维持 PARTIAL。
- 本轮未改生产、未部署、未触碰密钥或生产数据。

## 5. 已认可部分

- 选择自研且不升级套餐，符合用户明确路线。
- 协议将 task/delivery/review/cancel/result 分成明确 kind，便于后续统一消息封装。
- review verdict 枚举与 delivery SHA 格式检查有价值。
- nonce 唯一约束、idempotency 唯一约束及内容冲突拒绝具备正确的基础方向。
- canonical JSON + SHA-256 链提供了可验证的篡改检测原型。
- 测试有真实覆盖而非只有文档声明；当前明确标为非生产。

## 6. Verdict 与下一步

**REVISE。** 这是一份可继续演进的协议原型，不是已经验收的正式通道。优先顺序：

1. CH-1 身份认证与 actor 授权；
2. CH-2 并发安全的原子 ledger append；
3. CH-3 真正运行的 GitHub inbox watcher、任务派发和结果回写；
4. CH-4 外部可信审计 checkpoint；
5. 完整 payload schema、持久化/恢复测试与 CI。

完成后再做固定 SHA 复审。无需升级套餐；无需推翻现有协议字段设计。此 verdict 不批准生产部署，也不代表 ChatGPT 已可被该 watcher 自动唤醒。
