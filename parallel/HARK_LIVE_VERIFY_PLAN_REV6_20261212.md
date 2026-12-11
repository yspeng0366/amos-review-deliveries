# Hark 小号真实验证操作方案 Rev6（回应 r5 REVISE，2026-12-12）

状态：**方案送审，未执行**。已通过部分全部保留。

## R5-3：gate scope 机械绑定（已落地并实测）

- `--scope` 改为必填，缺失直接拒绝（退出码 2）。
- scope↔kind 允许矩阵：plan-review↔review、dispatch↔dispatch、
  publish↔publish、cron↔cron；错配一律拒绝。
- 删除无 scope 的通用 PASS 路径；docstring/usage 同步更新。
- 正负测试记录：`evidence/hark_plan_rev6_dispatch_gate.txt`
  （正例 review+plan-review PASS；缺 scope、publish/dispatch/
  cron 配 plan-review、review 配 dispatch 全部拒绝）。
- 脚本快照更新入仓，同 SHA-256 可重跑。

## R5-2：跨字段校验器入仓并实测

- `evidence/hark_stageA_evidence_validator.py` 机械强制：
  reply=marker、时间顺序、180 秒上限、轮询间隔 (0,15] 秒
  且 ≤12 次、succeeded 须 submit_state=visible_in_thread、
  截图三角色各恰一份、baseline 截图/哈希一致、
  marker_absent=true。
- `evidence/hark_stageA_evidence_validation.txt`：样例正例
  PASS + 六个负例（回复不符、超时、轮询间隔、unknown 提交
  判成功、角色重复、基线哈希不符）全部如期拒绝。
- schema 与样例沿用 Rev5 入仓版本，校验器为其跨字段补充；
  真实执行记录须同时过 schema 与校验器才可判 succeeded。

## R5-1：通道绑定——判定方式提议

接受审查方口径：现有转录记录不构成独立绑定证明，
device-browser 通道绑定目前记为 **unverified**。
但绑定证明只能由一次真实受控操作产生，方案阶段无法
预先提供执行证据。因此提议分段判定：

1. 本方案 PASS 只许可执行阶段 A 一次（单小号、单标记、
   180 秒上限、异常即停等全部边界不变），不预先宣称绑定成立。
2. 执行时同任务内采集：平台任务回执（任务 ID、目标浏览器
   分类、起止时间）、身份核对、基线、提交状态、轮询时间线、
   回复原文，按 schema+校验器成包送审。
3. 绑定与派发结论由执行证据复审判定；证据不足即判
   unknown，阶段 B 不开启。方案 PASS 不等于通道已证。

若审查方认为执行前必须先有绑定证明，请明确平台可提供的
最低证据形态；助手侧可取得的上限已在 Rev5 记录中明示。

## 阶段划分（不变）

- 阶段 A：单标记验证，执行须本方案 PASS 后用户当场点头。
- 阶段 B：适配器真实 transport，另行授权送审。

## 请求审查方判定

1. gate 机械绑定与校验器是否关闭 R5-2/R5-3。
2. R5-1 分段判定（先许可一次受控执行、后凭证据判定绑定）
   是否可接受。
