# AMOS ChatGPT ↔ Muse 合同一致性检查 V3（修订版）

合同版本：**1.0**（schema_version / contract_version 统一 `1.0`）。
前置审查提交：`baf55918ad2e85801db1660497d6220041e7a858`，结论 NEEDS REVISION。
本检查是**设计合同一致性验证**，不是功能实现、不是端到端验收；PostgreSQL/MCP/E2E 均未执行（NOT STARTED/BLOCKED 不变）。
原始生产证据（SOURCE_EVIDENCE）与 `source_snapshot/` 未改写。

## 1. 检查范围

技术规格、权限矩阵、状态机、验收计划（AT-01~30、AT-E2E-01、PG-01~12）、安全计划（ST-01~42）、4 份 JSON Schema、MCP 工具表，逐项交叉核对路径/方法/字段/幂等键/scope/audience/错误码/示例。

## 2. 每个接口的唯一合同

| 接口 | 身份/scope | 请求要点 | 成功响应要点 | 幂等 |
|---|---|---|---|---|
| POST /chatgpt/v1/tasks | chatgpt / tasks:create | objective*、task_type*、title/requester/required_agents/payload/idempotency_key/deadline_seconds（体内） | 201（重放 200）task_id/status/task_type/deadline_at/idempotent_replay | principal_id+idempotency_key |
| GET /chatgpt/v1/tasks/{id} | chatgpt / tasks:read-own | — | 脱敏状态视图（无 payload/lease/fencing/他人 principal，含 cancel_requested） | GET |
| GET /chatgpt/v1/tasks/{id}/events | chatgpt / tasks:read-own | 分页 | 脱敏事件（detail 脱敏） | GET |
| GET /chatgpt/v1/tasks/{id}/result | chatgpt / tasks:read-own | — | 脱敏结果视图（无 lease_id/fencing_token/execution_id）；未终态 409 result_not_ready | GET |
| GET /chatgpt/v1/tasks/{id}/artifacts | chatgpt / artifacts:read-own | — | Artifact 元数据列表 | GET |
| GET /chatgpt/v1/artifacts/{id}/download | chatgpt / artifacts:read-own | — | 字节流 + X-Artifact-Sha256 | GET |
| POST /chatgpt/v1/tasks/{id}/cancel | chatgpt / tasks:cancel-own | reason? | queued/claimed→200 cancelled；running→202 cancel_requested 协作取消；终态 409 | 状态本身 |
| POST /muse/v1/tasks/claim | muse / tasks:claim | supported_task_types*、claim_request_id*、capabilities、max_tasks 1–10、wait_seconds 0–25 | 200 tasks[]（含 execution_id，Hub 生成；空为 []） | principal_id+claim_request_id |
| POST /muse/v1/tasks/{id}/ack | muse / tasks:claim | lease_id、fencing_token | 200 running | 同 lease 重放 200 |
| POST /muse/v1/tasks/{id}/renew | muse / tasks:execute | lease_id、fencing_token | 200 新 lease_expires_at | 到期只延不缩 |
| POST /muse/v1/tasks/{id}/progress | muse / tasks:execute | lease_id、fencing_token、message*、percent | 202 event_id；claimed 未 ack 为 409 | 事件追加 |
| POST /muse/v1/tasks/{id}/artifacts | muse / artifacts:write | multipart file/lease_id/fencing_token/idempotency_key*/content_type | 201（重放 200）artifact_id/sha256；413 超限、415 MIME | task_id+idempotency_key |
| POST /muse/v1/tasks/{id}/result | muse / tasks:execute | Result Envelope 1.0 全字段 | 200 终态 + idempotent_replay | execution_id+fencing_token+内容摘要 |
| POST /muse/v1/tasks/{id}/release | muse / tasks:execute | lease_id、fencing_token、reason? | 200 queued | 状态本身 |

认证统一：`audience=amos-hub`，以 principal_type（chatgpt/muse/admin）+ principal_id + scopes 区分；错误 audience 401。
服务端字段（Hub 生成、客户端不得覆盖，注入即 422）：principal_id/owner、lease_owner、lease_id、execution_id、fencing_token、claim_count、deadline_at、status。
E2E 唯一顺序：创建→claim→ack→执行→上传 Artifact→提交 Result 引用 artifact_id→Hub 原子终态→ChatGPT 查询下载；终态/租约失效后禁止上传。
取消：八个外部状态不变，cancel_requested 为事件+布尔标记；竞态以先成功提交事务为准；取消完成后旧执行者写入全拒。

## 3. 字段级冲突清单与修订（P1/P2 逐项关闭）

| 编号 | 修订前冲突 | 修订后唯一合同 |
|---|---|---|
| P1-01 | audience 三处不一致（amos-hub/amos-chatgpt/amos-muse） | 全部 amos-hub，ST-05 固定 401 |
| P1-02 | 创建幂等 Header vs 体内、deadline vs deadline_seconds、task_type 必填性 | 体内 idempotency_key；objective+task_type 必填；deadline_seconds→deadline_at；重放 200、同键异内容 409 |
| P1-03 | claim 字段名/max 上限、响应缺 execution_id | supported_task_types*/claim_request_id*/capabilities/max_tasks 1–10/wait_seconds 0–25；响应含 execution_id |
| P1-04 | Result schema_version "1" vs "1.0"、缺 lease_id、artifacts 对象数组、summary 上限 | 1.0；lease_id 必填；artifacts 为 ID 字符串数组；summary≤1000；output≤256KB（服务端字节校验） |
| P1-05 | artifacts:upload vs artifacts:write | 统一 artifacts:write；上传校验清单入 Schema 描述与规格 §5.10 |
| P1-06 | AT-13 running 即时终态 vs 协作取消 | AT-12/13/14 按协作取消重写；状态机/矩阵同步 |
| P1-07 | Error Schema 缺 413/415、错误码枚举不全 | 覆盖 400/401/403/404/409/410/413/415/422/429/500/503/504 及 payload_too_large/unsupported_media_type/gateway_timeout 等 code，含 code↔http 映射；503=Hub/依赖暂不可用，504=gateway_timeout（Gateway 调 Hub 超时），两者不混同 |
| P1-08 | ChatGPT 复用通用 Task Schema、结果原样返回含 fencing | 五类独立响应 Schema；状态/事件/结果/列表全部脱敏，无 lease/fencing/payload 原文 |
| P2-01 | E2E result 与 artifact 顺序两可 | 唯一顺序先 Artifact 后 Result（AT-E2E-01 步 8/9 互换并删两可注） |
| P2-02 | 幂等范围表述不一、同键异内容未定 | 四类幂等统一（见 §2 表），同键同内容重放、同键异内容 409 |
| P2-03 | 字段归属不清、scope 下划线/连字符混用 | 服务端字段清单冻结；scope 统一连字符（read-own/cancel-own） |
| 附带冻结 | 空 claim、重放状态码、非持有者错误码、owner 注入、终态重复取消等「二选一」 | 分别冻结为 200 []、200、404、422、409，AT/ST 同步 |

## 4. Schema 校验结果（实测，2026-12-11）

执行：Python jsonschema 4.26，Draft 2020-12。
- 四份 Schema JSON 解析：4/4 OK。
- 接口示例请求/成功响应 + Result/Error 示例校验：**21/21 通过**。
- 负例拒绝：Result 缺 lease_id、创建缺 task_type、claim max_tasks=11、ChatGPT 状态视图塞 fencing_token，均被拒绝（4/4）。
- 自动扫描：amos-chatgpt / amos-muse / artifacts:upload / read_own / cancel_own / Idempotency-Key / 裸 "deadline": 均为 **0**；amos-hub 出现 8 处。
- AT/ST 使用的 HTTP 码（400/401/403/404/409/410/413/415/422/429/503/504）与全部接口 errors 集合均被 Error Schema 覆盖，无未覆盖码；其中 504 gateway_timeout 由 AT-21（Gateway 超时）与 ST-38（错误信封含 504）覆盖，503 为 Hub/依赖暂不可用、504 为 Gateway 超时，明确区分。

## 5. 未解决问题

- ChatGPT 工作空间 MCP/写入/隧道支持：BLOCKED（平台未验证）。
- PostgreSQL 并发集成、真实 E2E：NOT STARTED（接口未实现）。
- 生产 git SHA/部署记录：BLOCKED（/opt/amos 非 git）。
- output 256KB 与 payload 大小为服务端字节校验，JSON Schema 本身无法表达，已在 Schema description 声明。
- 本报告所在 commit SHA 无法自引用写入本文件，以交付汇报与 git log 为准。

## 6. V3.1 最终对齐（基准 d11cc18，NEEDS REVISION 响应）

逐项关闭：①ACK scope 统一 tasks:claim（Schema/报告改齐主规格与矩阵）；②取消语义唯一规则入主规格 §5.13（queued/claimed 200 立即 cancelled、running 202 cancel_requested 协作取消、终态重复取消 409、竞态先提交者胜）；③Progress 成功统一 202（E2E 步 7 修正）；④凭据过期 410 credential_expired（矩阵认证顺序、ST-04；无效/撤销/audience 401）；⑤补 504 gateway_timeout 至独立与内嵌 Error Schema、code 映射、AT-21、ST-38；⑥Artifact multipart 改机器可读字段 Schema + OpenAPI 3.1 requestBody（task_id 仅 path、注入 422、零字节 422、413/415/410/409/404 分明）；⑦Renew 响应四字段、Result 响应含 completed_at+idempotent_replay、删「Envelope+lease_id」表述；⑧draft 仅内部、删 submit 公开路径与草稿模式、ChatGPT Schema 状态集去 draft；⑨AT-03/07a/07b/15a/15b/21/23/27/28/29 与 ST-04/08/09/14/15/16/21/22a/22b/23a/23b/24/25a/25b/28a/28b/31/32/34/36 逐项冻结，租约错误码统一表落地；⑩ChatGPT 事件只输出 actor_type，不暴露其他主体 principal ID；⑪新增可复现校验脚本 `contract_validation/validate_contracts.py`（纯标准库）与机器可读结果 `contract_validation/validation-result.json`。

实测（本地 python3，非 GitHub Actions）：**51/51 checks passed**，含四 Schema 解析、内嵌定义与独立定义一致、14 接口示例、multipart 约束与注入拒绝、504 映射、负例拒绝、冲突词扫描。PG/MCP/E2E 未执行，NOT STARTED/BLOCKED 不变。

## 7. 状态机跨文档一致性（基准 119ab24，NEEDS REVISION 响应）

外部状态唯一集合八个：queued/claimed/running/succeeded/partial/failed/cancelled/timed_out。状态机 §2 删除 draft 外部行、内部状态单独定义；§3.1/§3.4 九状态改八个外部状态；§3.2 validating/planned/approval_required 不映射为外部状态；§4 draft→cancelled 明确为 AMOS 内部管理操作、非外部协议；§5/§8 draft 标注内部边界。本报告与交付报告九状态表述已修正。校验脚本新增跨文档语义检查与四类变异测试（draft 入外部集合、§3.1 九状态、draft owner 可见行、draft 取消改外部 API 均预期 FAIL 且实测被检出）。本地实测 total=71 PASS=71 FAIL=0（非 GitHub Actions，仓库无 workflow 未执行）。PG NOT STARTED、MCP BLOCKED、真实 E2E NOT STARTED 不变。
