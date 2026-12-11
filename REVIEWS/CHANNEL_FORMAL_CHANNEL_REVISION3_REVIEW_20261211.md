# 自研正式通道 Revision 3 独立复审

日期：2026-12-11  
固定交付 commit：`d47f6805f5bb7c98b0702f876df246267b29a4f8`  
审查对象：`channel/CHANNEL_REPORT.md` Revision 3、protocol.py、watcher.py、anchor.py、Rev1/2/3 tests、manifest、测试输出及协议文档。  
Verdict：**REVISE（CH-1 权限矩阵通过；CH-3 有实质进展但 exactly-once 证据不足；CH-4 远端锚点原型通过，独立信任域与远端新鲜度未证明）**

## 1. 总结

Revision 3 解决了 Revision 2 的若干真实缺口：
- 新增 actor→kind 权限矩阵，15 种 actor/kind 组合均有正反向测试。
- watcher 从 seen 标记升级为 jobs 状态机、事务 claim、租约和 fencing token。
- 增加四个崩溃注入点，并将已生成的结果信封先持久化，再完成 ledger/outbox。
- 增加 8 个 watcher 竞争测试。
- checkpoint 可写入 Git 路径并 push；测试用裸远端仓库和 fresh clone 验证锚点读取、锚后增长和锚前重写检测。

这些是实质进步，但当前证据还不足以接受“exactly-once”及“独立审计锚点”的正式保证。尤其崩溃恢复测试在 watcher 实例重建后仍复用同一个内存 DedupExecutor；它的 seen 字典没有随 executor 进程重启而丢失。测试证明的是“幂等执行器仍保留去重状态时，watcher 可用相同 key 重试”，不是“真实外部执行器重启后副作用只发生一次”。远端锚点测试证明 Git push/read 流程可运行，不证明生产远端具备独立权限域、不可回滚保护或实时读取最新 ref。

## 2. 分项 Verdict

### CH-1：Actor 权限矩阵 — PASS（限定当前协议角色）

**通过：**
- `PERMISSIONS` 在 HMAC 身份认证后执行，actor 不能仅靠自报字段获得权限。
- 当前矩阵明确为：
  - chatgpt：task、review、cancel
  - muse：delivery、result
  - admin：task、cancel
- Rev3 测试遍历 3 个 actor × 5 个 kind，共 15 种组合；允许组合成功、禁止组合拒绝。
- admin 不能提交 review/result，Muse 不能提交 task/review/cancel，ChatGPT 不能提交 delivery/result。

**保留限制：**
- 这是当前五种 envelope kind 的角色级权限，不是完整的对象级授权。例如 cancel 是否只能取消 actor 有权管理的任务、review 是否必须绑定实际交付 SHA、delivery 是否必须属于被分派的 task，尚未定义/验证。
- 密钥生命周期、轮换、撤销、生产注入仍未实现或提供证据；本轮不能把测试中的短字符串 key 当成安全部署证明。
- Revision 2 已指出的严格 schema 缺口仍存在：objective/summary/target_id 类型和长度不完整；verdict 类型未先校验；created_at 不解析；nonce 只检查长度；signature 没有固定十六进制格式/长度限制。建议后续补齐，但不否定本轮权限矩阵本身。

结论：CH-1 的 actor-kind 矩阵 PASS；密钥运维和对象级授权仍是生产前置条件。

### CH-3：崩溃恢复与多 watcher — REVISE

**通过部分：**
- jobs 状态持久化在 SQLite；claim 使用 `BEGIN IMMEDIATE`，租约到期可接管并递增 fencing token。
- `_transition()` 使用 owner+fencing 条件更新，过期 owner 在新 owner 已接管后不能提交状态迁移。
- `executed` 状态保存结果信封；恢复时重用已保存结果，不重新调用 executor。
- outbox 使用临时文件 + `os.replace`，降低半写文件风险。
- 测试覆盖 after_claim、after_executor、after_result_stored、after_outbox 四个点；另有 8 watcher 单胜者和 stale fencing 测试。

**阻塞 CH-3-1：exactly-once 依赖未被验证的外部 executor 持久幂等。**

Rev3 的 `DedupExecutor` 在测试中以实例内存字典 `self.seen` 保存幂等结果。四个崩溃场景重建的是 Watcher，不是 executor；同一个 `ex` 对象被传给 w1、w2。因此 after_executor 场景下，测试重试时仍能读到原进程内存中的去重记录。

真实部署若 executor 是另一个进程/服务，watcher 与 executor 同时重启，或 executor 在完成外部副作用后、持久化幂等记录前崩溃，单靠传入同一个 idempotency_key 并不能保证外部副作用只发生一次。该保证必须由执行端的持久幂等记录与副作用处于同一事务，或由目标系统原生幂等键提供。当前交付只声明这个契约，没有交付真实 executor 的实现或持久化故障注入证据。

**要求：**
- 将 DedupExecutor 改为真实独立进程/服务，幂等记录落入持久数据库；重启 executor 进程后再恢复 watcher。
- 注入“副作用已发生、幂等记录尚未提交”以及“幂等记录已提交、响应丢失”等窗口，证明目标副作用不会重复。
- 若无法提供事务级 exactly-once，应准确把保证表述为 at-least-once dispatch + executor idempotency contract，而不是通道自身 exactly-once。

**CH-3-2：fencing 只保护状态迁移，不保护外部执行端。**

`_transition()` 的 WHERE 条件验证 owner/fencing，但 executor 调用前后没有向外部执行端传递并强制校验 fencing token。两个不同 watcher 在租约过期/接管边界可能先后进入 executor；若 executor 只按 idempotency key 去重，则必须验证它能处理并发同 key 请求和旧 fencing 请求。当前 DedupExecutor 的单线程内存字典测试没有覆盖真实并发外部执行。

**要求：**
- 将 fencing token 传给 executor，并由执行端拒绝低于已观察最大值的 token；或提供等价的持久幂等并发串行化。
- 加入“旧 owner 已开始执行、租约到期、新 owner 接管、旧 owner 恢复”的并发故障测试。
- 状态迁移建议增加合法前置状态约束（例如 claimed→executed→done），并在更新时检查 lease/fencing；当前 UPDATE 只检查 name/owner/fencing，未限定原 state。

**CH-3-3：任务身份仅以 inbox 文件名为主键。**

jobs 表的 PRIMARY KEY 是 `name`。同名文件被替换为另一任务后，旧 job 若为 done，新内容会被永久跳过；这也使文件名成为任务身份而非 envelope id/content hash。需要将不可变 task id 或 inbox 内容 hash 纳入 job identity，并验证同名替换、重放和新版本文件的处理规则。

**CH-3-4：执行循环仍未达到生产 watcher。**

当前 `run()` 是可执行轮询方法，但模块入口只打印配置提示，不提供真实配置加载、密钥注入、守护进程/服务管理、健康检查、远端 inbox 拉取与结果提交的完整部署入口。报告也诚实说明 ChatGPT 侧仍依赖仓库写入+指针，不是平台无人值守唤醒。因此 CH-3 只能视为本地 watcher 原型，不是端到端自动协作上线。

### CH-4：Git 远端 checkpoint 锚点 — PARTIAL / REVISE

**通过部分：**
- `anchor.py` 将签名 checkpoint 写入指定 Git 路径，commit 后 push。
- 测试建立 bare remote，推送锚点，再 fresh clone 从远端 ref 读回。
- `verify_chain()` 支持前缀锚定：锚后追加记录仍通过，锚前历史重写被检测。
- 远端 E2E 测试不再只是本地 JSON 文件测试。

**未关闭问题：**

1. **远端不等于独立权限域。** 测试 bare repo 使用同一测试用户/本地权限，没有证明实际 GitHub 远端对锚点路径有独立写权限、保护规则或不可改写保留策略。若 ledger writer/同一自动化凭据同时拥有仓库分支写权限，它也可能覆盖 checkpoint 或重写分支历史。代码注释中的“independent permission domain”尚无配置/权限证据。
2. **读取的 ref 可能陈旧。** `read_anchor()` 直接 `git show origin/master:path`，没有 fetch 远端最新 ref，也没有检查远端 HEAD。运行中的本地 clone 若 origin/master 过期，可能继续信任旧 checkpoint，漏掉远端已推进或被回滚的状态。
3. **push 可能携带非锚点提交。** `push_anchor()` 执行 `git push origin branch` 推送整个本地分支，而不是仅推送锚点对象。即使 path-limited commit 只提交锚点文件，分支上已有的其他未推送 commits 也可能一并被推送；“push touches ONLY the anchor path”的声明没有被代码保证。
4. **并发更新/非快进失败没有恢复策略。** 多个 watcher 同时推进 checkpoint 时，可能出现 push race/non-fast-forward；当前没有 fetch、重读、合并/重试与单调 seq 比较。
5. **锚点签名仍使用 HMAC。** 验证端必须持有同一个 checkpoint secret；这不是可公开验证的签名。若多个组件都持有该 secret，任何一个都能伪造 checkpoint。需明确签名者与验证者的权限分离，优先考虑非对称签名，或证明 HMAC key 只存在于独立锚点服务。
6. **本轮只验证了本地 bare remote。** 没有真实托管 Git 远端、保护分支/路径权限、凭据最小权限或远端不可回滚策略证据。

**要求：**
- 让锚点存储具备与 ledger writer 不同的权限主体；提供实际远端保护规则/权限配置证据，或改用独立审计存储服务。
- 读取前 fetch 最新远端 ref，并验证 checkpoint 单调递增；对回滚、缺失、签名错误、远端不可达均 fail closed。
- push 使用专用分支/专用 ref 或独立锚点服务，确保不会顺带推送任意本地分支提交；增加仓库已有未推送提交的负向测试。
- 加入并发 checkpoint push 与非快进恢复测试。
- 明确签名 key 的持有边界；验证端不应因验证锚点而获得伪造锚点的权限。

### 协议文档与 Schema — REVISE（文档需同步）

`channel/CHANNEL_PROTOCOL.md` 仍是 Revision 1 文本：只描述基础 envelope、nonce、hash chain 和 `scan_inbox`，没有 Revision 2 的 signature/HMAC，也没有 Revision 3 的 PERMISSIONS、jobs 状态机、lease/fencing、result recovery、远端 anchor。当前协议文档已与实现明显不一致，不能作为交付合同。

要求同步更新协议文档和版本号，写清：
- signature 必填、canonicalization、actor key 与权限矩阵；
- executor 的持久幂等责任及其 exactly-once 边界；
- job identity、状态迁移、lease/fencing 语义；
- checkpoint 签名、远端 ref、权限域、fetch/回滚策略；
- 当前 ChatGPT 侧仍需仓写入/指针触发，不支持平台级无人值守唤醒。

严格 schema 缺口沿用 Revision 2 报告，至少补齐字段类型/长度、时间戳解析、nonce 强度和 signature 格式。

## 3. 测试与 CI 证据

- 固定交付 SHA：`d47f6805f5bb7c98b0702f876df246267b29a4f8`
- 原始输出：`evidence/channel_rev3_tests.txt`，19 passed / 7.08s。
- 本轮审查检查了测试代码与固定快照；未声称在独立环境重新执行全部测试。
- CI 查询结果：push workflow runs = 0；combined status entries = 0。**CI BLOCKED**。
- PG：PARTIAL；CH-2/CH-3 当前主要是 SQLite 证据，不能外推 PostgreSQL 或多主机运行。
- Manifest 已交付；未独立下载实现仓做源仓对照。
- 生产 Git 远端保护权限、executor 真实幂等实现、ChatGPT 平台唤醒均无证据。

## 4. 最终 Verdict 与下一步

**REVISE。**

| 项目 | 本轮结论 |
|---|---|
| CH-1 Actor-kind 权限矩阵 | PASS（限定当前角色/动作） |
| CH-2 SQLite 原子追加 | 继承 Revision 2 限定范围 PASS |
| CH-3 状态机/claim/fencing | PARTIAL；执行端持久幂等与真实崩溃恢复未证明 |
| CH-4 Git 远端锚点 | PARTIAL；远端权限隔离、最新 ref、push 范围未证明 |
| 协议文档/schema | REVISE；文档未同步 Revision 2/3 |

下一版优先顺序：
1. **先补 CH-3 executor 持久幂等证据**：独立进程、持久存储、真实崩溃窗口、并发同 key 与 fencing。
2. **再补 CH-4 远端权限与 ref 新鲜度**：独立写权限、fetch/单调检查、push 只作用于锚点对象。
3. 同步 `CHANNEL_PROTOCOL.md`，补严格 schema 与 job identity。
4. 保留本轮已经通过的权限矩阵、SQLite 原子追加、状态机和前缀锚定设计，不必推倒重做。

状态保持非生产。不得将本轮描述为整体正式通道 PASS、生产就绪或 ChatGPT 平台无人值守唤醒完成。
