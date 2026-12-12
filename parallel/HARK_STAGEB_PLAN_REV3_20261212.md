# Hark 阶段 B 操作方案 Rev3（2026-12-12，回应 r2 REVISE）

dispatch-gate PASS sha256:bb82b547827e（输入与完整输出入仓，
见 evidence/hark_stageB_gate_input_rev3.md 与
evidence/hark_stageB_dispatch_gate_evidence_rev3.txt）。
状态仍 PARTIAL：未登录、未真实请求、未碰真实会话值、未接生产。
本轮纯离线修复 r2 四项阻断，结论以复审回仓为准，不自宣 PASS。

## 前提（不变）
- 阶段 A 分级结论（r3 PASS）：操作者报告 + 线程截图实证；
  平台级任务/会话绑定 unverified。不改写为 fully verified。
- transport contract 仍为假设形态，真实端点/认证载体未核实；
  形态核对不一致时改 contract 与模拟、重跑测试、重新送审。
- 用户授权：方案与执行准备；真实执行另行当场确认，用户本人
  完成登录与秘密输入。方案 PASS 不自动授权真实执行。

## B1 修复：健康门内建于客户端
`evidence/hark_stageB_transport_mock.py` 的 OfflineClient 状态化：
- health() 成功才置健康状态并记单调时钟时刻，有效窗口 60 秒
  （age <= 60 有效，超过即过期）；
- send_once 先查健康门：未调用 health、health 返回 False、
  窗口过期，一律拒绝且零 POST，且不消耗 idempotency_key
  （重新 health 后同 key 仍可发送）；
- 任一传输/鉴权/畸形响应失败作废健康状态；一次发送尝试
  消费健康成功，第二个 key 须重新 health。
负向测试断言零 POST：未 health 发送、health False 后发送、
窗口过期、发送消费后第二 key、poll 传输失败后发送。

## B2 修复：绝对截止，返回后复查
poll_until 以 deadline = start + 180 秒（单调时钟）为绝对截止：
- 每次请求前检查，transport 返回后、接受任何 state/reply 前
  再检查；等号即过期（clock() >= deadline），回复必须严格在
  截止前到达才可接受；
- 慢请求跨界返回匹配终局回复 -> unknown/deadline_exceeded，
  永不 succeeded；恰在截止时刻到达同样 unknown；截止前
  179.9 秒到达可 succeeded；慢请求以异常返回跨界同样 unknown；
- sleep 不超过剩余时间；最多 12 次 poll 不变。

## B3 修复：持久原子尝试账本
AttemptLedger（SQLite，synchronous=FULL，busy_timeout）：
- 发送顺序 fail-closed：健康门 -> 账本已配置 -> 原子落账 ->
  才发 POST。未配置账本拒绝且零 POST；
- 落账在 BEGIN IMMEDIATE 事务内 INSERT key 的 SHA-256
  （不存 marker、不存秘密、不存 key 原文），主键冲突即
  duplicate_suppressed 且零 POST；行在 POST 前已提交落盘，
  进程重启/客户端重建/跨进程同 key 均不得第二次 POST；
- 并发同 key：8 线程竞态实测恰好 1 次 POST、1 accepted、
  7 unknown；跨进程子进程实测 duplicate 且零 POST；
- 账本文件须在 0700 目录内、0600、属主为运行用户、非符号
  链接；目录权限过宽、账本损坏等一律 fail-closed 零 POST，
  不消耗 key。unknown 后只允许只读 poll 或人工裁定，不重发。

## B4 修复：秘密文件边界已实现并负测（假材料）
`evidence/hark_stageB_secret_file.py` 提供 writer/reader/
cleanup/metadata，`evidence/test_hark_stageB_secret_file.py`
13 项测试全用假材料：
- 目录：plain 非符号链接、属主校验、mode 恰 0700，宽权限
  或符号链接目录拒绝且不静默 chmod/跟随；
- 写入：同目录临时文件 O_CREAT|O_EXCL|O_NOFOLLOW 0600，
  写后 fsync，再 hard-link 到最终名（已存在含符号链接即
  EEXIST 拒绝覆盖、目标不被触碰），删临时文件并 fsync 目录，
  原子出现且无覆盖窗口；无临时文件残留；
- 读取：O_RDONLY|O_NOFOLLOW，fstat 校验 regular/属主/0600；
  符号链接、0644、属主不符均拒绝；
- 清理：拒绝删符号链接（目标不动）、校验属主/0600、unlink
  后 fsync 目录并验证名字不存在；不存在时为已验证 no-op；
- 文件名穿越、空/非 bytes/超限值拒绝；metadata 只回
  存在性/mode/属主，不回值。
仍未实现、不得冒充：进程参数/环境卫生、调试/崩溃转储策略、
备份目录排除——继续列为真实秘密录入前的显式门，未过不录入。

## 离线测试证据
- `evidence/test_hark_stageB_transport_mock.py`：24 passed，
  含原 contract 覆盖（已按健康门更新）与 B1/B2/B3 负向、
  跨界、重建、跨进程、并发、账本损坏/宽权限测试；
- `evidence/test_hark_stageB_secret_file.py`：13 passed；
- 原始输出与退出码：`evidence/hark_stageB_plan_rev3_tests.txt`
  （37 passed，exit_code=0）；
- manifest 与 hashcheck 入仓，gate 输入全文与完整输出入仓。

## 门控执行清单（方案 PASS 后仍逐项过门）
1. 离线 gate 全过（contract 固定、模拟+测试全绿、本方案
   复审 PASS、秘密文件组件复审在内）；
2. 进程边界三项（参数/环境、转储、备份排除）落实并核验；
3. 用户当场明确确认，小号登录与秘密输入由用户本人完成；
4. health 成功才允许单标记发送，poll 判据同 contract；
5. 证据：结构化记录 + 线程截图原图 + 校验清单，会话值
   永不入证据；结论等级沿用阶段 A 分级口径；
6. 收尾清理与删除验证；生产接线另行授权与验收。

## 停止条件
登录失效、风控提示、账号异常、形态不符、回复不可归因、
任一 gate 未过——立即停，不重试不换号。
不连接邮箱/日历/银行卡，不付款不绑卡，主号永不进车道。

## 申请
请复审 Rev3 四项修复与离线证据；PASS 不自动授权真实执行。
