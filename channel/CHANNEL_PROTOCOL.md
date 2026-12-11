# GitHub 交付仓正式通道协议 v2.0（自研，非生产，Rev5+P1可靠性补齐）
套餐不升级（用户定）：Free 无自定义 MCP write，正式通道=本仓协议，MCP Gateway 备着。
ChatGPT 侧仍需仓写入/极简指针触发，不支持平台级无人值守唤醒；延迟分钟级。

## 信封 schema 1.0（严格）
必填 schema_version=1.0/kind(task|delivery|review|cancel|result)/id(≤128,[A-Za-z0-9][A-Za-z0-9._-]*)/nonce(16-128,[A-Za-z0-9_-])/idempotency_key(≤128,同 id 字符集)/actor(chatgpt|muse|admin)/created_at(ISO8601 且必须带时区)/payload/signature(64位小写hex)；未知字段拒。
payload allowlist：task{objective,base_sha?} delivery/result{summary,base_sha?} review{verdict,delivery_sha,blockers?} cancel{target_id}。
objective/summary 字符串 1-2000；target_id 字符串≤128；verdict 枚举 PASS/REVISE/NEEDS REVISION/FAIL/BLOCKED；*_sha 40位hex；blockers 编号格式、≤100 项、单项≤64。
## 签名与权限（CH-1）
HMAC-SHA256，canonical=sort_keys 紧凑 JSON（不含 signature），per-actor key 绑定 actor，compare_digest 校验。
权限矩阵：chatgpt={task,review,cancel}、muse={delivery,result}、admin={task,cancel}；认证后强制。
密钥生命周期/轮换/生产注入未实现（生产前置）；对象级授权未定义。
## 防重放与审计链（CH-2）
nonce 唯一（重放拒）；idempotency_key 同内容 replay_ok、异内容拒；envelope id 为不可变任务身份（ledger 唯一索引，旧库自动加列回填）：同 id 异内容/异 delivery_sha 拒，新版本必须新 id。
ledger BEGIN IMMEDIATE 原子追加，哈希链 prev→chain=sha256(prev+content_hash)。
## Watcher 与执行端（CH-3）
job identity=(inbox 文件名, 内容 sha256)，同名新内容是新 job。
状态机 claimed→executed→done，合法前置状态约束；claim 单事务+租约+fencing，接管 fencing+1，旧 owner 转移被拒；租约过期后即使无人接管，旧 owner 状态提交亦被拒（transition 校验 lease_until>now）。
结果信封先持久化再写 outbox（tmp+os.replace）；executed 恢复不重执行。
执行端 DurableExecutor（独立进程）：副作用与幂等记录同一 SQLite 事务提交——提交前崩溃两者皆无可安全重试；提交后响应丢失重试回存储结果不重复副作用。fencing 传执行端，低于已见最大值拒绝；更高 fencing 重放既有 key 时须在同一事务内原子推进持久化最大值后才返回既有结果，旧 owner 随后即 stale；executor 接口统一 (env,idempotency_key,fencing)，旧 2 参适配器只在注册阶段显式包装，运行时 TypeError 永不触发二次调用或丢 fencing；同 key 并发 BEGIN IMMEDIATE 串行恰一副作用；同 key 异 effect detail 冲突拒（不静默别名）；fencing 须正整数。
保证边界：exactly-once 仅对接入 DurableExecutor 事务模型的副作用成立；外部系统须原生幂等键或同事务记录，否则为 at-least-once+幂等契约。
## 锚点（CH-4）
checkpoint={seq,hash,HMAC(checkpoint_key)}，前缀锚定：锚后增长可验，锚前重写/截断被检。
push 用 plumbing 建只含锚点文件的 commit，推专用 ref refs/heads/channel-anchor，永不推工作分支、本地未推提交不搭车；父=远端锚点，seq 严格递增，回滚/同seq异hash 拒绝，非快进竞态 fetch 重检重试。
read 先 fetch 锚点 ref 取最新，远端不可达/锚点缺失/畸形 fail closed；checkpoint 字段严格校验（seq 非负整数非 bool、hash/signature 64hex），push 前同样校验；双写者并发同 seq 恰一胜者、败者明确报错。
权限域：checkpoint key 仅锚点写入方与验证服务持有，ledger writer 无需持有；远端 channel-anchor ref 保护（独立写权限/禁强推）为托管侧配置，须部署时在 GitHub 设置，本仓代码不冒充已配置。HMAC 非公开可验证签名，验证方持 key 即具伪造能力——key 持有边界如上，生产前评估非对称签名。
## 边界
非生产、未改生产；CI/PG 状态以交付报告为准如实标注。
