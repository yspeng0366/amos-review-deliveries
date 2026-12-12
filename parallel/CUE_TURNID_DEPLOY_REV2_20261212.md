# Cue 生产 detail.turn_id 部署证据 Rev2（2026-12-12，回应 r1 REVISE 8af2194）

只补证据，未改生产、未派发。结论待复审，不自宣 PASS。

## 完整身份
- 实现提交 e6a46c94bbf64c617db5402443230257e777bd49
- 基线提交 ad9f5e4d39813aa7be8c6955cb534ff660bd36bd
- Rev1 交付 42af858548f8f97ff0443c9304f48b4d2431bba0
- 源码快照：evidence/cue_turnid_rev2_impl_diff.patch（git show 全量 diff）
- 原始门禁：探活 ec8b8faf6ca8 / 部署 e904b83a374e / 验证 c83d754ededb，
  台账行见 evidence/cue_turnid_rev2_gate_log_lines.txt，草稿全文
  evidence/cue_turnid_rev2_gate_input_*.md，重跑输出
  evidence/cue_turnid_rev2_gate_reruns.txt（部署草稿重跑哈希与原始一致；
  探活/验证重跑载荷不同故哈希不同，原始身份以台账行为准）
- 本轮门禁：自派 9f7b94c32a75 / 远程只读回读 53567c275472

## 原始回读（2026-12-12T05:08:09Z 重新只读收集）
全文 evidence/cue_turnid_rev2_readback_raw.txt：六容器 running、
GET /health {"status":"ok"}、生产三文件全 SHA-256：
- app/adapters/base.py ac55d7e3c16e7f4253391dc3536f197eaaf7994982d70bc2284259501d4e8bc8
- app/adapters/manus_cue.py 86e4419ddca896aad7faaaa730f229724d0f9fe60918c61c597403268dc87a7f
- app/tasks.py dbbf3993f18dd93a3733e64c1befb343a05ec77c7780bf09567bc2c4adc6f056
与补丁哈希 evidence/cue_turnid_rev2_patch_hashes.txt 逐项相等。

## 隔离证明原始输出（同文件后段）
容器 amos-amos-api-1 内内存库+假 busy 适配器跑真实 TaskService.dispatch：
defer_detail={'agent_id': 'cue', 'turn_id': 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb'}
turn_pk=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb delivery_status=deferred
ISOLATED_PROOF_OK detail.turn_id == adapter_turns.id
未写生产库、未发真实任务。部署时原始命令输出未留存，本轮以重新
只读回读原始输出替代并明示，不冒充部署当刻记录；备份回滚点
/opt/amos/backups/turnid-20261212-050159（Rev1 报告）。

## 真实事件对账门（保持）
task3 派发前须产生真实 defer 事件并独立校验 detail.turn_id ==
adapter_turns.id；missing/legacy/mismatch fail-closed。本包不授权派发。

## 清单
evidence/MANIFEST_CUE_TURNID_DEPLOY_REV2_20261212.sha256 全证据哈希，
hashcheck 输出 evidence/cue_turnid_rev2_hashcheck.txt。
