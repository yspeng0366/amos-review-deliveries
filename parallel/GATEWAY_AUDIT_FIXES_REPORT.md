# Gateway OpenCode 审计中危修复

- 实现 SHA: 2edc28972e4e82ecfabca3e5a2453d0d48fc0c74
- 状态: 非生产，未改生产；CI/PG 状态以各自泳道 verdict 为准，本报告不宣称。

## 修复（OpenCode 审计 3 条中危）
1. 请求体大小前置：`_read_limited` 先查 Content-Length 超限直接 413，再流式限读硬上限（chunked/谎报长度同样截断）。/mcp 上限 256KB，OAuth 表单（/token、/revoke、/authorize/consent）上限 64KB，表单改限读后 parse_qs 解析。
2. OAuth 限流：/authorize、/authorize/consent、/token、/revoke 加 per-IP 滑动窗口限流（默认 60/min，`oauth_rate_per_min` 可调），/token 与 /revoke 认证后另加 per-client 限流；超限 429 + Retry-After: 60，检查在 code/token 处理之前。
3. /mcp token 复验：读体完成后、派发前重新 validate token（撤销/过期在慢速上传期间生效），principal 不一致同样 401；ident 用复验结果刷新。

## 证据
- 新测 tests/test_gateway_audit_fixes.py 3 passed（超大体 413、OAuth 三端点 429、撤销/过期后派发 401）。
- 合跑 Lane A Rev1-4 + F + G + 新测：45 passed，原始输出 evidence/gateway_audit_fixes_tests.txt。
- 源码 impl-snapshot/app/gateway.py，清单 evidence/MANIFEST_GATEWAY_AUDIT_FIXES.sha256。

## Revision 2（复审 57718fa + 6bf1cb3 阻塞修复）
- 实现 SHA: cabcdaf45023ab79cb7c21af762b5fee62c5e651（基线 da31a95 有界限流 + 本提交竞态补强）
- 限流键有界：BoundedSlidingWindow 硬上限 rate_max_keys=4096；过期键 prune 删除空 deque；表满未过期时新键 fail-closed 429（不淘汰活跃键防绕过）；per-client 键只对已注册 client_id 建立——/authorize 先 per-IP、参数验证通过后才 per-client，/token//revoke 未知 form client_id 不铸键。per-principal 限流同受上限约束。
- 多 worker 约束：限流/session 为单进程内存，Gateway 构造期强制 workers==1（参数或 AMOS_GATEWAY_WORKERS），>1 直接 ValueError 拒绝启动；部署必须单 worker（如 uvicorn --workers 1），多 worker 须先接共享限流后端——未实现，不宣称。
- GA-R3-1：确定性 ASGI 竞态测试——入口认证通过后 body 流暂停、暂停期撤销、恢复读取断言 401、Hub 未派发、无孤儿 session；复验已移到 session 创建之前。
- 证据：新测 8 passed；合跑 A Rev1-4+F+G+审计 57 passed，evidence/gateway_audit_rev2_tests.txt；清单 evidence/MANIFEST_GATEWAY_AUDIT_REV2.sha256。

## Revision 3（复审 341f83a GA-R2-1 修复）
- 实现 SHA: 09ff95da5ec4f54cfbeaeca4056f1c22c58e79e0（基线 cabcdaf）
- 问题：Rev2 只校验声明值，`uvicorn --workers 4` 且未设 AMOS_GATEWAY_WORKERS 时默认 1 全部放行。
- 修复三层 fail-closed（代码不自动识别服务器 worker 数，如实标注）：
  1. 显式声明必填：workers 参数或 AMOS_GATEWAY_WORKERS 缺失/空/非整数/!=1 全部构造期 ValueError，未知拓扑不再默认单 worker。
  2. 进程单例 flock（默认开，AMOS_GATEWAY_LOCK_PATH）：同机第二个 OS 进程构造 Gateway 直接拒绝；启动 grace 期（默认 1.5s）pid 注册表检测同时多进程 spawn，`uvicorn --workers 2` 全部 worker 拒绝、无一成功 serve（supervisor 可能 respawn，但持续拒绝）。同进程重构复用已持锁。
  3. 唯一支持入口 app/gateway_main.py：硬编码 uvicorn workers=1、无 --workers 选项、额外参数拒绝；app/gateway_app.py 供 CLI 形态，构造同样 fail-closed。
- 边界如实：flock 只覆盖单机；跨机多副本仍禁止，须共享 limiter/session 后端（未实现）。单 worker 是当前部署前提。AMOS_GATEWAY_LOCK_PATH=off 为显式 opt-out，部署不支持。
- 测试新增 4：未声明/空/非整数 fail-closed；真实双进程第二进程拒绝；真实 uvicorn --workers 2 启动级负向（无成功 serve + 拒绝日志）；gateway_main 固定 workers=1 且拒参数。保留有界限流与 GA-R3-1 竞态测试。
- 证据：合跑 A Rev1-4+F+G+审计 61 passed，evidence/gateway_audit_rev3_tests.txt；清单 evidence/MANIFEST_GATEWAY_AUDIT_REV3.sha256；源码 impl-snapshot/app/{gateway,gateway_main,gateway_app}.py + impl-snapshot/tests/{test_gateway_audit_fixes,conftest}.py。
- 状态：非生产未改生产；CI BLOCKED、PG PARTIAL 如实不变。

## Revision 4（复审 09208e7 GA-R3-1 fork 继承锁修复）
- 实现 SHA: c15b923a1d619b8dd504736cba5d3471b4af8a53（基线 09ff95d）
- 问题：pre-fork server（Gunicorn preload）master 先构造 Gateway 持 flock 再 fork，子进程继承 flock fd 与 `_held_locks`，不重新竞争锁、限流/session 内存已分离，多 worker 仍可 serve。
- 修复：
  1. `_held_locks` 记录 (fd, owner_pid)；同路径已持锁但 `os.getpid() != owner_pid`（fork 继承）构造期 ValueError fail-closed。子进程不关闭继承 fd（关闭任一 duplicate 会释放父进程 flock）。
  2. 请求级 fork guard 中间件：实例在父进程构造、fork 后子进程直接 serve 时，pid 与 `_lock_owner_pid` 不一致一律 503 `forked_worker_refused`，不依赖子进程重构。
  3. 移除 `AMOS_GATEWAY_LOCK_PATH=off` opt-out：显式 off 构造期 ValueError，部署配置误开不能绕过进程隔离。
  4. Lane A Rev4 并发 refresh 测试的 fork worker 改各自 lock 文件（该测目标是 OAuthStore 原子性；此前靠继承父锁放行，正是本漏洞）。
- 测试新增 2：真实 fork 双子进程——子进程构造被拒（fork）+ 继承 app serve 503，父锁在子失败后仍有效（独立进程构造仍被单例锁拒绝）；lock_path=off 被拒。
- 证据：合跑 A Rev1-4+F+G+审计 63 passed，evidence/gateway_audit_rev4_tests.txt；清单 evidence/MANIFEST_GATEWAY_AUDIT_REV4.sha256。
- 边界如实：flock 只覆盖单机；跨机多副本仍禁止，须共享 limiter/session 后端（未实现）。非生产未改生产；CI BLOCKED、PG PARTIAL 不变。
