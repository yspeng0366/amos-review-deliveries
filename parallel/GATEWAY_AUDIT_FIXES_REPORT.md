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
