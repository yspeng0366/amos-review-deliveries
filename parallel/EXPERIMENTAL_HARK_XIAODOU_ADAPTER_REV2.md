# 小豆/Hark 自研实验车道适配器 Rev2（回应 r1 REVISE `acb1121`）

dispatch-gate PASS sha256:c64957c7688f。状态仍 **PARTIAL / 离线**：未登录、未发真实请求、未接 coordinator/registry/生产，能力全部 `verified=False`，正式 `BLOCKED_AGENTS` 不变。

## 1. 固定版本源码快照

- 实现仓 `amos-hub-impl` 分支 `agent/experimental-hark-xiaodou`，完整 commit **`048252500af95fa4caf78aaa4fd264e554caf361`**（r1 的 `97dc9ffcf1362ec3d5abd874705cd5e0c2189473` + 本轮 submit 并发锁与三项测试）。
- 快照入交付仓：`evidence/experimental_unofficial_snapshot.py`（`app/adapters/experimental_unofficial.py` 原文）、`evidence/test_experimental_unofficial_snapshot.py`（测试原文），哈希入 manifest。

## 2. 可复现测试记录

`evidence/experimental_hark_xiaodou_tests_rev2.txt`：完整命令、Python 3.12.3、pytest 9.2.0、收集清单（22 items 逐名）、**22 passed**。本轮新增三项直击 r1 点名：
- `test_concurrent_duplicate_submit_single_send`：8 线程并发同 task_id，transport 只调用 1 次，其余 7 个 `duplicate_submit_suppressed`（适配器新增 `threading.Lock` 包裹 submit）。
- `test_outcome_unknown_recovery_poll_only_no_resend`：transport 失败后 `collect_result` 只发 GET poll，永不重 POST。
- `test_session_value_not_in_exception_or_health`：transport 异常信息含 headers 时，结果 detail 与 health 均不含会话值。
既有覆盖：主号/未 pin 拒绝、无 transport/待登录 fail-closed 零调用、marker 精确匹配、marker 未见不成功、重复抑制、5xx/429/401 分流、session_file 0600、能力 unverified。

## 3. 单小号约束澄清

**每个平台各一个 disposable account，串行使用**：Hark 一个小号、小豆一个小号，互不共用身份；各自独立 `account_label` pin、独立 session_env/session_file 凭据隔离；同一时间只登录/派发一个平台。主号完全排除（构造期拒绝 `account_kind != disposable`）。真实登录步由用户本人完成，登录与真实派发仍须后续单独授权，本交付不构成授权。

## 4. Manifest 校验

`evidence/MANIFEST_EXPERIMENTAL_HARK_XIAODOU_REV2.sha256` 覆盖报告、两份源码快照、测试记录；`sha256sum -c` 完整输出 `evidence/experimental_hark_xiaodou_rev2_hashcheck.txt` 全 OK。
