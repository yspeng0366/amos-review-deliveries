# 泳道D Cue 准备：R10.3 Fix3 复审准备 + Adapter 验证 + 注入脚本审计（2026-12-11）

状态：未注入 Key、未调用真实 Manus、未改生产。Cue 仍 unverified，L1 FAILED、L2–L5 UNVERIFIED。

## 注入脚本审计（VPS 只读取回，/root，700）
- `amos-cue-inject.sh` 170 行 sha256 a6a85010…ca39d；`amos-cue-verify.py` 530 行 sha256 57a75488…aa2c41。bash -n / py_compile 通过，脚本内无硬编码 Key。
- inject：隐藏读入、Key 只走 stdin（不进 argv/env/历史/日志/临时文件）、.env 类型/owner/mode/符号链接检查、O_NOFOLLOW 防 TOCTOU、原子替换 600+fsync、重复定义拒绝、备份 600、只重建 api+worker、健康 60s、verify exit3 自动回滚 / exit4,5 保留配置待恢复、--rollback 路径齐。
- verify：状态机 intent→provisional→submitting→planned→done|failed 原子持久化+flock；marker 先落盘再翻 PROVISIONAL；submitting 不确定一律 outcome_unknown 永不自动重 POST；definitive reject 白名单（401/403/422/201-blocked）；验收须 DB 证据（恰 1 delivered turn + 1 completed dispatch + 结果 marker）；终局失败 revert 注册表并回读，revert 失败明示不假报。
- 命名差异：脚本头注释标 R3，与台账「R10.3 Fix3」口径不一致，复审时以 sha256 锁定版本为准，建议统一标注。

## Adapter 验证（本地假传输）
- 实现仓 HEAD c985a1d，`tests/test_manus_adapter.py + test_adapters.py` **50 passed**（5.27s）。覆盖 BaseAdapter 全接口与错误映射；真实 Manus 未调用。

## 复审准备清单（给 ChatGPT）
1. 锁定两脚本 sha256（上）复审，重点：Key 通道、原子替换、回滚分级、outcome_unknown 不重派、DB 恰好一次证据。
2. 复审 PASS + 用户批准后，用户本人 VPS 注入（新 Key 名 amos-vps，与连接器分开）。
3. L1 绑定→L2 派发→L3 回收→L4 异常（错 Key/429/取消/SIGKILL）→L5 三次 E2E，口径见 cue-adapter.md。
- 当前阻塞：脚本独立复审未过、生产注入未授权。今日到「一键注入就绪」为止。

## Revision 1 补交（2026-12-11，REVISE 证据链修复）
- 脚本原文入仓：`lane-d/amos-cue-inject.sh`（170 行，sha256 a6a850105f8607e7bee98eae2f893e548e71509fe084095be3e0ed87328ca39d）、`lane-d/amos-cue-verify.py`（530 行，sha256 57a754889dfbdec45e5920ebd47eef7acb466e57083c6e364d6e3c7b89aa2c41），VPS 只读取回，与上文锁定哈希一致。
- 入仓前扫描：无硬编码 Key（仅变量插值写 MANUS_API_KEY=），bash -n / py_compile 通过。
- Adapter 源码 `impl-snapshot/app/adapters/`（5 文件）与 50 测源码 `impl-snapshot/tests/test_manus_adapter.py + test_adapters.py` 已在仓，与实现仓 HEAD 22b88eb 逐字节一致（cmp 验证）。
- 原始输出 `evidence/lane_d_adapter_tests.txt`：Python 3.12.3 / pytest 9.2.0，50 passed 重跑。
- 清单 `lane-d/MANIFEST_LANE_D_REV1.sha256`。
- 状态不变：未注入 Key、未调用真实 Manus、未改生产；脚本独立复审+生产注入授权仍为阻塞。

## Revision 2（2026-12-11，Rev1 REVISE 三阻塞修复）
- **D-REV1-1 provisional verified**：provisional/configured 改 `submit.verified=false`（机器可读）；`set_registry` 硬守卫：verified=true 只许 final healthy、healthy 只许 verified=true，调用方纪律不再是唯一防线。回归测试断言全流程每个中间注册表快照 verified 恒 false、仅最后 (healthy,true)。
- **D-REV1-3 注册表非原子**：Hub 无原子操作，改安全顺序——降级/provisional 先 PUT verified=false 再 POST status；升级先 POST status、verified=true 最后写（commit point），PUT 失败自动补偿 status 回原值。任一请求失败中间态恒 verified=false，rerun 幂等重断言恢复（verified_ready resume）。逐请求失败注入测试覆盖。
- **D-REV1-2 脚本行为测试**：新增 `lane-d/tests/test_lane_d_verify.py` + `test_lane_d_inject.py` 共 **28 passed**（原始输出 `evidence/lane_d_rev2_script_tests.txt`）。verify：内存假 Hub+失败注入（provisional/promotion/revert 各步失败、outcome_unknown/malformed 永不重 POST、planned/verified_ready 恢复、终局失败 revert、DB 证据失败阻断升级、状态原子落盘 600+崩溃保旧、非法 child id 不进 subprocess、Key 不进日志）。inject：临时目录+stub docker/curl/sleep/date/verify（Key 只走 stdin、不进子进程 argv/env/日志、symlink/重复定义/弱 Key 拒绝、备份碰撞不覆盖、compose/健康超时/verify exit3 回滚、exit4/5 保配置、--rollback+symlink 源拒绝、不可写目录 replace 前失败保原件）。
- inject 为隔离测试参数化路径/owner（环境变量，默认即生产路径 /opt/amos、root、127.0.0.1:8080，生产调用不得设置）；备份同秒碰撞改唯一后缀不覆盖；writer mkstemp 失败归入 exit11 原件不变。两脚本头标统一 R10.3 Fix3 Rev2。
- Adapter 50 passed 重跑（`evidence/lane_d_rev2_adapter_tests.txt`），快照与实现仓 cmp 一致。清单 `lane-d/MANIFEST_LANE_D_REV2.sha256`。
- 状态不变：未注入 Key、未调用真实 Manus、未改生产；Cue unverified、L1 FAILED、L2–L5 UNVERIFIED。脚本复审 PASS + 用户单独授权前不注入。
