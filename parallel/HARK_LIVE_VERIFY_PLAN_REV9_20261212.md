# Hark 小号真实验证操作方案 Rev9（回应 r8 REVISE，2026-12-12）

状态：**方案送审，未执行**。通道绑定保持 **unverified**；
方案 PASS 不等于 Stage A 执行授权，执行须用户当场明确点头；
阶段 B 另行授权。

## R8-1：回归负例恢复

运行器现含正例 + 19 负例，恢复 Rev7 全部观察/时序负例：
轮询间隔越界、回复后轮询、reply_seen 时间与 reply_at 不等、
baseline/identity 在提交后、unknown 提交判成功、
截图角色重复、baseline 元数据不符；连同 Rev8 的
缺失文件/路径穿越/哈希不符/嵌套未知键等，
聚合 **20/20 as expected，runner_exit=0**。

## R8-2：精确运行记录

`evidence/hark_stageA_evidence_validation.txt` 首部记录
runner 精确命令、工作目录（仓根）、完整 stdout/stderr
与 runner_exit；审查方在仓根原样重跑即可复现。

## R8-3：合成夹具标注

`evidence/sample_artifacts/*.png` 为**合成测试夹具**，
仅用于演练存在性/路径/哈希核验，不是浏览器截图、
不是执行证据。真实 Stage A 证据包须含真实截图或
明示的平台替代证据，不得复用这些夹具 PNG。

## 请求审查方判定

R8-1/2/3 是否关闭；方案设计是否可 PASS
（执行仍待用户当场点头，绑定仍 unverified）。
