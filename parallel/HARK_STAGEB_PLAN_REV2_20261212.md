# Hark 阶段 B 操作方案 Rev2（2026-12-12，回应 r1 REVISE）

dispatch-gate PASS sha256:c1cb84810854。状态仍 PARTIAL，
未登录、未真实请求、未接生产。本轮只补离线验收门。

## 前提（不变）
- 阶段 A 分级结论（r3 PASS）：操作者报告 + 线程截图实证；
  平台级任务/会话绑定 unverified。不改写为 fully verified。
- 离线适配器 Rev5 PASS；transport 此前未实现。
- 用户授权：方案与执行准备；真实执行另行当场确认。

## B1 修复：强制离线 preflight gate
无论真实形态是否恰好匹配 Bearer 假设，真实账号步骤前
必须依次通过，任一未过即停在离线阶段：
1. transport contract 固定（下表，假设形态，待只读核对）；
2. 离线模拟实现 + 测试矩阵全绿（本轮证据）；
3. 本方案复审 PASS；
4. 用户当场明确确认 + 本人完成登录与秘密输入。
形态核对若与 contract 不一致：改 contract 与模拟、
重跑测试、重新送审，不带病进入真实步骤。

### Transport contract（假设，真实端点未核实）
- `GET /health` -> `{ok: true}`；非 2xx/畸形/空响应 fail-closed。
- `POST /send {marker, idempotency_key}` -> `{task_ref, state}`；
  缺 task_ref 记 unknown。
- `GET /poll?task_ref=...` -> `{task_ref, state, reply?}`；
  state 仅 queued/running/terminal，其余 unknown；
  task_ref 不符或 terminal 回复与 marker 不逐字相等记 unknown。
- 认证载体：Authorization 头，内存中构造，永不落日志。
- 单次发送：idempotency_key 在尝试前登记；连接错误/超时/
  响应丢失一律 unknown 且绝不隐式重发；同 key 再调用
  直接 duplicate_suppressed。unknown 只允许只读 poll 或人工裁定。
- Poll：15 秒间隔、最多 12 次、180 秒 deadline；
  超限 unknown，迟到回复不读、不接受。
- 无旁路、无自动重试；health 不通不发送。

### 离线测试证据
- 实现：`evidence/hark_stageB_transport_mock.py`（内存注入，
  无网络、无真实账号、无真实秘密）。
- 测试：`evidence/test_hark_stageB_transport_mock.py`，
  原始输出 `evidence/hark_stageB_plan_rev2_tests.txt`：
  8 passed / exit_code=0。覆盖：正常路径、响应丢失不重发、
  认证失败 fail-closed、畸形/空/500、poll 上限与 deadline、
  迟到回复不接受、task_ref/回复不符、秘密不入日志/repr。

## B2 修复：秘密输入与进程边界
- 输入：用户本人在一次性表单输入；不经聊天、命令行参数、
  环境变量明文、shell history。写入工具以 O_CREAT|O_EXCL
  在 0700 目录内建 0600 文件、属主为运行用户、拒绝符号链接
  与覆盖既有文件，原子落盘后只回存在性与权限元数据。
- 读取：仅 transport 进程在内存中读取；助手只验权限/存在性，
  不读原文。日志只记事件名与状态，不记秘密值或可逆派生值；
  调试/崩溃转储关闭，临时文件不落秘密，备份目录排除该路径。
- 生命周期：单次验证窗口内有效；收尾按用户指示保留或销毁，
  销毁后验证文件不存在并只记录元数据结果。

## B3 修复：形态核对收窄
- 用户在场、本人完成小号登录；审查/助手不接收密码、
  验证码、cookie 或 token。
- 只记录允许核验的公开域名、显示名与时间；不保存浏览器
  存储或完整页面状态。会话形态由用户本机输出非秘密的
  结构描述（载体类型/字段名），不输出值。

## 门控执行清单（方案 PASS 后仍逐项过门）
1. 离线 gate 四项（上）全过；
2. 用户当场确认，小号登录与秘密输入由用户本人完成；
3. health 通才允许单标记发送，poll 判据同 contract；
4. 证据：结构化记录 + 线程截图原图 + 校验清单，
   会话值永不入证据；结论等级沿用阶段 A 分级口径；
5. 收尾清理与验证；生产接线另行授权与验收。

## 停止条件
登录失效、风控提示、账号异常、形态不符、回复不可归因、
任一 gate 未过——立即停，不重试不换号。
不连接邮箱/日历/银行卡，不付款不绑卡，主号永不进车道。

## 申请
请复审 Rev2 离线 gate 与边界；PASS 不自动授权真实执行。
