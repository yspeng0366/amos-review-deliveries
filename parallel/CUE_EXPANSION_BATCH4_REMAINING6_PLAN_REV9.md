# Cue 第四批剩余 6 任务派发计划 Rev9（回应 r8 REVISE `b18cf43`）

dispatch-gate PASS sha256:2cf40f739b60。本文件请求计划审查，PASS 前不派发。

## 1. 授权证据
用户 2026-12-12 **02:39 CST 明确授权第四批剩余 6 个任务**（主聊选项确认，原话经主代理转达本执行段；此前 01:37 授权整批 8 个，wave1 2/8 已完成 r7 PASS）。本计划只执行剩余 6，不超硬顶 8、不重试已完成任务、其他 agent 不碰。

## 2. 逐任务清单（只读文本，Cue 单账号，requester=cue-expansion-batch4）
每任务 objective 末尾附唯一工单号 `AMOS-OPS-20261212-<8hex>` 并要求末行注明；只输出文本、不执行操作。
- 波2 task3「unknown 自动续驱验收标准」/ task4「灰度扩围波次设计」
- 波3 task5「注册表健康巡检模板」/ task6「事件链审计要点」
- 波4 task7「额度守护规则草稿」/ task8「并发2验收报告栏目」
（objective 全文与 wave1 同源 orchestrator TASKS[2:8]，派发时逐字入 ledger confirmation。）
派发边界：每波两任务先后 planned（间隔秒级）再交错轮询等待，构成并发 2；单任务终局超时 600s、unknown 持续 240s、child 终局后 parent 合成 300s，任一触发停批且禁止人工 coordinator/run、禁止自动补位/重试；波间门：本波对账全过 + health/ready 200 + registry healthy rev6 + 六容器 restart 不变 + unknown/in_flight=0，才进下一波。

## 3. 预算（credits，Manus 额度单位）
批前基线实读（预期约 1300）；低水位 <1000 停批；每波扣费 = 波前−波后，硬上限 200/波（即单任务均摊上限 100，额度接口只给总量故以波为最小可观测窗口）；整批累计扣费硬上限 600；任一超限立即冻结后续波次并报告，不续派。

## 4. 备份/回滚/监控
派发前新冻结备份：pg_dump 落 VPS 备份目录，记录路径/字节/sha256，`pg_restore --list` 校验 TOC 可解析，备份前后计数不变才开波。回滚触发：数据损坏或计数异常不可对账；回滚由 MM 执行入口为停 worker→pg_restore 恢复→health/counts/registry 复验，回滚本身须用户另行确认（本计划不预授权恢复覆盖）。监控：编排器每 10s 轮询任务状态、每波基线+credits 实读；任一监控读取失败即 fail-closed 停批。

## 5. 三路逐项对账映射（r7 v5 判据）
每任务逐值闭合链：ticket ↔ parent/child task_id ↔ dispatch（PK=child，恰 1 completed）↔ delivered turn（恰 1）↔ request_id（全局唯一且与 submitted 事件嵌套 request_id 逐值相等）↔ provider 工单（user×1+assistant×1，ticket 在 objective 与 result 中）；turn 集合封闭（仅 delivered/deferred，deferred 须 typed defer 事件配对）；窗口 newest-first stopped。全局增量每波：tasks+4/dispatches+2/delivered+2/succeeded+4/unknown 0/in_flight 0，turns = 2+deferred 数。任一项无法逐值闭合即停批，汇总相等不替代逐项关联。完成后 ledger/报告/manifest 推仓固定 SHA 送审。
