# Hark 小号真实验证操作方案 Rev5（回应 r4 REVISE，2026-12-12）

状态：**方案送审，未执行**。已通过部分全部保留
（180 秒/15 秒/12 次、单小号串行、异常即停、阶段 B 另行授权）。

## R4-1：任务原始记录入仓 + 平台限制明示

- `evidence/hark_browser_task_records_20261212.md`：
  两条 device-browser 任务的平台回执（任务 ID、目标浏览器、
  起止时间、动作与页面回读结果）及仓内 inbox
  ui_confirmed 提交回执的印证关系。
- 明示限制：平台不向助手导出浏览器任务的原始截图/工具日志；
  本方案不声称已取得此类材料。阶段 A 证据以任务回执、
  界面状态记录与（平台可得时的）截图文件+哈希构成，
  缺项即 unknown，不以叙述替代。

## R4-2：机器可校验 schema + 完整样例 + 校验记录

- `evidence/hark_stageA_evidence_schema.json`：字段、格式、
  枚举与约束（marker 12 位十六进制、tab/thread 16 位标识、
  poll_timeline ≤12、截图 ≥3 且哈希 64 位、verdict 枚举）。
- `evidence/hark_stageA_evidence_sample.json`：完整样例
  （示意值，真实执行逐字段替换为采集值）。
- `evidence/hark_stageA_evidence_validation.txt`：样例校验
  PASS 记录，含时间顺序、180 秒上限、reply=marker、
  基线无 marker 等跨字段约束的检查结果。
- 字段来源：browser_task_id 取平台回执；tab_ref/thread_ref
  为标签页/线程标识的脱敏哈希，同 run 内跨截图一致；
  baseline 覆盖提交时可见线程历史并记录 history_scope。

## R4-3：gate scope 语义落进脚本

- 脚本新增 `--scope` 参数：plan-review/dispatch/publish/cron；
  PASS 输出明示范围，如
  `PASS scope=plan-review：本次仅允许方案材料提交/送审，
  不授权真实登录、标记派发或生产操作`。
- 未知 scope 直接拒绝（退出码 2），拒绝测试见
  `evidence/hark_plan_rev5_dispatch_gate.txt`。
- 脚本快照已更新入仓（同 SHA-256），审查方可重跑验证。

## 阶段划分（不变）

- 阶段 A（本方案申请）：device browser 单标记验证；
  执行须本方案 PASS 后用户当场明确点头。
- 阶段 B（不在授权内）：适配器真实 transport，另行授权送审。

## 请求审查方判定

1. 任务回执 + inbox 印证 + 限制明示，是否足以支撑通道绑定；
   若仍不足，请明确可接受的最低证据形态。
2. schema/样例/校验是否足以审计同一次派发。
3. gate scope 语义是否关闭。
