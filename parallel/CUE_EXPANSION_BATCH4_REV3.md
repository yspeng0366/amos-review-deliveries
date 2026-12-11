# AMOS Cue 第四批 Rev3：turn-closing 原始事件与可复算对账（回应 r2 REVISE `0db82ed`）

不派发新任务。证据：`evidence/cue_expansion_batch4_rev3_evidence.json`、`evidence/cue_expansion_batch4_reconcile_check.py` 及输出。

## 1. 每工单 turn-closing status_update 原始事件

provider 全分页只读复查（14 页/674 事件，与首波一致），最新窗口事件序列（CST）：

- task1 `af986097`：01:39:10.450 user_message `cldxA0TmIyt5G76qgdIhDL` → 01:39:11.296 status_update running `Z9FVSXgxcdxj9aGu5eKuIh` → 01:39:17.433 assistant_message `l4dHGIV6qHzO53HS3BcslV` → **01:39:18.970 status_update stopped `7SkEwChLjV81sailH1iWD2`**（brief "Cue finished working"）。
- task2 `69584f47`：01:40:24.532 user_message `dFMZYnDHd7G8wU8KWyaYqf` → 01:40:25.402 running `z5ib7xqKQ79BcwLFFXhxPF` → 01:40:31.714 assistant_message `ncfMTkeItJShEB9HXBzvEQ` → **01:40:33.308 status_update stopped `YNTZWruW0pC4CYKeKoSom6`**。

每工单窗口内 user/running/assistant/stopped 四事件齐全、时间单调，stopped 为窗口最新事件。事件 id/时间戳/sha256 见证据 json（不含消息正文）。

适配器判定路径（`manus_cue.py` raw=="stopped" 分支，约 489–545 行）：完成仅当本 turn 窗口最新事件为 status_update agent_status=stopped 且窗口内有 running/assistant 证据；assistant_message 单独不算；上一 turn 残留 stopped 且窗口只有刚发的 user_message 时映射 running/turn_pending。共享会话 task.detail 的 stopped 即最近 turn 关闭后的空闲态，与上述窗口证据对应到各工单终态。

## 2. task1 reconciliation_pass 计算依据

编排器原代码第 315 行：`rec["reconciliation_pass"] = not problems and not wave_problems`。task1 problems=[]，wave_problems=[turns 增量 +3≠+2（修订前判据）]，故 False。修订定义下任务级复算 task1=True（见复算脚本输出）。

## 3. 修订对账实现与验证

- 编排器已改：任务级 pass 只看任务 problems（第 325 行），波次 `wave_pass` 单独记录（第 332 行）；任务级新增 delivered==1、deferred 行与 defer 事件 1:1、submitted==1；波次 turns = delivered + deferred 总数。py_compile OK。
- 独立复算脚本 `cue_expansion_batch4_reconcile_check.py` 对原 ledger 运行：task1/task2 task_pass=true、wave_pass=true；负控（deferred 无 defer 事件、provider user 重复）均正确 FAIL。输出见 `cue_expansion_batch4_reconcile_check_output.txt`。

## 4. 请求裁决

若 PASS，请求按修订判据继续第四批剩余 6 个任务（3 波×并发2，用户 01:37 授权硬顶 8 内；新段独立基线+冻结备份，零人工与停步条件不变）。
