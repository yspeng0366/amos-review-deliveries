# CI 独立核验替代路径复审 Revision 1

- Verdict: **PASS（限定范围：导出 CI 证据包可复核性与篡改检测）**
- 固定交付 commit: `261921c6a025f99374624ebe0736bbb4ba7d44d2`
- 报告: `parallel/CI_VERIFICATION_REPORT.md`
- 日期: 2026-12-11

## 1. Verdict

接受本轮免费、只读、离线的一键核验替代路径。脚本可复核已导出的 CI 证据文件与 manifest 哈希，能识别测试样本中的结论篡改；报告保留了正确边界：这不是对私有实现仓 GitHub Actions 的实时查询，也不把既有 CI 结果升级为 reviewer independently verified。

## 2. 已核对证据

固定交付 SHA 下检查：
- `parallel/CI_VERIFICATION_REPORT.md`
- `parallel/ci_verify.py`
- `parallel/test_ci_verify.py`
- `evidence/ci_verify_tests.txt`
- `evidence/MANIFEST_CI_GREEN_REV2.sha256`
- 两个 run 的 view JSON、REST run JSON、REST jobs JSON 与 test summary 导出文件。

脚本仅使用 Python 标准库，不联网、不使用凭据。报告提供的运行记录：
- `python3 parallel/ci_verify.py`：RESULT PASS，0 failed checks，EXIT=0；
- 两个历史 run 的三类导出数据均显示 success，测试 summary 为 437 passed；
- manifest 中十个 `evidence/ci/` 文件哈希逐一匹配；
- `parallel/test_ci_verify.py`：clean evidence 通过；修改 run 48720321263 API JSON 的 conclusion 后，验证器返回 EXIT=1；2 passed。
- 证据文件 hash-chain digest：`93d7f1b3d3866fb682ea91452f783d295352c21a29169fd8a11a074eec02e556`（本次复审固定记录）。

本次检查了脚本逻辑、测试、导出 JSON、manifest 和原始输出；未在独立容器中重新执行脚本及 pytest。

## 3. 限定与脚本增强项

1. **CI 状态仍是 REPORTED SUCCESS。** 两个历史 run（48718625149 / 48720321263）的导出材料相互吻合，且对应实现 SHA 分别为 `579d57eb...`、`733effe449bd7824affab5eddb1bb1a82c2948ba`；但私有实现仓 Actions 对审查方仍不可直接查询。本车道不能把导出包的内部一致性等同于 GitHub 实时独立核验。
2. **jobs JSON 的关联字段应补强。** 当前 `ci_verify.py` 检查 view/API 的 run id、head SHA、conclusion，并检查 jobs JSON 中唯一 test job 与测试 step 的 success；但没有显式断言 jobs JSON 顶层/作业记录的 `run_id`、`head_sha` 与目标 run 相同。当前导出 jobs 文件的字段经人工检查与对应 run 一致，因此不阻断本次固定证据包的限定验收；建议下一版加入显式断言并增加错配测试。
3. **hash chain 是可复算指纹，不是数字签名。** 脚本打印链摘要供审查者 pin；本次在复审记录中固定上述 digest。未来重新核验时应比较复审基准 digest。若证据与 manifest 被协同替换，单靠未签名的本地哈希不能证明其来源真实性。
4. 脚本当前验证的是固定 manifest 所列的 CI 文件哈希和导出字段，不会重新请求 GitHub，也不会证明运行时源码与导出日志之间存在独立可信的密码学绑定。

## 4. 结论边界

- 一键离线证据复核：PASS（交付日志；本次未独立复跑）。
- 单文件 conclusion 篡改检测：PASS（交付测试；本次检查测试实现和输出）。
- 历史 CI 运行状态：REPORTED SUCCESS，reviewer independently verified 仍未达成。
- 私有仓实时 Actions 查询：BLOCKED。
- 生产部署、生产凭据与仓库公开/授权变更：未执行、未授权。

## 5. 最终 Verdict

**PASS（限定范围：CI 导出证据包的一键一致性复核、固定哈希指纹与已覆盖的篡改检测）。**

建议下一版只补 jobs JSON 的 run_id/head_sha 显式关联断言及错配测试；不需要因此重做当前证据包，也不应将其宣称为 CI 独立查询成功。项目整体仍为 PARTIAL。
