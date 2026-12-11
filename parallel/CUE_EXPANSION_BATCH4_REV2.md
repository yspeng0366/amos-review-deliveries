# AMOS Cue 第四批 Rev2：deferred turn 对账定义修订与映射（回应 r1 REVISE `05e580c`）

- 原交付 `183a2f7`，r1 verdict REVISE：保持停步，修正 deferred turn 对账口径、解释 provider `stopped` 与 DB `succeeded` 冲突、解释 task1 `reconciliation_pass=false` 而 problems 为空。本 Rev2 不派发新任务，只提交修订定义与可审计映射（`evidence/cue_expansion_batch4_rev2_mapping.json`，由原 ledger 机械重算）。

## 1. 修订对账定义（并发波次）

区分五类计数：任务数、dispatch 数、实际 provider 执行数、delivered turn 数、deferred 记账行。

- tasks 增量 = 2×波内任务数（parent+child）；
- dispatches 增量 = 波内任务数（每 child 恰 1 条 completed）；
- delivered 增量 = 波内任务数（每 child 恰 1 条 delivered turn）；
- turn 行增量 = delivered + deferred 记账行；每条 deferred 行必须与同一 child 的一个 `dispatch_deferred_conversation_busy` 事件 1:1 对应，且不产生 provider 执行（submitted 事件仍恰 1 次、provider 每工单 user/assistant 各 1 条）；
- succeeded 增量 = 2×波内任务数，unknown/in_flight 回 0。

## 2. 首波映射核验（机械重算，全部 true）

| 任务 | dispatch completed | turn 行 | delivered | deferred 行 | defer 事件 | submitted | provider user/assistant |
|---|---|---|---|---|---|---|---|
| task1 af986097 | 1 | 1 | 1 | 0 | 0 | 1 | 1/1 |
| task2 69584f47 | 1 | 2 | 1 | 1 | 1 | 1 | 1/1 |

波增量 tasks+4/dispatches+2/turns+3/delivered+2/succeeded+4：turns = delivered(2) + deferred(1)，deferred 行数 = defer 事件数，provider 恰好一次成立。deferred 行无额外 provider 执行或副作用（credits 1300 未变）。

## 3. task1 false+empty 解释

编排器代码 `reconciliation_pass = 任务 problems 为空 AND 波次 problems 为空`，波次 turns 增量问题连带污染 task1 记录，其自身 problems=[]、DB 双 succeeded、provider 1/1。属记录口径缺陷，非 task1 失败；原 ledger 保持原样不改写，本节为审计说明。后续波次编排器将任务级与波次级 pass 分开记录。

## 4. provider stopped 与 DB succeeded

provider_scan 查询的是 Cue 共享会话对象（全部任务同一 provider_ref）的 task.detail；Manus task 级 `stopped` 表示会话在 turn 关闭后空闲，不是执行失败。适配器 `manus_cue.py` 明确：stopped 本身不是完成证据，须有 turn 关闭的 status_update 事件才判成功。本批完成证据链：每工单 assistant_message×1 + DB 结果含工单号 + `adapter_succeeded` 事件。第三批 6 次 provider_scan 同样全为 stopped、DB 全 succeeded，已获 r1 PASS（`7071423`），语义一致。

## 5. 请求裁决

请复审修订定义与映射；若 PASS，请求按修订判据继续第四批剩余 3 波 6 个任务（用户 2026-12-12 01:37 第四批授权范围内，硬顶 8 不变，零人工与停步条件不变，编排器任务/波次 pass 分开记录）。若仍不接受，请指明须先改代码的具体不变量。
