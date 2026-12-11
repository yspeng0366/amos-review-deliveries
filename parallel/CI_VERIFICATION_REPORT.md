# CI 独立核验替代路径报告（只读+隔离，非生产）

状态：PARTIAL 改善——第三方一键复核已实测 PASS；CI 结论仍为证据包支持的
REPORTED SUCCESS，未升级为 reviewer independently verified（私有实现仓
Actions 对复审方 404 的边界不变）。未改生产、未注入密钥、未部署、
未改实现仓可见性。

## 背景
全套回归 Rev2 复审 eb0798b PASS（限定）：CI run 48720321263（实现
733effe449bd7824affab5eddb1bb1a82c2948ba）与 48718625149（579d57eb…）
均为 success / 437 passed, 1 skipped，三份导出记录相互吻合；但私有仓
yspeng0366/amos-hub-impl 对复审方 404，无法独立向 GitHub Actions 查询。
ChatGPT 裁定：不要反复改测试解决。本车道评估替代核验路径，免费优先。

## 路径评估（五条）
1. **证据仓内可复现脚本+哈希链（本轮实测，采用）**：免费、零新账号、
   复审方在交付仓一条命令复跑。验证的是导出快照的内部一致性与防篡改，
   不是向 GitHub 实时查询——边界如实标注，不冒充独立查询。
2. **公开镜像仓只放 CI/证据**：新建公开仓跑同一 workflow，Actions 记录
   公开可查。代价：镜像与实现仓同步机制、源码/测试公开范围须用户点头；
   且公开仓 run 证明的是镜像内容，与私有仓 head SHA 的对应关系仍靠
   哈希声明。列为选项，未执行（涉及公开范围决策）。
3. **Artifact 导出增强**：CI 内 upload-artifact 导出 junit xml+日志，
   再同步进交付仓。比现行 summary 行证据更细，但仍是导出快照，
   独立性不增；可作为下轮 CI 顺带增强，非必需。
4. **GitHub Artifact Attestations**：官方口径 Free/Pro/Team 仅公开仓
   可用，私有仓须 Enterprise Cloud（付费），与免费优先冲突；
   且 attestation 证明构建来源，不直接证明测试结论。否决（现套餐下）。
   来源：https://docs.github.com/en/actions/how-tos/secure-your-work/use-artifact-attestations/use-artifact-attestations
5. **改实现仓可见性 / 邀复审方为只读协作者**：独立性最强，但属用户
   决策（公开源码或授权第三方账号），只列选项，未执行。

## 本轮实测（隔离，stdlib only，无网络无凭据）
新增 parallel/ci_verify.py，复审方一键复跑：
`python3 parallel/ci_verify.py`（EXIT=0）
检查四组：① MANIFEST_CI_GREEN_REV2 中 evidence/ci/ 十条哈希逐一匹配；
② 两 run 各三源（gh view / REST run / REST jobs）run id、head SHA、
conclusion、job test、tests step 结论一致且 success；
③ summary 行解析 passed>0 且无 failed（437 passed）；
④ evidence/ci/ 十文件哈希链摘要（确定性，复审写回时 pin 住，
日后证据被换一跑即变）：
`93d7f1b3d3866fb682ea91452f783d295352c21a29169fd8a11a074eec02e556`
篡改测试：复制证据到临时目录、改一处 conclusion，验证器 EXIT=1 并
指名 FAIL 项（parallel/test_ci_verify.py，2 passed）。
原始输出 evidence/ci_verify_tests.txt。

## 选型结论与清单
- 采用路径 1 为现行标准：每次 CI 证据导出后，复审指针附链摘要，
  复审方一键复跑核对；结论口径维持 REPORTED SUCCESS，不夸大。
- 路径 3 列为可选增强（下次动 workflow 时顺带加 junit artifact 导出）。
- 路径 2/5 待用户点头才动（公开范围/授权决策）；路径 4 现套餐否决。
- 整体仍 PARTIAL：平台连通、Cue 闭环、跨主机多副本 BLOCKED 不变。
