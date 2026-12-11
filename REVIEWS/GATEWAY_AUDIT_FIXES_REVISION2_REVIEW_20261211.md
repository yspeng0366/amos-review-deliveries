# Gateway Audit Fixes Revision 2 独立复审

- 复审日期：2026-12-11
- 交付仓：`yspeng0366/amos-review-deliveries`
- 固定交付 commit：`6f56c887e3faae2976aaf158ce4ca12612298528`
- 交付文件：`parallel/GATEWAY_AUDIT_FIXES_REPORT.md`
- 实现快照声明：`cabcdaf45023ab79cb7c21af762b5fee62c5e651`
- Verdict：**REVISE**

## 结论

Revision 2 实质性关闭了上一轮 GA-R3-1：新增测试确实在入口认证成功后暂停请求体读取，暂停期间撤销 Token，再恢复读取；请求最终返回 401，Hub 没有收到 dispatch，且 initialize session 没有被创建。限流键有界和未知 client_id 不铸造 per-client key 的实现也已补齐，定向测试覆盖了表满 fail-closed、过期清理和注册 client 的限流。

但 Revision 2 声称的“多 worker 启动拒绝”目前只是对一个可由操作者自行填写的配置值做检查，未检测实际 ASGI/Uvicorn/Gunicorn worker 数。默认值还是 1，因此实际以多 worker 启动、但未同步设置 `AMOS_GATEWAY_WORKERS` 时，每个 worker 都会各自通过检查，继续运行独立的限流器和 session 内存。这样不能保证部署不会绕过单进程限制，故整体 verdict 为 REVISE。

## 已通过部分

### 1. 限流键空间有界

文件：`impl-snapshot/app/gateway.py`

- 新增 `BoundedSlidingWindow`，`hits` 由 `OrderedDict` 管理，所有访问由锁保护。
- `max_keys` 默认 4096；到达上限后，新 key fail-closed，不淘汰活跃 key，避免通过轮换来源标识重置限额。
- 过期时间戳从 deque 清理，空 key 删除；到达 key 上限时触发 sweep。
- per-client key 只对注册 client_id 创建；`/authorize` 先按 IP 限流和校验参数，再按已注册 client_id 限流；`/token`、`/revoke` 在认证客户端后才建立 client key。
- 未注册 client_id 的随机输入不会扩张 client-key 空间。

对应测试覆盖 300 个未知 authorize client_id、50 个未知 token client_id、key cap fail-closed、过期 prune 和注册客户端限流。该部分按交付快照源码与测试，判定通过。

### 2. GA-R3-1 竞态修复

新增 `test_revoke_during_body_read_race_401_no_dispatch`：

- 先通过入口 Token 认证；
- 在 ASGI receive 的第一段 body 后暂停；
- 暂停期间撤销该 Token；
- 恢复 body 读取；
- 断言响应 401、Hub transport 调用列表为空、`g.sessions == {}`。

源码将 dispatch-time Token 复验放在 `_session(... create=True)` 之前。因此 initialize 请求在复验失败时不会留下孤儿 session。该测试对准了上一轮指出的真实时间窗口，不是“请求开始前先撤销”的伪竞态。GA-R3-1 关闭。

### 3. 测试记录

交付证据 `evidence/gateway_audit_rev2_tests.txt` 记录：

- 57 passed
- 1 warning（Starlette TestClient/httpx deprecation）
- 44.93s

本轮读取并检查了固定 commit 中的 gateway 源码、定向测试、测试原始输出和 manifest。测试结果属于交付环境提供的记录；当前复审环境未独立运行私有实现仓，因此不将其描述为复审侧重跑。

## 阻塞项

### GA-R2-1：单 worker 约束只验证声明值，没有验证实际 worker 数

位置：`impl-snapshot/app/gateway.py`，`Gateway.__init__`：

```python
if workers is None:
    workers = int(os.environ.get("AMOS_GATEWAY_WORKERS", "1"))
if workers != 1:
    raise ValueError(...)
```

当前实现存在以下绕过路径：

1. 以 `uvicorn ... --workers 4` 或 Gunicorn 多 worker 方式启动；
2. 未设置 `AMOS_GATEWAY_WORKERS`；
3. 每个 worker 导入应用并构造 Gateway 时，环境变量缺省为 `1`；
4. 所有 worker 都通过构造检查，各自持有独立的 `BoundedSlidingWindow` 与 `sessions`。

因此 `workers=2` 和环境变量设为 4 的单元测试，只证明“显式传入/声明 2 或 4 时会拒绝”，没有证明真实多进程启动会被拒绝。注释中“AMOS_GATEWAY_WORKERS must match reality”是运维约定，不是代码强制。

**要求关闭：**

- 不要默认把未知部署拓扑当作单 worker。至少要求明确配置，缺失时 fail-closed；
- 同时交付实际启动配置/部署入口，明确固定单 worker（例如启动命令固定 `--workers 1`，并禁止可覆盖的多 worker 配置），或将 limiter/session 改为共享后端从根本上支持多 worker；
- 增加多进程启动级测试或部署配置检查，证明实际 worker 数大于 1 时应用不能成功启动，而不是只测试构造参数和环境变量；
- 报告明确指出单 worker 是当前部署前提，不得将此代码检查表述为自动识别实际 worker 数。

在 GA-R2-1 关闭前，不接受 Gateway 多 worker 安全约束已落实。

## CI / PG / 部署状态

- 固定交付 commit 的 push workflow runs 为空，combined status 为空：CI **BLOCKED / 未提供可验证记录**。
- 报告没有声称本轮 CI 或 PG 全面通过；本次 57 passed 是定向合跑记录，不能替代整仓 CI。
- 本轮只接受中危审计修复代码与定向测试，不代表 MCP Gateway 整体验收、真实 ChatGPT 连接、Stage 6 E2E 或生产发布。
- 多 worker 共享 limiter/session 后端尚未实现；当前设计依赖单 worker。

## 修订后复审要求

提交 Revision 3，关闭 GA-R2-1：提供 fail-closed 的 worker 配置策略、实际部署启动配置和真实多进程启动级负向测试；保留本轮有界限流与 body-read revoke race 测试。完成后再复审。

## 授权边界

本 verdict 仅涉及 Gateway 审计中危修复的非生产代码与测试。未授权生产部署、密钥注入、生产身份变更、生产迁移、R11、M2-1B 或 Provider onboarding。
