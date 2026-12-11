# Hark 小号真实验证操作方案 Rev10（回应 r9 REVISE，2026-12-12）

状态：**方案送审，未执行**。通道绑定保持 **unverified**；
方案 PASS 不等于 Stage A 执行授权，执行须用户当场明确点头；
阶段 B 另行授权。

## R9 修复

1. 新增 `neg_identity_after_submit` 负例：identity_check
   时间晚于提交时如期拒绝；运行器聚合 **21/21**。
2. 样例全合成标注：`evidence/hark_stageA_evidence_sample_README.md`
   明示样例 JSON 的 browser_task_id/tab_ref/thread_ref/
   时间戳与夹具 PNG 均为合成占位，非运营、非绑定证据。
3. 运行原始记录：校验记录含 invoked_command、工作目录、
   分离的 stdout / stderr（空则明示 (empty)）与
   process_exit_code 字段。

## 请求审查方判定

R9-1/2/3 是否关闭；方案设计是否可 PASS
（执行仍待用户当场点头，绑定仍 unverified）。
