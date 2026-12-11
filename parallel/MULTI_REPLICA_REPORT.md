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

## Revision 2（2026-12-11，关闭 MR-R1-1）

- 实现 SHA：`7c8f260964ed3631f66e39c2afe198a3e0afd3b2`（分支 `agent/multi-replica-shared-backend`，基线 58b4778；合并 master 待复审 PASS 后）
- 复审：`REVIEWS/MULTI_REPLICA_REVISION1_REVIEW_20261211.md` REVISE，阻塞项 MR-R1-1
- 证据：`evidence/multi_replica_rev2_tests.txt`；manifest：`evidence/MANIFEST_MULTI_REPLICA_REV2.sha256`
- 边界不变：未改生产、未注入密钥、未部署生产；隔离 PG 16.2（127.0.0.1:54334，db=amos_h3_test）。整体仍 PARTIAL，生产接线/TTL 清理/SSE 负载/DB 运维仍为部署前置项，未与本修复混做。

### 修复

`PgSlidingWindow.allow()` 在 per-key advisory lock 之前，先获取 namespace 级 advisory transaction lock（`pg_advisory_xact_lock(hashtext('gw_rate_ns:' || namespace))`）。同 namespace 所有 allow() 先过同一容量门，再按排序取 key locks——锁序全局一致无死锁；容量检查（prune → count → new keys 判定）与新 key 占位在同一事务、同一 namespace 串行段内完成，不同新 key 并发不再同时通过检查。all-or-nothing、活跃 key 不驱逐、满时新 key fail-closed 语义不变（插入仍在全部检查通过后，失败事务不留部分 key/hit）。

### 新增真实 PG 争抢测试（双 limiter 实例、独立连接、Barrier 同步起跑）

1. `test_limiter_capacity_race_distinct_new_keys`：namespace 预置 max_keys-1=7（max_keys=8），两个实例同时提交不同新 key 抢最后槽位。实测：恰好 1 成功 1 拒绝，最终 key 数=8=max_keys，hit 数=8（7 seed + 1 winner），不超限。连跑 10 轮全过（证据文件含逐轮结果）。
2. `test_limiter_capacity_race_multikey_no_partial`：多 key 混合请求（已有 seed key + 1 新 key）双实例抢最后槽位。实测：恰好 1 成功 1 拒绝，最终 key 数=8，hit 数=9（7 seed + winner 2），失败方新 key 在 `gw_rate_keys` 中 0 行，无部分残留。

回归有效性：新测试在旧实现 58b4778 上为红——distinct-keys 争抢 3/3 轮双双放行（`[True, True]`，即复审所述超限复现）；multikey 因共享 seed key 的 per-key lock 在旧代码亦串行而通过。修复后 `tests/test_multi_replica.py` **4 passed EXIT=0**；Gateway+platform+integration 回归 **66 passed EXIT=0**，无退化。

## 合并记录（2026-12-11，Rev2 复审 PASS 后）

- 复审：`REVIEWS/MULTI_REPLICA_REVISION2_REVIEW_20261211.md`，交付仓 `3962d1a`，PASS（限定范围），MR-R1-1 关闭。
- 合并：实现分支 `agent/multi-replica-shared-backend`（`7c8f260964ed3631f66e39c2afe198a3e0afd3b2`）以 `--no-ff` 合并到 amos-hub-impl master（基线 `7bfcdcec06a1019b0c8a8a4640d7587b064f3430`），合并提交 `8c20d61f1079fec1aedc0ad06f0831174c7ca33e`，已推远端并 `ls-remote` 回读一致（refs/heads/master = 8c20d61f1079fec1aedc0ad06f0831174c7ca33e）。
- 合并后隔离复跑（证据 `evidence/multi_replica_merge_tests.txt`，manifest `evidence/MANIFEST_MULTI_REPLICA_MERGE.sha256`）：
  - `tests/test_multi_replica.py`（隔离 PG 16.2，127.0.0.1:54334，db=amos_h3_test）：**4 passed EXIT=0**（含 MR-R1-1 两项容量竞态）。
  - Gateway 全套+平台连通+集成验证回归：**66 passed EXIT=0**，与合并前基线一致，无退化。
- 边界不变：未部署生产、未注入密钥、生产入口接线（gateway_main 传 shared_backend、DSN 注入、副本/负载均衡、TTL 定时清理、DB 运维）仍待授权；整体仍 PARTIAL（平台原生连通 BLOCKED_BY_PLAN_FREE、Cue 闭环未注入、CI 独立核验边界不变）。
