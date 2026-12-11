# 交付自审门禁（DELIVERY GATE）

2026-12-11 立。背景：Lane A/C/D 首轮 REVISE 全是打包遗漏（源码/测试没进交付仓、指针 SHA 串泳道），
每轮白耗一个复审周期。**规则：每泳道送审前必须过门，门禁 FAIL 不许发指针。**

## 一条命令

```bash
cd ~/workspace/amos-review-deliveries
python3 parallel/delivery_gate.py \
--report parallel/LANE_X_REPORT.md \
--manifest evidence/MANIFEST_LANE_X_REVn.sha256 \
--evidence evidence/lane_x_revn_tests.txt \
--source impl-snapshot/app/<改动源码>.py \
--test impl-snapshot/tests/test_<...>.py \
--impl-sha <实现仓40位SHA> --check-remote
# 输出 GATE: PASS 才发极简指针；FAIL 逐项修完重跑
```

## 清单（脚本自动查）

1. **报告**在交付仓，写明实现 SHA（40 位）、改动、证据路径。
2. **诚实状态**明示：BLOCKED / PARTIAL / 非生产未改生产，不藏失败（flake、timing failure 照实写）。
3. **Manifest** 非空，每条路径文件存在且 SHA256 逐字节对上（路径可为实现仓相对，脚本自动找 impl-snapshot 镜像）。
4. **原始输出**：evidence 含 pytest 原始结果行（`N passed/failed`），不许只写结论数字；含 Python/pytest 版本更佳。
5. **源码+测试进交付仓**：本轮改动的源码与测试必须以.py 原文在仓（impl-snapshot/ 或 lane-x/），.pyc 不算；与实现仓逐字节 cmp 一致。
6. **无秘密**：报告/manifest/evidence/源码扫不到 key/token/私钥样式串；测试只用独立测试凭据。
7. **SHA 回读**：push 后 `git ls-remote` 与本地 HEAD 一致（--check-remote）；指针 SHA 用回读值，**禁止凭记忆/凭子代理转述报 SHA**（A 首轮串成 D 的 SHA 即此因）。

## 人工自审（脚本查不了，送审前过一遍）

- [] 指针三要素对：泳道名、交付 SHA（回读值）、报告路径，三者属于同一泳道同一轮。
- [] 复审阻塞逐条回应：上一轮 REVISE 每条在报告里有对应修复+测试，不漏项。
- [] 新测试在旧代码上应红（回归有效性），报告注明。
- [] 未扩大授权：不改生产、不注入真实 Key、不注册平台、不新增付费；范围外事项标 BLOCKED 等审批。
- [] 同一阻塞连续两轮 REVISE 未过 → 换更强模型接手，不原地打转（用户 2026-12-11 定）。
- [] 并发推仓先 fetch/rebase，冲突不覆盖他人泳道文件；快照刷新不回退其他泳道已入仓源码。

## 指针模板

```
泳道X RevisionN 已交付：交付仓 master <回读SHA前7位>，<报告路径> Revision N 节。请复审 verdict 写回 REVIEWS/。
```
