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

## Revision 2（回应 REVIEWS/LANE_F_STREAMABLE_HTTP_REVISION1_REVIEW_20261211.md F-1~F-4）

实现 SHA: f1bb6b30e1e97a8986e0a4b66f89e6f185909674（实现仓 master，push 后 ls-remote 回读一致；含 rebase 到 Lane G Rev3 + Gateway audit fixes 之上，冲突仅构造参数合并）
状态: 非生产未改生产；真实 Inspector/ChatGPT 连通 PARTIAL/BLOCKED 不变；会话进程内存储（重启丢失、多 worker 不共享）仍为生产前置，粘性路由不等于恢复；CI 以实现仓 workflow 实际 run 为准，本报告不宣称 CI PASS；PG PARTIAL 不变。

- F-1 会话/版本强制: initialize 时把协商 protocolVersion 存入会话；其后 POST/GET/DELETE 缺 Mcp-Session-Id → 400 missing_session_id，缺 MCP-Protocol-Version → 400 missing_protocol_version，不支持 → 400，与协商值不一致 → 400 protocol_version_mismatch，未知/他人 session → 404。无状态 legacy 仅 Gateway(stateless_compat=True) 显式 opt-in，默认关闭。旧 Lane A/audit 测试 helper 改为先 initialize 带 session+version（不弱化断言）。
- F-2 GET 流真 live: 会话加 subscribers（有界队列 100，慢消费者丢最旧）；先注册订阅再取 replay 快照防丢事件，seq 去重；_emit/notify(sid,payload) 线程安全扇出（call_soon_threadsafe），断开 finally 注销，DELETE 终止时关流。测试用真实 uvicorn 服务器：开流读到 priming 后才 emit，事件到达已开流，断开后订阅者清空。注: notify 是服务端主动通知的投递 API，尚无 Hub 事件源接线，不冒充已接通。
- F-3 SSE initialize 带 Mcp-Session-Id 响应头（JSON/SSE 一致），测试以 Accept: text/event-stream initialize 后用返回 id 续会话。
- F-4 replay 测试真断言: 两条事件（id 1/2, jsonrpc id 41/42），Last-Event-ID=1 时解析流断言 id:2 + "id":42 在、id:1 + "id":41 不在（旧断言 retry 或 message 二选一已删）。

证据: evidence/lane_f_rev2_tests.txt 原始输出，Lane F 10 passed，Gateway 全套（F+A 四套+G+audit）52 passed；源码+测试 impl-snapshot/ 逐字节一致，清单 evidence/MANIFEST_LANE_F_REV2.sha256。
