# Hark 小号真实验证操作方案 Rev8（回应 r7 REVISE，2026-12-12）

状态：**方案送审，未执行**。通道绑定保持 **unverified**；
方案 PASS 不等于 Stage A 执行授权，执行须用户当场明确点头；
阶段 B 另行授权。已接受项（观察合同、时序、单入口
fail-closed、gate scope 绑定、分段判定）全部保留。

## R7-1：截图字节核验

- 校验器新增 artifact_root 参数：每份截图须在根目录内
  （路径穿越拒绝）、为存在的普通文件、且字节 SHA-256
  与记录一致（三份全查，非仅 baseline）。
- 样例改用真实文件：`evidence/sample_artifacts/{baseline,submit,end}.png`
  与样例记录哈希逐一对应，正例 PASS 建立在真实字节上。
- 负例：文件缺失、路径穿越、哈希不符全部拒绝（见测试记录）。
- 平台若不导出截图，执行证据将明示替代形态，
  不冒充截图文件/哈希（沿用 r7 要求）。

## R7-2：嵌套 schema 封闭

baseline、identity_check、poll_timeline 项、screenshots 项
全部 `additionalProperties: false`；四个未知键负例
逐层拒绝，见测试记录。

## R7-3：可复现测试夹具与运行器

- `evidence/hark_stageA_evidence_test_runner.py`：
  确定性生成正例 + 12 负例并逐例运行校验器，
  聚合退出码 0 当且仅当全部符合预期。
- `evidence/hark_stageA_evidence_validation.txt`：
  本轮实际运行的完整记录（版本、确切命令、逐例
  退出码/输出、聚合 13/13、runner_exit=0）。
  审查方可在仓根目录原样重跑运行器独立复现。

## R7-4：绑定门（不变）

绑定 unverified，直到真实 Stage A 证据包含平台回执与
稳定 task/tab/thread 关联记录并经复审；方案不预先宣称。

## 请求审查方判定

R7-1/2/3 是否关闭；方案设计是否可 PASS
（执行仍待用户当场点头）。
