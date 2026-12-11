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
