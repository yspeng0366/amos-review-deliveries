# 小豆传输层离线实现 Rev2（2026-12-12，回应 r1 REVISE acaf643）

dispatch-gate PASS sha256:745487e9fd1e（输入与原始输出入仓）。
状态 **PARTIAL / 离线**：未登录、未发真实消息、未录入秘密、未接生产。
本包送独立复审，PASS 前不进阶段 A/B，不自宣 PASS。

## 阻断修复 XIAODOU-TRANSPORT-R1-1
`task_ref` 为不可信 transport 输出。`poll_until()` 不再字符串插值
拼查询串，改 `urllib.parse.urlencode({"task_ref": task_ref})`，
引用恒为恰一个不透明查询值：`& # ? / %`、空白、Unicode 均不能
注入额外参数、片段或路径段。入口另行 fail-closed：空、非字符串、
超长（>4096）、含控制字符的引用在任何 poll 请求前拒绝
（unknown/bad_task_ref，polls=0，零请求）。

## 测试
`evidence/test_xiaodou_transport_mock.py` +
`evidence/test_xiaodou_secret_file.py`：**61/61 passed，EXIT=0**
（Rev1 的 58 全量保留 + 新增 3：12 类对抗引用逐一断言
urlsplit 路径恒 /poll、无 fragment、parse_qs 恰
{task_ref:[原值]} 且终态标记命中不变；8 类坏引用零请求；
正常引用路径 /poll?task_ref=t1 不变。原始输出
`evidence/xiaodou_transport_tests_output.txt`）。

## 未核实 / 未授权（明示，不变）
- 真实 transport 形态未核实，contract 为假设形态。
- 小号未登录、产品面未实证、平台绑定 unverified。
- 进程边界三项仍为真实秘密录入前门；生产接线未授权。

## 申请
请复审 Rev2 一项修复与离线证据；PASS 不自动授权登录、真连或生产。
