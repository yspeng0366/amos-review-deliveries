# AMOS 安全/故障测试矩阵（并行 G，只读整理）

日期：2026-12-11。依据：交付仓 `AMOS_CHATGPT_MUSE_SECURITY_TEST_PLAN_V3.md`（ST-01..42）、
`P0C2_DELIVERY_REPORT.md`（Rev5）、实现仓 `~/workspace/amos-hub-impl/tests/` 测试名映射。
状态纪律：PASS 须可重复证据；SQLite≠PG；设计≠实现；未跑标 PARTIAL/BLOCKED/NOT RUN。
当前阶段事实（2026-12-11 12:15 CST 修订，泳道 I Rev2）：P0-B PASS、P0-C1 PASS、P0-C2 Rev6 **PASS 限定范围**（Rev5 REVISE 为历史轮次）；泳道 A Gateway Rev4 PASS 限定范围、泳道 G /revoke REVISE（confidential-client 认证未实现）、泳道 F Streamable HTTP 已交付待复审；CI 已解锁并有真实绿跑：实现仓 `yspeng0366/amos-hub-impl` workflow `ci` run `48710369593`，head `27ba32d4867c89fd646a6d7f5cc95e9473a031f4`，conclusion success（交付方报告证据，复审方未能独立核验私有仓 run——reviewer-unverified）（job test，含 PG integration 步）；但其后 head（1d2a6ea/1bcd2df/8ba3716/0a84d51）run 均为 failure，当前 HEAD 未绿，不得称当前 CI PASS；PG PARTIAL、真实 MinIO Rev2 场景 PASS（有 multipart 分页限制注记）。

## 1. 身份隔离与越权（ST-01..20, 26..28）

| 域 | 用例 | 已有证据（测试） | 状态 | 缺口 |
|---|---|---|---|---|
| 认证 | 无/错/撤销/过期410/audience/轮换 ST-01..05,10 | `test_p0b_identity.py::test_expiry_410_revoke_rotate_admin_create_for`、`test_bootstrap_once_and_isolation_idor` | 已覆盖（P0-B PASS） | PG 真实环境复跑 PARTIAL |
| scope/类型 | ChatGPT/Muse scope、类型串用、ADMIN 入 Gateway ST-06..09,15,16 | `test_scope_minimal_reason_and_rejection_audit`、`test_read_write_scope_separation`、`test_admin_coverage_and_bidirectional_replay_and_old_bypass_closed` | 已覆盖（P0-B PASS）；ST-09 Gateway 侧 NOT RUN | Gateway 隔离实现已建（A Rev4 PASS 限定），真实平台侧 ST-09/41 仍 BLOCKED |
| Owner/IDOR | 查/下载/取消他人、枚举、列表隔离 ST-11..14,17,18 | `test_bootstrap_once_and_isolation_idor`、`test_muse_lease_artifact_read`、C2 `test_seven_tuple_matrix` | 已覆盖 | 枚举时序侧信道未测；PG 复跑 PARTIAL |
| 幂等隔离 | 他人 key 独立、同人重放 ST-19,20,24 | C1 `test_claim_basic_idempotent_and_validation`、C2 `test_idempotency`、P0-B 双向重放 | 已覆盖 | — |
| 字段注入 | requester 伪造、owner 注入、multipart task_id ST-26,27,28b | C2 `test_content_matrix`/`test_basic_claimed_running_download_result`（422 注入） | 已覆盖 | requester 显示字段专项断言建议补 |
| Artifact 绑定 | 向他人/未领取任务上传 ST-28a | `test_seven_tuple_matrix`、`test_transfer_syncs_owner` | 已覆盖 | — |

## 2. 租约与 fencing（ST-21..25, 35）

| 用例 | 已有证据 | 状态 |
|---|---|---|
| 旧 fencing 全动作 409 / 过期未接管 410 / 非执行者 404 / 错 fencing 409 | C1 `test_ack_renew_progress_result_flow_and_matrix`、`test_expiry_reclaim_410_and_deadline`、`test_release_replay_and_max_claims` | 已覆盖（C1 PASS） |
| 终态重放 409、终态上传 409 | C1 cancel/result 矩阵、C2 七元组矩阵 | 已覆盖 |
| 接管竞态、scanner SIGKILL、双进程过期接管 | C1 Rev2–5 证据；PG-29a/b 真双进程（Rev2） | 已覆盖；PG 整体 PARTIAL |
| 回收器外部操作前租约复核、generation fencing | C2 Rev2 `test_reclaim_gate_*`、`test_reclaim_orphan_and_fencing` | 已覆盖（Rev2 接受） |
| transfer 清 lease+fencing+1、owner 同步 | P0-B `test_transfer_invalidates_lease`、C2 `test_transfer_syncs_owner` | 已覆盖 |

## 3. 审计与失败关闭

| 用例 | 已有证据 | 状态/缺口 |
|---|---|---|
| 成功+拒绝均审计、匿名指纹、reason 校验 | `test_scope_minimal_reason_and_rejection_audit`、P0-B 审计报告 | 已覆盖（P0-B PASS） |
| audit_outbox 事务性、崩溃恢复、SIGKILL | C1 `test_audit_outbox_written`、P0-B outbox 报告、真实 SIGKILL 证据 | 已覆盖 |
| 审计写失败失败关闭 503 | 合同要求；C2 下载审计异常→503 `audit_unavailable`（Rev5） | PARTIAL：各敏感操作逐项注入未全覆盖，建议矩阵化 |
| 超时分支审计有界、`audit_written=false` 明示 | Rev4 `test_upload/download_timeout_audit_bounded_under_db_lock` | 已覆盖（Rev4 接受） |
| busy_timeout 全路径恢复、连接池不污染 | Rev5 `test_busy_timeout_restored_all_paths`、`test_pooled_connection_*` | 已覆盖（Rev5） |
| 恢复双重失败废弃连接 | Rev6 `test_double_reset_failure_discards_connection`、`test_double_reset_failure_pending_rollback_discards` | C2 Rev6 聚焦修复 PASS 限定范围（原 C2-I1-R5 已关闭）；全套/PG 仍 PARTIAL |
| 枚举失败 fail-closed（对象/multipart 分页） | Rev2 `test_minio_object/multipart_enum_fail_closed`、`test_reclaim_enum_failure_fail_closed` | 已覆盖；真 MinIO multipart continuation 服务器限制注记 |
| fencing DB 故障 fail-closed | `test_r11_faults.py::test_fencing_fail_closed_on_db_failure` 等 | 已覆盖（旧线，注意与 P0 线口径区分） |
| 凭据不落日志/响应、secret_ref 失败关闭 ST-36,37 | `test_m21de_credential_security.py` 全组 | 已覆盖（旧线）；P0 审计日志 Token 全量检索建议补跑留证 |

## 4. Artifact 内容与故障注入（ST-29..34, 38..40）

| 用例 | 已有证据 | 状态 |
|---|---|---|
| 超大 413/50MB 边界、MIME 魔数 415、零字节 422、文件名净化、路径穿越 404 | C2 `test_content_matrix`、`test_50mb_boundary`、`test_filename_header_and_corrupt_download` | 已覆盖 |
| 认证先于 body、存储故障清理 | `test_auth_before_body_and_storage_fault` | 已覆盖 |
| 流式内存界（50MB/并发） | Rev2 `test_http_memory_bound_50mb_and_concurrent` | 已覆盖 |
| 上传/下载硬截止、存储卡死、multipart 共享截止、trickle | Rev3 `test_storage_write/read_stall_*`、`test_multipart_parts_share_one_deadline` | 已覆盖（Rev3 接受） |
| idle/慢滴/断连/总截止清理 | Rev2 `test_http_idle_and_slow_drip_and_disconnect_cleanup` 等 | 已覆盖 |
| 错误信封不泄露 ST-38、限流 429/恢复 ST-39,40 | C1 `test_long_poll_and_rate_limit`；错误信封合同校验 | PARTIAL：ST-38 全状态码样本包、限流身份隔离对照建议补 |
| 哈希不一致 ST-33 | 合同未要求客户端声明则 N/A | 待确认口径 |

## 5. 未覆盖 / BLOCKED 清单（落地前必补）

1. **Gateway 平台侧** ST-09/41/42：隔离实现 PASS 限定范围，L4 真实平台连通仍 BLOCKED——最大缺口。
2. **CI**：旧 head 27ba32d 真实绿跑（run 48710369593），当前 HEAD run failure，未绿。
3. **PG** PARTIAL：需隔离 PG 全矩阵复跑（身份/租约/Artifact/锁竞争），SQLite 证据不冒充。
4. **审计失败关闭矩阵化**：每个敏感操作注入审计故障断言 503+无副作用。
5. **ST-38 错误样本包**、ST-17 枚举时序、ST-36/37 P0 线全量检索留证。
6. **E2E 三次真实双向**（含 Artifact 下载、取消场景）：未开始，依赖 Gateway+Cue 正式接入。
7. C2 Rev6 已 PASS 限定范围；全套 PARTIAL/PG PARTIAL 限制保留，不得扩大表述。

## 6. 证据索引

- 计划正本：`amos-review-deliveries/AMOS_CHATGPT_MUSE_SECURITY_TEST_PLAN_V3.md`
- P0-B：`P0B_SECURITY_TEST_REPORT.md`、`P0B_AUTH_ROUTE_MATRIX_V2.md`、outbox/transfer 报告组
- C1：`P0C1_REVISION5_DELIVERY_REPORT.md`；C2：`P0C2_DELIVERY_REPORT.md` + `evidence/p0c2_rev*_*.txt`
- 测试代码：`amos-hub-impl/tests/test_p0b_identity.py`、`test_p0c_claim.py`、`test_p0c2_*.py`、`test_r11_faults.py`、`test_m21de_credential_security.py`
