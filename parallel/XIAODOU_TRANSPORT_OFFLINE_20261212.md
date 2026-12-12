# 小豆传输层离线实现 Rev1（2026-12-12，回应方案复审 a9cb65c）

dispatch-gate PASS sha256:9c11b9582a2d（MED narrow，输入与原始输出入仓）。
状态 **PARTIAL / 离线**：未登录、未发真实消息、未录入秘密、未接生产。
方案 PASS 仅 plan scope；本包送独立复审，PASS 前不进阶段 A/B。

## 实现
基于已过审 Hark Stage B 离线组件同构复用（健康门状态化、绝对截止
双时钟、SQLite 持久幂等账本含 schema/DDL 严格校验与 dirfd 锚定、
秘密文件 0700/0600 拒符号链接），小豆专属增量：

1. **账号标签 pin**：构造须带 account_label；health 响应 account_label
   不符或缺失即 fail-closed 零 POST；发送体携带标签。
2. **产品面身份门**：health 与每次 poll 载荷须断言 provider=xiaodou
   且 product_surface=xiaodou；豆包对话面（product_surface=doubao）
   或任一身份冲突记 unknown/identity_conflict，不计命中、不重发
   （方案 §3 产品面判定、§4 命中判据）。
3. 其余语义不变：单次发送、连接/超时/响应丢失记 unknown 绝不隐式
   重发、同 key duplicate_suppressed、迟到回复不接受、标记逐字相等
   +终态才 succeeded。

组件：`evidence/xiaodou_transport_mock.py`、
`evidence/xiaodou_secret_file.py`（假材料、注入式内存 transport，
无网络无真实账号）。

## 测试
`evidence/test_xiaodou_transport_mock.py` +
`evidence/test_xiaodou_secret_file.py`：**58/58 passed，EXIT=0**
（原始输出 `evidence/xiaodou_transport_tests_output.txt`，自写 runner
逐函数执行；含新增三项身份负测：豆包面 health 拒绝零 POST、错误
账号标签拒绝、poll 身份冲突 unknown）。

## 未核实 / 未授权（明示）
- 真实 transport 形态（端点/认证载体/会话形态）未核实，contract 为
  假设形态；阶段 A 形态核对不一致须改 contract 重测重审。
- 小号未登录、产品面未实证、平台绑定 unverified。
- 进程参数/环境卫生、转储策略、备份排除仍为真实秘密录入前门。
- 生产接线未授权；注册表卡片保持 unverified。

## 申请
请复审本离线传输层实现与测试证据；PASS 不自动授权登录、真连或生产。
