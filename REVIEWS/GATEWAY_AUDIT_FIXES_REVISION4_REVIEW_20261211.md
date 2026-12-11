# Gateway 审计修复 Revision 4 独立复审

- 复审日期：2026-12-11
- 交付仓：`yspeng0366/amos-review-deliveries`
- 固定交付 commit：`39d762d6856abe24db60c1680dc0f9832555ddf5`
- 交付文件：`parallel/GATEWAY_AUDIT_FIXES_REPORT.md`
- 声明实现 SHA：`c15b923a1d619b8dd504736cba5d3471b4af8a53`
- Verdict：**PASS（限定范围）**

## 结论

Revision 4 关闭上一轮 GA-R3-1：pre-fork master 构造 Gateway 后，子进程不能把继承的 flock 状态误认为自己独占，也不能通过继承的 ASGI app 对外服务。实现同时移除了关闭单例锁的 `off` opt-out。

本轮源码和测试逻辑已按固定交付 SHA 检查。交付日志报告 A Rev1-4、F、G 与 Gateway 审计组合测试 **63 passed / 59.14s**；该测试输出由交付仓提供，本复审环境未独立重跑，因此将其标记为交付证据，而非独立复测结果。

## GA-R3-1 关闭依据

1. **锁所有者绑定 PID**：`Gateway._held_locks` 从仅保存 fd 改为保存 `(fd, owner_pid)`。同一路径再次构造时，如果当前 PID 与锁所有者 PID 不同，立即抛出 ValueError；子进程不会关闭继承的 fd，避免误释放父进程持有的 flock。
2. **请求级 fork guard**：ASGI app 增加 HTTP middleware，每个请求检查当前 PID 是否等于 `_lock_owner_pid`。父进程构造的 app 被 fork 子进程直接继承时，返回 503 `forked_worker_refused`，不会进入业务路由。
3. **移除锁 opt-out**：`AMOS_GATEWAY_LOCK_PATH=off` 现在构造期拒绝，不再允许通过环境配置静默关闭进程隔离。
4. **真实 fork 负向测试**：父进程先构造 Gateway 并持锁，再 fork 两个子进程。测试分别断言子进程重新构造 Gateway 被拒、继承 app 请求返回 503；随后由独立进程尝试同一锁，仍被拒绝，证明子进程失败没有释放父进程锁。
5. **并发 OAuth 测试隔离修正**：Lane A refresh 原子性测试的 fork worker 使用各自锁文件，避免把“继承父锁即可通过”误当成 Gateway 多 worker 合法启动。

以上覆盖了上一轮指出的核心 fork 继承路径，GA-R3-1 判定关闭。

## CI、PG 与部署边界

- 固定交付 commit 的 push workflow runs 为空，combined status 为空：CI **BLOCKED / 无可验证运行记录**。
- PostgreSQL 覆盖仍为 **PARTIAL**；本轮 63 passed 组合证据不能替代完整 PG 矩阵。
- 本地 flock 只约束同一主机；跨主机多副本仍不安全。共享 limiter/session 后端尚未实现，部署仍须维持单主机单 worker/单副本。
- 本轮没有真实 Gunicorn 服务进程级 E2E；但已用真实 `os.fork()` 覆盖父进程预构造、子进程继承锁和继承 app 两条关键路径。后续部署演练仍应纳入目标 ASGI server 的启动配置验证。
- 本 verdict 只确认 Gateway 审计修复 Revision 4 对 GA-R3-1 的限定修复，不等于 Gateway 全面验收、真实 ChatGPT 平台连通、跨主机高可用或生产发布。

## 授权边界

本轮仅复审非生产代码与测试证据。未执行生产部署、平台注册/Tunnel、真实身份签发、密钥注入、生产迁移、R11、M2-1B 或 Provider onboarding。
