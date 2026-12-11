# Lane F: Gateway MCP Streamable HTTP / SSE + Inspector 兼容

实现 SHA: 8ba3716070e361db01f510f0845715e95f2d3c1d（实现仓 master，push 后 ls-remote 回读一致）
状态: 非生产未改生产；CI BLOCKED/PG PARTIAL 口径不变（本泳道未宣称 CI 绿跑）；真实 ChatGPT 平台连通/G0/Tunnel 仍 BLOCKED。

## 改动（app/gateway.py，基于 Lane A Revision4 PASS 版）
- 会话: initialize 分配 Mcp-Session-Id；带未知/他人 session id 的请求 404（须重新 initialize）；无 session 的无状态调用保留兼容旧客户端。
- 协议协商: initialize 回显受支持的 protocolVersion（2025-06-18/2025-03-26/2024-11-05），不支持则回 2025-03-26；MCP-Protocol-Version 头非法 400。
- 内容协商: Accept 不含 json/event-stream/*/* → 406；Accept 只要 text/event-stream 时 POST 回 SSE 帧（id/event: message/data），否则 JSON。
- GET /mcp: SSE 流（retry priming + Last-Event-ID 回放缓冲事件 + 15s 心跳注释）；Accept 无 event-stream → 406。
- DELETE /mcp: 终止会话 204，未知会话 404。
- notifications/* → 202 空体。
- Origin 防 DNS rebinding: 默认只放行 localhost/127.0.0.1 Origin（Inspector 本地形态），可配 allowed_origins；无 Origin（非浏览器）放行。
- 认证不变: GET/DELETE 同样 Bearer 校验，ADMIN token 403，未认证 401 带 resource_metadata。

## 证据
- tests/test_gateway_lane_f.py 6 passed（原始输出 evidence/lane_f_tests.txt）：会话分配/协商、会话强制+DELETE、SSE 帧+回放、202/406、Origin/协议守卫、Inspector 握手全序列。
- 回归: Lane A 四套件 + Lane F 合跑 32 passed（26 旧 + 6 新），旧行为不破。
- 源码+测试进 impl-snapshot/ 与实现逐字节一致；清单 evidence/MANIFEST_LANE_F.sha256。

## 未冒充
- 未用真实 MCP Inspector 工具连过（本地无 Inspector 运行时），兼容性以协议形态测试证明，标 PARTIAL。
- 服务端主动通知（tools/list_changed 等）未实现，GET 流目前只有 priming/回放/心跳。
- 会话为进程内存储，多 worker 需粘性会话或外置存储，生产前置未做。
