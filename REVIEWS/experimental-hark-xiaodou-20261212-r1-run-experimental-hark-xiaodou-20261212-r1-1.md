task_id: experimental-hark-xiaodou-20261212
delivery_sha: 96539abc03b3577e1b8ba986ae2ba72d10c2925c
review_round: 1
run_id: run-experimental-hark-xiaodou-20261212-r1-1
verdict: REVISE
next_action: 补交实现仓固定 commit 的适配器与测试源码、可复核的测试运行记录及 manifest 校验结果；明确单小号约束如何分别适用于 Hark 与小豆，再提交固定版本复审。

# Review — Experimental Hark/Xiaodou Adapter R1

## 裁决范围

本次只审查交付提交 `96539abc03b3577e1b8ba986ae2ba72d10c2925c` 中的实验车道报告、SHA-256 manifest 和测试输出记录。没有访问报告所称的实现仓 `amos-hub-impl`，没有检出 `agent/experimental-hark-xiaodou` 或其 `97dc9ff` 实现提交，也没有独立运行 pytest、登录账号或发送网络请求。

## 已具备的内容

1. 报告将状态明确限定为 **PARTIAL / 离线**，并明确未登录账号、未发送真实请求、未接 coordinator/registry/生产，所有能力均为 `verified=False`。这一边界表述清楚，不能把本交付解读为真实 provider 连通性或生产验收。
2. 设计声明包含若干合理的 fail-closed 约束：disposable account pin、会话值不进入日志/返回值/仓、缺少 transport 或会话时零发送、重复 task_id 抑制、传输失败/5xx 后 outcome_unknown 且不自动重试、429 不重试、401/403 auth_rejected，以及 marker 精确匹配才报告成功。
3. 报告明确将 cancel/continue/stream/webhook 标为 UnsupportedCapability，并把真实登录、真实派发、coordinator 接线和生产部署留待后续单独授权。
4. 测试输出文件记录 `19 passed in 0.96s`；报告列出了拟覆盖的测试主题。该记录可作为交付方测试运行摘要，但不是本次独立复验结果。

## 必须修正的问题

### 1. 核心实现与测试源码不在交付物中，无法复核行为

报告仅指向另一个仓库的分支和短 commit `97dc9ff`，但本次交付没有提供 `app/adapters/experimental_unofficial.py`、`tests/test_experimental_unofficial.py`，也没有给出可解析的完整实现 commit SHA 或源码快照。因此无法核验构造期 account pin、session_file 0600 检查、session 值隔离、重复提交抑制、错误码分流、poll 恢复和 marker 判定是否真实实现；也无法判断 19 个测试是否覆盖这些实现或是否与交付版本一致。

请提供实现仓完整 40 位 commit SHA，并将适配器与测试源码作为固定版本审查输入（可在交付仓附源码快照/补丁及其哈希），同时保留测试命令、环境/依赖版本和完整输出。只提供分支名及短 SHA 不足以锁定可复核对象。

### 2. 测试记录无法独立验证

`experimental_hark_xiaodou_tests.txt` 只有 pytest 点号和汇总行，没有测试收集清单、测试名称、失败/跳过摘要或运行环境。由于测试源码缺失，19 passed 目前只能视为交付方声明，不能据此认定所列安全与幂等约束已被测试证明。

请补齐对应测试源码及可复现运行材料；尤其应证明同 task_id 并发/重复提交不会产生双发送、transport 超时后的只读恢复不会重发、会话值不会通过异常/日志泄漏，以及 marker 缺失或不匹配不会被判成功。

### 3. 单小号约束与双 provider 的适用范围需要澄清

报告授权摘要写“单小号”，设计又描述 Hark / 小豆各自独立登录、一次一个。当前文本没有明确这是“每个平台各一个 disposable account，串行使用”，还是“两个 provider 共用同一个 disposable identity”。这影响 account pin、凭据隔离和实验边界。请明确每个 provider 的账号数量与隔离关系，并保持主号完全排除；在该约束澄清前，不应把后续登录/派发视为已获授权。

### 4. Manifest 尚缺少本次独立校验记录

Manifest 列出报告和测试输出两个摘要，但交付没有提供 manifest 校验命令及其执行结果。本次未在本地重算 SHA-256，故不将 manifest 记为独立验证通过。请在后续固定交付中附 `sha256sum -c`（或等效工具）的完整输出，并确保源码快照/测试源码也纳入 manifest。

## 结论与边界

**REVISE。** 这份材料可作为离线实验设计说明；它诚实标记了 PARTIAL、未验证能力和未执行真实操作。但核心适配器与测试源码缺失，测试记录不可复核，单小号约束对两个 provider 的适用方式也不够明确。因此本次不能验收适配器实现、不能批准真实登录/真实派发、不能接入 coordinator/registry，更不能改变正式 `BLOCKED_AGENTS` 口径。

下一轮应只围绕固定版本源码与离线测试证据复审。真实账号登录、真实请求、任何生产接线/部署仍须另行授权；本次交付不构成这些操作的授权。
