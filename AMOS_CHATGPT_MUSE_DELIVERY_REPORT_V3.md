# AMOS ChatGPT ↔ Muse 双向集成 V3 交付报告

日期：2026-12-11。范围：规格与证据，未实施生产变更，未启动 R11 / M2-1B，未改生产 VPS/DB/Redis/容器/网络/凭据。

## 工作包完成状态

| 工作包 | 状态 | 说明 |
|---|---|---|
| A 仓库与生产取证 | PARTIAL | 容器/健康/端口/配置/哈希实查 PASS；生产无 git，git SHA/分支/部署记录 BLOCKED |
| B 源码依赖闭包 | PASS（快照）/ PARTIAL（构建） | 完整快照 102 文件、内部导入全解析无缺失、compile/import/OpenAPI 实测 PASS；无锁文件、未新建环境装依赖 |
| C 三身份与权限隔离 | PARTIAL | 设计完整（主文档 §2-§4、权限矩阵）；实现 NOT STARTED，现状单 ADMIN Bearer 为 FAIL 差距 |
| D Muse 领取回传协议 | PARTIAL | 设计完整（主文档 §5-§8、状态机）；实现 NOT STARTED |
| E API 合同 | PARTIAL | 14 接口合同 + 4 份 JSON Schema；实现 NOT STARTED |
| F MCP Gateway | PARTIAL / BLOCKED | 工具与网络方案设计完整，推荐 Secure MCP Tunnel；ChatGPT 平台支持未验证 BLOCKED |
| G 端到端测试方案 | PARTIAL | 验收 AT-01~30 + E2E 13 步 + PG-01~12、安全 ST-01~42 设计完成；执行 NOT STARTED，PG 集成与真实平台 BLOCKED |
| H 可观测性审计恢复 | PARTIAL | 设计完整；实现 NOT STARTED |
| I 实施顺序迁移 | PASS（计划） | 阶段 1-7 含输入/变更/Migration/测试/回滚/验收/风险；未执行任何阶段 |
| J 交付清单 | PASS | 本报告所列文件同 commit 提交 |

## 交付文件

- `AMOS_CHATGPT_MUSE_INTEGRATION_TECHNICAL_PLAN_V3.md`（873 行）：最终架构、三身份、认证选型（不透明 Token+服务端 HMAC 哈希）、owner 绑定、14 接口合同、租约/fencing、幂等、错误码、MCP Gateway、网络方案、审计恢复、实施/回滚/风险。
- `AMOS_CHATGPT_MUSE_SOURCE_EVIDENCE_V3.md`（737 行）：仓库身份、VPS 原始输出、87 文件哈希表、脱敏 compose/Caddy、导入图、路由行号、BLOCKED 清单。
- `AMOS_CHATGPT_MUSE_PERMISSION_MATRIX_V3.md`（221 行）：scope、20 行矩阵与服务端强制点、现状差距。
- `AMOS_CHATGPT_MUSE_TASK_STATE_MACHINE_V3.md`（209 行）：八个外部状态与现有内部状态映射（draft 仅内部）、22 条合法转换、租约回收、取消/超时/事务。
- `AMOS_CHATGPT_MUSE_ACCEPTANCE_TEST_PLAN_V3.md`（277 行）：环境分层、E2E 13 步、AT-01~30、PG-01~12。
- `AMOS_CHATGPT_MUSE_SECURITY_TEST_PLAN_V3.md`（259 行）：威胁模型、ST-01~42、统一 404 防枚举。
- `schemas/chatgpt-api-v1.json`、`schemas/muse-api-v1.json`、`schemas/result-envelope-v1.json`、`schemas/error-envelope-v1.json`：版本化合同。
- `source_snapshot/`（102 文件）：生产完整快照，真实目录结构，无秘密文件。
- `SOURCE_SHA256SUMS.txt`、`EVIDENCE_INDEX.md`、本报告。

## 已验证（PASS，有原始证据）

1. 6 容器 healthy（caddy 无 healthcheck），/health /ready 200，Hub 仅 127.0.0.1:8080，内部端口未暴露公网。
2. 快照与生产宿主机 87/87、api 容器内代码 48/48 逐文件 SHA256 一致；前置 src/ 18 文件一致但不完整，V3 已补齐。
3. Alembic 005、tasks 计数 0、Redis 需认证（NOAUTH）。
4. 内部导入闭包无缺失；compileall、import app.api（44 路由）、OpenAPI 导出（35 path）实测通过。
5. compose 凭据均为环境引用；快照密钥模式扫描无真实命中。

## 未验证 / BLOCKED

- 生产 git SHA、分支、精确部署时间与来源：/opt/amos 非 git、主机无 git。需实施阶段给镜像打 label 或部署写 VERSION。
- ChatGPT 工作空间自定义 MCP、写入工具、认证模式、Secure Tunnel、管理员批准：无平台证据，全部 BLOCKED，需用户侧实测。
- PostgreSQL 并发集成验收、真实端到端往返：接口未实现，NOT STARTED；PG CI workflow scope 既有 BLOCKED。
- Redis 直连 AUTH PING、MANUS_API_KEY 是否注入：未使用/未读生产凭据，PARTIAL。
- 依赖可复现构建：无锁文件，PARTIAL。

## 尚存风险

单 ADMIN Token 现状下任何外部接入都会越权，必须先落阶段 2 身份与 owner 再开 Gateway；外部执行 at-least-once 副作用无法由 DB 幂等消除，靠 execution_id 与外部幂等键收敛；ChatGPT 平台能力若不支持写入工具，方案需降级为轮询+人工触发，属架构级风险。

## 是否满足进入实现阶段条件

规格与证据层面：满足提交 ChatGPT 固定 SHA 独立审查的条件。生产部署条件：不满足——身份/owner/API/Gateway 均未实现，平台验证 BLOCKED。审查通过后按主文档阶段 1-7 另行立项，本交付不构成部署授权。

完成后暂停，等待 ChatGPT 独立审查。

---

## 修订版（NEEDS REVISION 响应，合同版本 1.0）

前置 SHA：`baf55918ad2e85801db1660497d6220041e7a858`。新 commit SHA 见交付汇报与 git log（文件无法自引用自身 commit）。
修改文件：主规格、权限矩阵、状态机、验收计划、安全计划、4 份 Schema、EVIDENCE_INDEX、本报告；新增 `AMOS_CHATGPT_MUSE_CONTRACT_CONSISTENCY_V3.md`。源码快照与原始生产证据未改写，`SOURCE_SHA256SUMS.txt` 不变。
修订关闭：P1-01~P1-08、P2-01~P2-03 全部关闭，明细见合同一致性报告 §3。
验证实测：Schema 解析 4/4、示例校验 21/21、负例拒绝 4/4、冲突词扫描全 0、AT/ST 与接口错误码全被 Error Schema 覆盖。PostgreSQL/MCP/E2E 未执行，不标 PASS。
状态表：合同一致性 PASS（设计层）；实现 NOT STARTED；ChatGPT 平台验证 BLOCKED；生产 git 基线 BLOCKED；其余 PARTIAL 项同上文。完成后暂停，等待 ChatGPT 对新固定 SHA 复审；不开发、不部署、不启 R11/M2-1B。

---

## V3.1 最终合同对齐（基准 d11cc18cc264e3ae51cf7286a00a9f7b6fde9cc8）

新 commit SHA 见交付汇报与 git log。修改：主规格、权限矩阵、状态机、验收/安全计划、四份 Schema、一致性报告、EVIDENCE_INDEX、本报告；新增 `contract_validation/validate_contracts.py` 与 `validation-result.json`。快照与生产证据未改。
关闭清单：ACK scope、取消语义、Progress 202、凭据过期 410、504 gateway_timeout、multipart 机器可读合同、Renew/Result 响应字段、draft 对外清理、AT/ST 逐项冻结、事件 actor_type 脱敏、可复现校验脚本——共 11 组，明细见一致性报告 §6。
实测：本地 `python3 contract_validation/validate_contracts.py` 51/51 通过（非 CI 证据）。剩余 BLOCKED：ChatGPT 平台 MCP 验证、生产 git 基线；NOT STARTED：全部功能实现、PG 集成、真实 E2E。完成后暂停等待最终复审，不开发不部署不启 R11/M2-1B。

---

## V3.1 最终合同收口（基准 28c13b6bfd8f6d6264f784dc06200e6e949ec86f）

本次只修复两处残余合同冲突：①主规格 §5.1 外部状态集合去除 draft（外部八状态 queued/claimed/running/succeeded/partial/failed/cancelled/timed_out；draft 明确仅 AMOS 内部状态，删外部 draft→queued 转换）；②一致性报告 P1-07 与 §4 补 504 gateway_timeout 并区分 Gateway 504 与 Hub 503、标注 AT-21/ST-38 覆盖。校验脚本新增 9 项语义检查（解析 §5.1 外部集合/映射表/转换段与报告 P1-07/§4，非全仓禁词扫描，历史记录保留）。
实测：本地 `python3 contract_validation/validate_contracts.py` total=60 PASS=60 FAIL=0，机器可读结果 `contract_validation/validation-result.json`；变异测试（临时副本把 draft 塞回外部集合）能正确 FAIL。GitHub Actions：仓库无 workflow，未实际执行，无 CI PASS 声明。PostgreSQL NOT STARTED、MCP 平台 BLOCKED、真实 E2E NOT STARTED。文档合同 PASS 不等于实现 PASS 或部署 PASS。原始生产证据与 source_snapshot 未改动。完成后暂停等待固定 SHA 复审。

---

## 状态机跨文档一致性修订（基准 119ab2483aa1c9593f83acf12b1f4edb4127ba3e）

外部八状态统一至状态机/一致性报告/本报告；draft 仅内部状态。校验本地 total=71 PASS=71 FAIL=0，含四类变异测试预期失败实测检出。GitHub Actions 无 workflow 未执行。PG NOT STARTED、MCP BLOCKED、真实 E2E NOT STARTED；合同 PASS 非实现/部署 PASS。快照与生产证据未改。暂停等待固定 SHA 复审。

---

## 最终取消语义收口（基准 a442bb0ffc007b3d7d595136df4dcb943f0fb875）

状态机 §8 唯一规则：queued HTTP 200 立即 cancelled；claimed HTTP 200 立即 cancelled、租约作废、fencing 递增；running HTTP 202、状态始终 running、cancel_requested 为事件+独立布尔标志而非任务状态、不新增第九个外部状态，Muse 确认或冻结超时规则强制后才转 cancelled，竞态按 §5.13 先提交者胜。校验新增 §8 语义检查与两类变异测试（可选取消中标记、cancelling 外部状态均预期 FAIL 且实测检出）。本地 total=75 PASS=75 FAIL=0。GitHub Actions 无 workflow 未执行，不伪称 CI PASS。生产证据与 source_snapshot 未改。暂停等待最终复审。
