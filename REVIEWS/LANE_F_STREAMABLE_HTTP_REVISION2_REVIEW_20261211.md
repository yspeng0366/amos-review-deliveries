# Lane F Streamable HTTP Revision 2 独立复审

日期：2026-12-11  
固定交付 commit：8b3c16c93e7143040d851c92439f1bbf052b0208  
实现快照 SHA（交付报告声明）：f1bb6b30e1e97a8986e0a4b66f89e6f185909674  
审查范围：`parallel/LANE_F_STREAMABLE_HTTP_REPORT.md` Revision 2、固定 SHA 下 Gateway 源码与 Lane F 测试、Gateway 全套测试输出、manifest。  
**Verdict：PASS（范围受限；F-1 至 F-4 全部关闭）。**

## 1. 结论摘要

Revision 2 对 Revision 1 的四项阻塞均给出可核对的代码和测试修复：

- F-1：默认强制 session ID 与协商后的 MCP protocol version；legacy stateless 仅显式 opt-in。
- F-2：GET SSE 注册 live subscriber，后续事件实时送达已打开的流；队列有界、断开清理。
- F-3：SSE initialize 响应包含 `Mcp-Session-Id`，客户端可使用该 ID 继续会话。
- F-4：Last-Event-ID 回放测试断言具体事件 ID 与 JSON-RPC payload，而非只命中 priming frame。

固定交付中的源码与测试逻辑支持上述结论。交付原始输出显示 Lane F 与 Gateway 回归套件共 **52 passed**。因此，Lane F Revision 2 在本次限定范围内可 PASS。

## 2. F-1：session 与协议版本强制 — PASS

检查 `Gateway._session()`：
- 默认无 session ID 返回 400 `missing_session_id`；
- 有 session ID、缺 protocol version 返回 400 `missing_protocol_version`；
- 不支持的 protocol version 返回 400；
- 支持但与该 session 协商版本不一致，返回 400 `protocol_version_mismatch`；
- 未知或其他 principal 的 session 返回 404；
- POST、GET、DELETE 均通过该校验路径；
- `stateless_compat` 默认 false，仅构造时显式启用才允许旧式无状态 POST。

测试 `test_f1_missing_session_or_version_rejected` 覆盖 POST/GET/DELETE 缺失 header、错误版本及正确组合；并确认失败 DELETE 不会终止会话。另有显式 legacy compatibility 测试。既有 Lane A 与 audit 测试 helper 改为先 initialize 再携带 session/version，未通过降低断言来规避新约束。

## 3. F-2：GET SSE live stream — PASS（Hub 事件源仍未接线）

检查实现：
- session 持有有界 subscriber queue（容量 100）；
- GET handler 先注册 subscriber，再获取 Last-Event-ID replay 快照，避免订阅与快照之间的事件丢失；
- replay 与 live queue 通过事件序号去重；
- `_emit()` 将事件追加到 replay buffer，并通过 `loop.call_soon_threadsafe` 投递到订阅者；
- 慢消费者队列满时丢弃最旧排队事件，限制内存；
- stream generator 在 finally 中注销 subscriber；
- DELETE 会向订阅者发送终止哨兵，关闭 live stream。

`test_f2_live_event_after_stream_open` 使用真实 Uvicorn TCP 服务，而不是仅依赖会缓冲流响应的 ASGI TestClient：测试先打开 GET SSE、读取 priming 行，再调用 `notify()` 发送事件，最后断言已经打开的流收到了该事件及序号，并断言断开后 subscriber 集合为空。

重要边界：`notify(sid, payload)` 目前是服务端事件投递 API，交付报告明确说明尚未接入 Hub 事件源。因此本项通过的是 Gateway 内部 live-stream 传输能力，不代表 Hub task/event 已能自动推送到 SSE。

## 4. F-3：SSE initialize session header — PASS

`_sse()` 支持写入 `Mcp-Session-Id`；POST initialize 在 SSE 响应模式下将 session ID 传入响应构造。测试断言响应 content type、header 中的 ID、ID 对应的服务端 session，以及使用该 ID + 协商版本继续调用 ping 成功。

## 5. F-4：Last-Event-ID replay 断言 — PASS

测试创建两条不同事件：
- event ID 1，JSON-RPC id 41；
- event ID 2，JSON-RPC id 42。

随后以 `Last-Event-ID: 1` 打开 GET stream，断言回放内容包含 event ID 2 与 JSON-RPC id 42，并明确断言不包含 event ID 1 与 JSON-RPC id 41。该断言不再可能仅凭 retry/priming 帧通过。

## 6. 测试与证据边界

- 交付原始输出 `evidence/lane_f_rev2_tests.txt`：**52 passed / 43.39s / EXIT=0**，其中 Lane F 专项 10 项通过；输出含 Starlette/httpx 与 multiprocessing fork 弃用警告。
- 本复审读取固定 SHA 下源码、测试、输出及 manifest；未在独立运行环境重跑 52 项。测试通过记为交付方原始证据，源码/断言则已独立检查。
- Manifest 列出了 Gateway 源码、Lane F 与关联回归测试、测试输出及报告 SHA-256；本次未对全部文件重新计算哈希，manifest 完整性仅记为交付方声明。
- 固定交付 SHA 的 GitHub Actions push workflow runs：0；combined status entries：0。**CI：BLOCKED / 未取得该 SHA 的 CI 绿灯证据。**
- 本轮未提供 PostgreSQL 实测。**PG：PARTIAL。**
- Gateway session 存储仍是进程内存：进程重启丢失，多 worker 不共享。粘性路由不能解决进程重启恢复；生产部署前必须引入共享/持久化 session store，或另行完成并明确批准的单 worker 架构约束。
- 未使用真实 MCP Inspector 运行时完成外部握手；Inspector 兼容性目前由协议形态测试证明，仍为 PARTIAL。
- 未验证真实 ChatGPT 平台连接、G0、Tunnel、生产身份发行或真实双向端到端链路。
- 交付声明为非生产改动；本复审未进行生产部署、密钥注入或生产状态变更。

## 7. 最终 Verdict

**PASS（范围受限）。F-1、F-2、F-3、F-4 全部关闭。**

| 验收项 | 结论 |
|---|---|
| POST/GET/DELETE session + protocol version 强制 | PASS |
| 默认关闭 stateless compatibility | PASS |
| GET SSE 在连接建立后接收新事件 | PASS（真实 Uvicorn 测试） |
| subscriber 有界队列与断开清理 | PASS（源码与测试证据） |
| SSE initialize 返回 session ID | PASS |
| Last-Event-ID 精确回放断言 | PASS |
| Hub 事件源接入 | 未实现 / 不属于本轮已完成项 |
| 真实 MCP Inspector | PARTIAL |
| Session 跨进程/重启持久化 | 未实现，生产前置 |
| 本固定 SHA CI | BLOCKED |
| PostgreSQL 验证 | PARTIAL |
| ChatGPT 平台及真实 E2E 连通 | 未验收 |

本 verdict 接受 Lane F Revision 2 对 F-1 至 F-4 的修复，不代表 Gateway 整体验收、真实 Inspector/ChatGPT 连通、Stage 6 E2E 完成或生产部署批准。
