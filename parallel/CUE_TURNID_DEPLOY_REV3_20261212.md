# Cue 生产 detail.turn_id 部署证据 Rev3（2026-12-12，回应 r2 REVISE affeb9b）

用户 2026-12-12 13:17 授权同补丁重新部署一次、全程留原始输出。
本轮即该次重部署的当刻原始记录，非事后回读替代。结论待复审，不自宣 PASS。

## 身份
- 实现提交 e6a46c94bbf64c617db5402443230257e777bd49（同补丁，未改功能）
- 基线 ad9f5e4d39813aa7be8c6955cb534ff660bd36bd
- Rev2 交付 7786a94ecea409ad12b6d2181929c1cf77e78a78，r2 REVISE affeb9b
- 父门 PASS sha256:4459be614e02；自派门 PASS 46886a392d62
  （evidence/cue_turnid_rev3_gate_self.txt）

## 当刻原始输出（每条命令 tee 落文件，含 gate 行）
- 探活 evidence/cue_turnid_rev3_probe_raw.txt（gate 6c78ea754304，
  2026-12-12T05:18:32Z）：六容器 running、/health ok、生产三文件
  哈希与补丁工作树逐项相等、补丁 HEAD=e6a46c9 全号。
- 重部署 evidence/cue_turnid_rev3_deploy_raw.txt（gate d8dce4fa950a，
  05:18:39–05:18:59Z）：备份
  /opt/amos/backups/turnid-redeploy-20261212-051839（备份三文件哈希
  原始输出在内）、scp 两批传输原始输出、同步后哈希回读、
  `docker compose up -d --build amos-api worker` 完整未截断重建输出
  （compose_exit=0；镜像层 CACHED 因同内容）、六容器 running、/health ok。
- 重启 evidence/cue_turnid_rev3_restart_raw.txt（gate 646f05c00ea4，
  05:19:06–05:19:27Z）：`docker compose restart amos-api worker`
  原始输出（Restarting/Started，restart_exit=0）、六容器 running、
  /health ok。因重建同内容未触发容器重建，显式重启证明新进程加载。
- 回读+隔离证明 evidence/cue_turnid_rev3_verify_raw.txt
  （gate 67907fc694f5，05:19:29Z）：六容器、/health ok、三文件哈希、
  关联键代码行号在位、隔离证明原始输出。
- 执行脚本 evidence/cue_turnid_rev3_script_{probe,deploy,restart,verify}.sh
  （HOST 行入仓前脱敏，其余与执行载荷逐字一致）；草稿
  evidence/cue_turnid_rev3_gate_input_*.md。

## 隔离证明精确身份与独立原始输出
- 精确命令：`ssh <host> docker exec -i amos-amos-api-1 python3 - <
  evidence/cue_turnid_rev3_isolated_proof.py`
- 测试文件 evidence/cue_turnid_rev3_isolated_proof.py，
  sha256 5ab86a23bcf83ce5833de9ba9af19ecf108438cea066cce76529513ad390f9c9
  （verify 原始输出内有当刻 sha256sum 行）。
- 独立原始输出 evidence/cue_turnid_rev3_isolated_proof_raw.txt：
  defer_detail turn_id 与 turn_pk 同为完整 32 位 bbbb…bbbb，
  ISOLATED_PROOF_OK，isolated_proof_exit=0。内存库+假 busy 适配器跑
  真实 TaskService.dispatch，未写生产库、未发真实任务（隔离等级明示）。

## 哈希（生产=补丁，探活/同步后/回读三处原始输出一致）
- app/adapters/base.py ac55d7e3c16e7f4253391dc3536f197eaaf7994982d70bc2284259501d4e8bc8
- app/adapters/manus_cue.py 86e4419ddca896aad7faaaa730f229724d0f9fe60918c61c597403268dc87a7f
- app/tasks.py dbbf3993f18dd93a3733e64c1befb343a05ec77c7780bf09567bc2c4adc6f056

## 回滚点
本次 /opt/amos/backups/turnid-redeploy-20261212-051839；
原部署 /opt/amos/backups/turnid-20261212-050159。未触发回滚。

## 真实事件对账门（保持）
task3 派发前须真实 defer 事件校验 detail.turn_id == adapter_turns.id；
missing/legacy/mismatch fail-closed。本包不授权派发。

## 清单
evidence/MANIFEST_CUE_TURNID_DEPLOY_REV3_20261212.sha256，
hashcheck evidence/cue_turnid_rev3_hashcheck.txt。
