# Gateway 审计修复 Revision 3 独立复审

- 复审日期：2026-12-11
- 交付仓：`yspeng0366/amos-review-deliveries`
- 固定交付 commit：`80ea04049bb68743ce496e4bd49987b0541cc6ba`
- 交付文件：`parallel/GATEWAY_AUDIT_FIXES_REPORT.md`
- 声明实现 SHA：`09ff95da5ec4f54cfbeaeca4056f1c22c58e79e0`
- Verdict：**REVISE**

## 结论

Revision 3 对上一轮 GA-R2-1 做了实质补强：未声明 worker 拓扑时 fail-closed；加入同机进程锁和启动期 PID 检查；提供固定单 worker 的 `gateway_main`；并补充了真实 Uvicorn `--workers 2` 启动负向测试。报告也明确承认 flock 不覆盖跨机副本，这一点表述准确。

但当前单例锁仍有一个可复现的架构缺口：**它没有防住 pre-fork ASGI server（例如 Gunicorn preload 模式）**。应用若在 master 进程中先构造，随后 master fork 多个 worker，子进程会继承已打开的 flock 文件描述符和 `Gateway._held_locks` 类字典。子进程因此不会重新获取锁，也不会重新运行启动 PID 检查；fork 后各 worker 的限流/session 内存却已分离，多个 worker 仍可能同时对外服务。

当前新增测试覆盖了 Uvicorn 的 spawn worker 模式和两个独立进程分别构造 Gateway 的情况，没有覆盖“父进程构造 Gateway → fork 子进程 → 多个子进程继续服务”的真实生命周期。因此 GA-R2-1 尚未完全关闭。

## 已确认的修复

1. **显式 worker 声明**：`AMOS_GATEWAY_WORKERS` 缺失、空值、非整数或非 1 时拒绝构造；不再把未知拓扑默认解释为单 worker。
2. **同机独立进程锁**：使用 `fcntl.flock`；独立进程分别构造 Gateway 时，第二个进程应被拒绝。
3. **启动期多进程检测**：新增 PID peer 注册和 grace 窗口，并以 Uvicorn `--workers 2` 启动测试验证没有成功提供服务。
4. **固定入口**：`gateway_main` 将 Uvicorn worker 固定为 1，并拒绝额外 CLI 参数。
5. **回归测试记录**：交付日志记录 A Rev1-4、F、G 与 Gateway 审计组合测试 61 passed / 51.79s。该输出来自交付证据，本次未在独立运行环境重新执行。

## 阻塞项

### GA-R3-1：pre-fork worker 可继承锁并绕过进程隔离

源码行为链：

- `gateway_app.py` 在模块导入时立即调用 `create_app()`，即在导入进程中构造 Gateway、取得 flock，并把文件描述符放入 `Gateway._held_locks`。
- Gunicorn 等 pre-fork server 可以先在 master 导入 ASGI app，再 fork worker。
- fork 后，子进程继承 master 的锁文件描述符及类级 `_held_locks` 字典。子进程调用构造路径时，`if path in Gateway._held_locks` 会直接复用继承状态，不会进行新的 flock 竞争。
- PID peer 检查也只在父进程构造时运行；fork 子进程不会重新登记/检测。
- 各 worker 的 Python 限流器和 MCP session 字典在 fork 后分离，多个 worker 仍可能独立接收请求。

这与“同机多进程拒绝启动”的保证冲突。Uvicorn spawn 测试通过，不能覆盖 pre-fork 生命周期。

**要求 Revision 4 关闭：**

- 在 Gateway 锁状态中记录取得锁时的 owner PID；在 fork 子进程中必须识别 `os.getpid() != owner_pid` 并 fail-closed，不能把继承的锁当作子进程已独占；或采用等价的、能可靠阻止 pre-fork 多 worker 服务的机制。
- 增加真实 fork 负向测试：父进程先构造 Gateway 并持锁，再 fork 至少两个子进程；断言子进程不能继承后继续启动/serve，父进程仍可正常持锁，子进程失败不会误释放父进程锁。
- 如支持 Gunicorn，增加实际 Gunicorn preload/multi-worker 启动测试；如明确不支持，应在启动路径中检测并拒绝 fork worker，而不能仅靠文档要求用户不要使用。
- 对 `AMOS_GATEWAY_LOCK_PATH=off` 的 opt-out 做部署层硬拒绝或移除，避免部署配置误开后绕过默认进程隔离。

## 其他状态与边界

- 61 passed 是交付日志所载结果；本次复审未独立重跑。
- 固定交付 commit 的 push workflow runs 为空、combined status 为空：CI **BLOCKED / 无可验证运行记录**。
- PostgreSQL 集成仍为 PARTIAL；本次测试主要为 SQLite/HTTP 组合与进程启动测试，不构成 PG 验收。
- 跨主机多副本仍未由本地 flock 解决；必须继续保持单副本部署约束，直到 limiter/session 迁移到共享后端。
- 本 verdict 只针对 Gateway 审计修复 Revision 3，不推翻此前 Lane A/F/G 等已通过的限定范围 verdict，也不代表 Gateway 整体生产验收或 ChatGPT 平台连通。

## 授权边界

本轮仅复审非生产代码与测试证据。未授权生产部署、平台注册/Tunnel、真实身份签发、密钥注入、R11、M2-1B 或 Provider onboarding。
