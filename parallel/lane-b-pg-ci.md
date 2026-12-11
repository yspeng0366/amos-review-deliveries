# Lane B PG/CI 交付（2026-12-11，非生产）

实现 SHA: 0aaaed1aa8730544f948ac2a4b02098f5bfc9315（push ls-remote 一致）

## 补齐
1. PG 故障注入 `tests/test_p0c2_pg_bound.py`（源码 parallel/lane-b/）：PG 行锁竞争下上传/下载超时失败审计有界、audit_written=false。
2. integration 20测：历史 errors 为 PG 环境缺失 fixture 连接错误；真失败仅过期硬编码 alembic 005，改动态 head 断言。
3. Rev6 全 PG 矩阵：test_p0b/p0c/p0c2_postgres + pg_bound 首跑 4 passed/1 flake（并行负载 Internal Server Error），单跑 p0c2 1 passed；pg_bound+integration 合跑 22 passed（一次时序 flake 4.31s>4s，重跑过）。
4. ci.yml 补 AMOS_PG_ADMIN_URL + AMOS_ALLOW_DESTRUCTIVE_TEST_DB（parallel/lane-b/ci.yml.txt）；workflow 仍未入库，token 无 workflow scope，CI BLOCKED 不变。

## 状态
PG PARTIAL（本地 PG16.2 临时环境，非 CI 证据）；CI BLOCKED（唯一卡点 workflow scope，用户二选一解锁）。未改生产。

## Revision 2（强模型）
实现 0a84d51cc31be359d2c09247014e0f4fb7435087
1. CI 环境变量：补 AMOS_PG_TEST_ALLOW_RESET=YES（缺它 integration fixture 在 CI 必 raise）；ci.yml.txt 与实现仓 .github/workflows/ci.yml 一致。workflow 入库仍 BLOCKED（token 无 workflow scope）。
2. 消除 sleep 时序：FaultS3 加 get_started Event，下载锁竞争改事件等待（原固定 sleep 0.3）；上传改 deadline 轮询；abort 清理改轮询等待；预算 2s→4s、bound 断言改 load-tolerant（锁持有至返回，无界等待会挂到 join 超时，bound 仍证明 fail-closed）。负载 avg 6-9 下复现过旧 flake。
3. 可复现证据 evidence/lane_b_rev2_tests.txt：Python/pytest 版本+负载+pg_bound 两轮 2 passed（elapsed 6.37/5.00、6.86/5.03）+integration 20 passed，PG16.2 本地临时环境。
CI BLOCKED、PG PARTIAL 不变，未改生产。

## Revision 3
实现 061eb2f3eb48f6e6bebc61078baac962f0a30935（ls-remote 回读一致）
1. B2-REV2-1 时限语义：预算计时边界=上传 multipart form 接收后 proc_start / 下载 handler 入口，覆盖 storage+audit flush/commit；cleanup delete 上限 0.5s、audit 过期后 1ms lock_timeout 无新 allowance（app/p0c_artifacts.py 快照可查）。可区分测试：budget 6s、storage stall 24s，断言 elapsed<12s（stall/2；等 stall 自然结束必 ≥24s）。本地 PG16.2 实测 upload 9.29/7.65、download 6.74/7.19，2 passed。audit lock 下 audit_written=false、spool/object/multipart 清理、无锁 exactly-once（baseline 计数）均保留。负载 flake 如实记录 evidence。
2. B2-REV2-2 CI 可核验：仓 yspeng0366/amos-hub-impl，run 48710369593，workflow ci，head 27ba32d4867c89fd646a6d7f5cc95e9473a031f4，conclusion success，job test（postgres:16 service，step "tests (sqlite unit + postgres integration)"，390 passed 1 skipped），URL https://github.com/yspeng0366/amos-hub-impl/actions/runs/48710369593 。本轮 head 061eb2f 触发 run 48713685224：413 passed/11 failed，失败全为 Lane D registry/coordinator 测试（非 Lane B），如实 PARTIAL 不称 CI PASS。
3. B2-REV2-3 快照：impl-snapshot 含 test_p0c2_pg_bound/rev3/rev2/pg_guard/app/p0c_artifacts.py；实际 workflow 导出 parallel/lane-b/ci-actual.yml（测试密码脱敏）。
证据 evidence/lane_b_rev3_tests.txt，清单 evidence/MANIFEST_LANE_B_REV3.sha256。非生产未改生产，PG PARTIAL（本地临时 PG16.2+CI service），CI PARTIAL（见上）。

## Revision 4
实现 64dc9ef2b995bd9788427f6163755853b7290d5a（push 回读一致）
B-R3-1 关闭：删除 12s 断言。服务端 503 detail.timing 返回阶段耗时（proc_start→exceeded→cleanup/audit→响应）；严格断言 to_exceeded≤6.75（预算6+put-join宽限0.5+调度eps0.25）、cleanup_audit≤0.75（delete 硬 bound 0.5 改 daemon 线程 join、audit 过期 1ms）、server_process≤7.25。客户端总耗时仅记录（含预算外 receive/auth）且 <24s stall。
PG16 实测 2 passed：upload lock client8.52/server7.03/to_exceeded6.50/cleanup0.53；upload no-lock 7.68/7.086/6.502/0.584；download lock 6.68/6.073/6.056/0.016；download no-lock 7.04/6.009/6.0/0.009。证据 evidence/lane_b_rev4_tests.txt，清单 evidence/MANIFEST_LANE_B_REV4.sha256。CI/PG 状态如实 PARTIAL（当前 head CI run 待回填/以 Actions 为准，不以旧绿灯替代）。非生产未改生产。
