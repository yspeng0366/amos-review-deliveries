# Hark 阶段 B 操作方案 Rev5（2026-12-12，回应 r4 REVISE）

dispatch-gate PASS sha256:2966c7c401c9（输入与完整输出入仓，
见 evidence/hark_stageB_gate_input_rev5.md 与
evidence/hark_stageB_dispatch_gate_evidence_rev5.txt）。
状态仍 PARTIAL：未登录、未真实请求、未碰真实会话值、未接生产。
本轮纯离线修复 r4 一项阻断（HARK-R4-1），结论以复审回仓
为准，不自宣 PASS。r2/r3 全部修复（健康门、绝对截止、持久
账本、秘密文件边界、schema 严格校验、秘密接口统一、dirfd
锚定）保持不变，测试全量回归。

## 前提（不变）
- 阶段 A 分级结论（r3 PASS）：操作者报告 + 线程截图实证；
  平台级任务/会话绑定 unverified。不改写为 fully verified。
- transport contract 仍为假设形态，真实端点/认证载体未核实；
  形态核对不一致时改 contract 与模拟、重跑测试、重新送审。
- 用户授权：方案与执行准备；真实执行另行当场确认，用户本人
  完成登录与秘密输入。方案 PASS 不自动授权真实执行。

## R3-1 修复：既有账本 schema 严格校验
AttemptLedger.claim 在 BEGIN IMMEDIATE 事务内、INSERT 前校验：
- 空库：user_version 须为 0，建表并置 user_version=1；
- 既有库：sqlite_master 用户对象须恰为 attempts 一张表；
  user_version 须为 0 或 1（99 等不兼容版本拒绝）；列须恰为
  (key_hash TEXT 主键, state TEXT NOT NULL) 含顺序与类型；
  索引须恰为 key_hash 的 pk 唯一索引；quick_check 须 ok；
  既有行 key_hash 须 64 位小写十六进制且 state 须为
  recorded_before_dispatch。任一不符 fail-closed 零 POST；
- Rev3 既有精确 schema（user_version=0）接受并在事务内盖
  版本戳，duplicate 路径 commit 保戳、仍零 POST。
负测：无主键 attempts(key_hash,state)（复审 fixture）、错列名、
错列类型、user_version=99、多余表、坏行数据，均两次 claim
全拒零 POST；legacy 精确 schema 仍抑制重复。

## R3-2 修复：秘密接口统一
一个显式接口：secret_provider 可返回 str 或 bytes。
- 客户端边界：bytes 严格 UTF-8 解码；值须非空、长度有界、
  可见 ASCII（无空白/控制字符）才构造 Authorization 头；
  错误类型（int/None/list）、非法编码、空值、含空白一律
  fail-closed，零 transport 调用，错误与日志不带值；
- 秘密文件组件新增 read_secret_str：严格 UTF-8 + 同一校验；
- 集成测试：read_secret（bytes）与 read_secret_str（str）分别
  接入 OfflineClient，health+send 成功且头值精确；bytes
  provider 单独覆盖。假材料。

## R3-3 修复：dirfd 锚定，身份复验
- 账本与秘密文件：目录以 O_DIRECTORY|O_NOFOLLOW 打开一次并
  fstat 校验（plain/属主/0700），全部名字操作 dir_fd 相对；
  目录路径事后被换成符号链接不影响已锚定操作，新打开拒绝；
- 账本：文件 dir_fd 相对 O_NOFOLLOW 打开并校验，持有 fd；
  SQLite connect 后、BEGIN IMMEDIATE 后、INSERT 后 commit 前
  三次复验名字仍解析到同一 dev+inode，替换即 fail-closed；
- 秘密写入：临时文件与 link/unlink 全 dir_fd 相对，link
  原子拒绝已存在名；清理先 dir_fd 打开校验，再复验名字
  inode 一致才 unlink，符号链接拒绝且目标不动；
- 竞态测试：账本 connect 前名字被换符号链接、写入 link 前
  最终名被换符号链接、目录事后被换符号链接，均拒绝且
  目标不动、无临时残留。
残余竞态明示：锚定 0700 属主独占目录内，有写权限的并发
写者仍可在 inode 复验与 unlink 之间换名；dirfd 消除目录外
路径替换，0700 属主独占是目录内无并发写者的可执行边界。
link/unlink 永不跟随符号链接，换入链接的目标不被写/删。

## R4-1 修复：主键冲突策略严格校验
AttemptLedger._validate_schema 在原有列/索引/版本/行校验之外，
新增存储表定义（sqlite_master.sql）规范化校验：空白、大小写
与引用符号规范化后，只接受规范定义本身（默认 ABORT 冲突
策略）或显式写明 ON CONFLICT ABORT 的同一定义。
ON CONFLICT IGNORE / REPLACE / FAIL / ROLLBACK 及其余任何
偏离一律 fail-closed（ledger_schema_conflict_policy），因为
它们与规范定义共享 table_info/index_list 形态，却能让重复
INSERT 不抛 IntegrityError 就成功、claim 返回 True 再发 POST。
纵深防御：INSERT 后校验 rowcount 恰为 1，无操作插入
（ledger_insert_noop）绝不读作赢得尝试。
负测：预置 IGNORE 与 REPLACE 两种 schema，各两次 claim 经
send_once 全拒零 POST；IGNORE 且已有该键行同样零 POST；
显式 ABORT 接受且重复抑制 intact、零 POST。

## 离线测试证据
- evidence/test_hark_stageB_transport_mock.py：39 passed
  （Rev4 的 35 + R4-1 四项）；
- evidence/test_hark_stageB_secret_file.py：16 passed；
- 原始输出与退出码：evidence/hark_stageB_plan_rev5_tests.txt
  （55 passed，exit_code=0）；
- manifest 与 hashcheck 入仓，gate 输入全文与完整输出入仓。

## 仍未实现（不得冒充）
进程参数/环境卫生、调试/崩溃转储策略、备份目录排除——
继续列为真实秘密录入前的显式门，未过不录入。真实端点、
认证载体、会话形态仍未核实，核对不一致须改 contract 重审。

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
请复审 Rev5 一项修复与离线证据；PASS 不自动授权真实执行。
