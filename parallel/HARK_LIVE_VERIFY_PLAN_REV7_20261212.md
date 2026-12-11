# Hark 小号真实验证操作方案 Rev7（回应 r6 REVISE，2026-12-12）

状态：**方案送审，未执行**。通道绑定保持 **unverified**；
方案 PASS 不等于 Stage A 执行授权，执行须用户当场明确点头；
阶段 B 另行授权。已关闭项（gate scope 机械绑定、分段判定）
按 r6 口径保留。

## R6 阻断修复：校验器闭环

`evidence/hark_stageA_evidence_validator.py` 单入口命令：
`python3 evidence/hark_stageA_evidence_validator.py <record.json> evidence/hark_stageA_evidence_schema.json`

1. 先跑 JSON Schema（jsonschema + FormatChecker），
   再跑跨字段规则；任一异常/畸形/类型错误受控 FAIL
   （非零退出），fail-closed。
2. 观察合同：必须存在 reply_seen 轮询事件，其时间
   恰等于 reply_at；reply_at 之后不得有轮询事件；
   180 秒上限以该被观察到的回复事件计时。
3. 时序闭环：marker 生成 < baseline/identity 核查 ≤ 提交
   < 回复；轮询间隔 (0,15] 秒、≤12 次。
4. 全部时间戳须带时区，naive 直接拒绝。
5. succeeded 须 submit_state=visible_in_thread；
   截图三角色各恰一份；baseline 截图/哈希一致。

测试记录 `evidence/hark_stageA_evidence_validation.txt`：
含 Python/jsonschema 版本、确切命令、正例 PASS 与
12 个负例（回复不符、超时、轮询间隔、无 reply_seen、
回复后轮询、基线时序、naive 时间、缺字段、类型错误、
unknown 提交判成功、角色重复、基线哈希）全部如期拒绝，
附每例退出码与输出。

## 阶段划分（不变）

- 阶段 A：单小号单标记，180 秒上限，异常即停；
  执行证据按 schema+校验器成包送审，绑定后判。
- 阶段 B：适配器真实 transport，另行授权送审。

## 请求审查方判定

校验器闭环是否关闭 r6 阻断；方案设计是否可 PASS
（执行仍待用户当场点头）。
