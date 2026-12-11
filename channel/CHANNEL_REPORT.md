# 自研正式通道交付报告
基线/实现参照 SHA 5904983feaf2eff342416d2528defebb1c695eef（交付仓 HEAD，channel/ 为新增非生产实现）
- channel/protocol.py：schema 校验、审计哈希链、防重放 nonce+幂等、watcher scan_inbox 触发
- channel/tests/test_channel.py：6 passed，原始输出 evidence/channel_tests.txt
- channel/CHANNEL_PROTOCOL.md 协议规范
状态：非生产未改生产；CI BLOCKED、PG PARTIAL 不变；真实 ChatGPT 写仓已多轮实测，本轮为协议化实现待复审。

## Revision 2（CH-1..CH-4）
- CH-1：HMAC-SHA256 签名绑定 actor 与 per-actor key，未认证/错签/篡改拒绝；伪造 admin 测试。
- CH-2：BEGIN IMMEDIATE 原子追加，16 进程并发唯一连续链测试。
- CH-3：channel/watcher.py 可执行循环：inbox 目录→认证→派发 executor→result 写回 outbox，seen 持久化重启不重执行，checkpoint 落盘。如实：ChatGPT 侧仍靠仓写入+指针加速，非平台无人值守唤醒。
- CH-4：签名 checkpoint 锚点（独立 checkpoint key），重写整链被锚点检测测试。
- payload allowlist schema、类型校验、移除 __pycache__。
- 测试 11 passed，evidence/channel_rev2_tests.txt，manifest evidence/MANIFEST_CHANNEL_REV2.sha256。
状态：非生产；CI BLOCKED、PG PARTIAL 不变。

## Revision 3（CH-3 崩溃窗口 / 多 watcher / CH-4 推仓锚点 / CH-1 权限矩阵）
- CH-1 权限矩阵 PERMISSIONS：chatgpt={task,review,cancel}、muse={delivery,result}、admin={task,cancel}（不能伪造 review/result）；认证后按矩阵拒绝，15 组合全测。
- CH-3 exactly-once：jobs 状态机 claimed→executed→done（BEGIN IMMEDIATE）；结果信封先落盘再写 outbox（tmp+os.replace 原子）；崩溃注入四点（after_claim/after_executor/after_result_stored/after_outbox）恢复后副作用恰一次。契约：executor 必须按确定性 idempotency_key 去重（崩溃在 executor 内、结果未落盘时靠同键重调用去重，如实声明）。
- 多 watcher 防重：claim 单事务争抢+租约+fencing token，过期接管 fencing+1，旧 owner 转移被拒；8 watcher 并发恰一胜者测试。
- CH-4 独立锚点：channel/anchor.py 签名 checkpoint 只提交锚点路径并 push 远端，验证从 git ref 读锚点（非本地 DB）；verify_chain 改前缀锚定（锚后增长可验、锚前重写/截断被检）。裸仓远端 E2E：push→fresh clone 读锚→增长通过→重写历史被检。真实运行锚点由 watcher 持 checkpoint_key 时推仓，密钥不入仓。
- 测试 19 passed（Rev1 6 + Rev2 5 + Rev3 8），evidence/channel_rev3_tests.txt，manifest evidence/MANIFEST_CHANNEL_REV3.sha256。
状态：非生产未改生产；CI BLOCKED、PG PARTIAL 不变。

## Revision 4（CH-3 执行端持久幂等/真实崩溃、CH-4 远端锚点权限新鲜度、文档/schema 同步）
- CH-3：新增 channel/executor.py DurableExecutor 独立进程执行端，副作用与幂等记录同事务；崩溃注入 before_commit（进程死、回滚、重试恰一次）/after_commit（响应丢失、重试回存储结果）；8 进程并发同 key 恰一副作用；fencing 传执行端、stale 拒绝（exit 3）。watcher 改传 fencing，job identity=(文件名,内容hash) 同名新内容不跳过，状态迁移加合法前置约束。watcher+executor 双重启恢复测试（仅持久 DB）。
- CH-4：anchor 改 plumbing 只含锚点文件 commit 推专用 ref channel-anchor，未推本地提交不搭车（负向测试）；read 先 fetch 最新 ref，seq 单调、回滚拒绝、竞态重试、缺失/不可达 fail closed。远端 ref 保护为托管侧配置如实标注未冒充；HMAC key 持有边界写入协议。
- 文档/schema：CHANNEL_PROTOCOL.md 同步 v2.0（签名/权限矩阵/状态机/锚点/边界）；严格 schema 补 created_at 解析、signature 64hex、nonce 格式、objective/summary/target_id 类型长度。
- 测试 26 passed（Rev1 6+Rev2 5+Rev3 8+Rev4 7），evidence/channel_rev4_tests.txt，manifest evidence/MANIFEST_CHANNEL_REV4.sha256。Rev3 锚点测试改读专用 ref（supersede origin/master 读法）。
状态：非生产未改生产；CI BLOCKED、PG PARTIAL 不变（如实，CI workflow 已入实现仓但本通道未宣称绿跑）。

## Revision 5（CH4-R4-1 fencing 持久推进 / CH4-R4-2 TypeError 不二次调用）
- CH4-R4-1：DurableExecutor 对已存在 idempotency key 的更高 fencing 重放，在同一 BEGIN IMMEDIATE 事务内原子 UPDATE 推进持久化 max fencing 后才返回既有结果；序列测试 fencing=5 执行→6 重放推进→5 再调用 stale 拒绝（exit 3），另 8 进程 6/7/8 竞态后 max=8、7/5 均拒绝、副作用恰一次。
- CH4-R4-2：移除 watcher 捕获运行时 TypeError 的旧签名回退；executor 接口统一 (env,idempotency_key,fencing)，旧 2 参适配器仅在 Watcher 初始化/注册阶段经 adapt_executor 签名判定显式包装，不兼容 arity 在构造期报错。故障注入：executor 记录副作用后抛内部 TypeError，watcher 只调用一次、fencing 不丢失、异常上抛。
- 测试 30 passed（Rev1 6+Rev2 5+Rev3 8+Rev4 7+Rev5 4），evidence/channel_rev5_tests.txt，manifest evidence/MANIFEST_CHANNEL_REV5.sha256。
状态：非生产未改生产；CI BLOCKED、PG PARTIAL 不变（如实，本通道 SQLite 不宣称 PG/CI 验收）；外部副作用 exactly-once 边界、ref protection、密钥治理仍为生产前置项。
