# 跨主机多副本前置：共享后端隔离实测（非生产）

- 实现 SHA：`58b47789fbe34b536f812333fb79c63a50c20337`（amos-hub-impl 分支 `agent/multi-replica-shared-backend`，基线 7bfcdce 平台连通）
- 证据：`evidence/multi_replica_tests.txt`；manifest：`evidence/MANIFEST_MULTI_REPLICA.sha256`
- 边界：未改生产、未注入密钥、未部署生产；隔离 PG 16.2（127.0.0.1:54334，db=amos_h3_test）

## 现状核查（改前）

| 状态 | 改前存储 | 跨副本 |
|---|---|---|
| Hub claim 限流 / 长轮询槽位 | DB 表（`app/rate_limit.py`，PG/SQLite upsert） | 已共享 ✅ |
| Gateway OAuth（code/access/refresh/consent） | 本地 SQLite 文件（WAL+BEGIN IMMEDIATE） | 同机同文件可共享，跨主机 ❌ |
| Gateway 工具/OAuth 限流 | 进程内存 `BoundedSlidingWindow` ×2 | ❌（单进程 flock 强制单副本） |
| Gateway MCP 会话+事件缓冲 | 进程内存 dict + deque | ❌ |
| SSE 订阅者 | 进程内 asyncio Queue | 本质本地（socket 不可迁移） |

## 方案（免费优先：复用 Hub 的 PostgreSQL，不引入 Redis）

新增 `app/gateway_shared.py`（`PgBackend`，表前缀 `gw_`，不碰 Hub 表）：

1. **PgOAuthStore**：与 `OAuthStore` 同接口同语义（只存哈希、code 单次消费 `DELETE..RETURNING`、refresh 轮换+重用家族吊销、client 绑定 revoke），原子性靠行锁。
2. **PgSlidingWindow**：与 `BoundedSlidingWindow.allow(keys)` 同契约（多 key 全有全无、key 空间有界、满时新 key fail-closed 不驱逐活跃 key），per-key advisory xact lock 串行化；namespace 分隔 tool/oauth 两限流器。
3. **PgSessionStore**：会话行（principal/protocol/seq/过期）+ 事件环（100/会话），seq 原子分配；GET 流在 shared 模式轮询共享事件表（0.25s），任一副本发出的事件可达任一副本持有的流，DELETE 任一副本即全副本失效。

`Gateway(shared_backend=PgBackend(dsn))` 接入；默认 `None` 时行为与改前完全一致（单进程状态+singleton flock）。shared 模式跳过 flock（否则误拒副本 2），fork 守卫保留，每副本仍 workers=1。

## 实测（双实例真 TCP，无共享内存）

`tests/test_multi_replica.py` **2 passed**：

- OAuth code 在 A 签发、B 兑换；B 签发 token 在 A 初始化会话；refresh 在 B 轮换、旧 refresh 在 A 重放 → 家族吊销全副本生效（新 token 在 A 401）。
- 会话在 A 创建、B 可用（tools/list 7 工具，协议版本强制）；B 上 notify 的事件在 A 经 Last-Event-ID 重放拿到；B 上 DELETE 后 A 上该会话 404。
- 工具限流预算 3/min：A/B 交替调用状态 `[200,200,200,429]`，计数跨副本共享。
- 限流并发：20 线程打两个 limiter 实例、limit=5，恰好 5 个放行。

回归：Gateway 全套+平台连通+集成验证 **66 passed**（默认单进程路径无回归）。

## 结论分段

- **PASS**：共享后端三件套隔离实测——OAuth/限流/会话跨副本一致，双实例行为如一。
- **PARTIAL**：整体仍 PARTIAL（平台原生连通 BLOCKED_BY_PLAN_FREE、Cue 闭环未注入、CI 独立核验边界不变）。本车道只解除「缺共享限流/会话后端」这一项工程阻塞。
- **未做/清单**：① 生产部署接线（gateway_main 传 shared_backend、DSN 注入、副本数/负载均衡）须部署授权，未做；② 会话 TTL 清理靠 get 时惰性过期+cleanup，未挂定时任务；③ SSE 跨副本延迟为轮询间隔 0.25s 量级（可换 LISTEN/NOTIFY，非必需）；④ 实现在分支 `agent/multi-replica-shared-backend`，合并 master 待复审后按序进行。
