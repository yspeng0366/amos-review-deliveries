# 全局集成验证报告（非生产）

日期：2026-12-11。实现 SHA：`617368a0d5fc0a0d89f5b97800ab65ddb3fc5031`（amos-hub-impl master，已推 origin 并 ls-remote 回读一致）。
基线：交付仓 master `eb0798b`（全套回归 Rev2 PASS 限定）。本轮只新增集成测试
`tests/test_integration_validation.py`（快照 `impl-snapshot/tests/test_integration_validation.py`），
未改任何生产代码路径。**非生产：未改生产、未注入 Manus Key、未部署、未接 Cue 真实调用。**

## 结论分段

| 段 | 结论 | 证据 |
|---|---|---|
| 身份/权限/审计 | PASS | 集成测试内：无凭据 401/403、muse 主体建任务被拒、admin audit-logs 非空 |
| Gateway 入口（OAuth PKCE+会话+七工具白名单） | PASS | 集成测试内真实 ASGI transport 进 hub（非 mock hub）；坏 token 401 |
| 任务中枢状态机（创建/认领/ack/progress/result） | PASS | 经 Gateway `amos_create_task` 建任务 → muse claim/ack/progress → artifact → result succeeded |
| 取消路径 | PASS | queued 取消终态+重复 409；running 取消 202 保持 running → cancel-ack cancelled |
| 租约过期/接管/410 | PASS | fencing token 递增、旧 worker result 被拒、过期 renew 410 |
| Artifact 哈希往返+属主隔离 | PASS | 上传 sha256 与本地一致；经 Gateway 下载 sha256 一致；他人主体任务/artifact 均 404 |
| PG 持久化 | PARTIAL | 本轮未重跑：隔离 PG 16.2 实例的二进制在 VM 重启后丢失（数据目录在、二进制不在），本轮集成链跑 SQLite 测试库。PG 证据沿用泳道 H Rev3 PASS（27 passed EXIT=0，实现 64dc9ef）；此后实现增量仅回归时序断言（733effe）与本轮测试文件，不触 PG 路径。整体 PG 仍 PARTIAL（既有限定不变） |
| 交付仓通道 | PASS | 本报告+evidence+manifest 推交付仓固定 SHA，门禁含远端回读（见下） |
| 真实 ChatGPT 平台连通（MCP 写入/隧道） | BLOCKED | 需 ChatGPT 工作空间侧配置与验收，未做；本轮 Gateway 仅本地 ASGI 实测。缺：平台侧 MCP 连接配置+真实会话验收 |
| Cue 真实闭环 | BLOCKED | 未注入 Manus Key（边界），L1 FAILED/L2–L5 UNVERIFIED 既有状态不变。缺：Key 注入授权+正式任务 API 实调 |
| 跨主机多副本 Gateway | BLOCKED | 单进程限流/会话内存，flock 只覆盖同机；既有限定不变。缺：共享限流/会话后端 |
| CI 独立核验 | PARTIAL | 私有实现仓 Actions 对复审方 404，既有 R18-R2 边界不变；CI 证据包见 evidence/ci/（run 48720321263 success 437 passed，REPORTED SUCCESS） |

## 实测证据

- 命令：`pytest -v tests/test_integration_validation.py tests/test_lane_e_e2e.py tests/test_gateway_lane_a.py tests/test_gateway_lane_f.py tests/test_gateway_lane_g_revoke.py tests/test_lane_c_identity_security.py`
- 结果：**35 passed**，EXIT=0（Python 3.12.3）。原始输出：`evidence/integration_validation_tests.txt`。
- Manifest：`evidence/MANIFEST_INTEGRATION_VALIDATION.sha256`（测试快照+原始输出逐字节校验）。
- 新测试在旧代码上：本轮为新增集成覆盖（无生产代码改动），不适用红绿回归；链路中任一段断裂（Gateway 转发、状态机、隔离）都会使对应断言失败。

## 诚实状态

整体 **PARTIAL**：本地端到端链（身份→Gateway→中枢→artifact→审计）实测 PASS；
PG 本轮未重跑（原因如上）、真实 ChatGPT 平台连通与 Cue 闭环 BLOCKED、跨主机多副本不支持。
不把本地 PASS 写成生产/平台验收。生产未授权，未改生产。
