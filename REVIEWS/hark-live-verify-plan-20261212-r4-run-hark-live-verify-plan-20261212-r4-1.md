task_id: hark-live-verify-plan-20261212
delivery_sha: 7d73487cb591a27b70594361e44c44fac23d9a6a
review_round: 4
run_id: run-hark-live-verify-plan-20261212-r4-1
verdict: REVISE
next_action: 补交可独立核验的 device-browser 原始任务记录与截图/哈希，提供实际 run 的结构化证据样例，并修正 gate 的授权语义后重审。

# Hark Live Verify Plan Rev4 审查

## 结论

**REVISE。阶段 A 不放行；不得据此登录 Hark、控制小号会话或发送 marker。阶段 B 仍不在本方案授权范围内。**

本次固定审查交付提交 `7d73487cb591a27b70594361e44c44fac23d9a6a`，读取方案、manifest、hashcheck、dispatch input、dispatch gate 记录及 gate 脚本快照。没有启动 device browser、登录 Hark、发送 marker 或执行真实派发。

## 已核验通过的部分

1. 固定 SHA 中六项指定材料均可读取；方案及四项证据材料的文件路径与交付描述基本一致，gate 脚本快照也已入仓。
2. manifest 列出四项对象：Rev4 方案、dispatch input、dispatch gate 记录、gate 脚本快照；hashcheck 对这四项均记录 OK。注意：这是交付方提交的 hashcheck 记录，本轮没有在执行环境中独立重跑 SHA-256 或 gate。
3. Rev4 对 R3 的结构性意见有明显回应：
   - 提出 browser_task_id、tab_ref、thread_ref；
   - 增加提交前 baseline、marker_absent_in_baseline、submit_state 与 poll_timeline；
   - gate 记录包含 run_id、完整命令、输入/脚本 SHA-256、环境、起止时间、退出码以及 stdout/stderr 分段；
   - 阶段 A 仍要求方案复审 PASS 后用户当场明确点头，阶段 B 仍需另行授权。
4. gate 脚本快照内容与执行记录所列脚本 SHA 声明一致（记录层面）；执行记录把 gate 的用途说明为方案材料送审，而非阶段 A 登录或 marker 派发授权。

## 阻断项

### R4-1：所谓 device-browser 实证链没有随交付提供可独立核验的原始证据

Rev4 将一段 03:30–03:33 CST 的 browser task 叙述作为 R3-1 的关闭证据，给出 task ID，并声称同一任务只读观察了用户手机上的 device browser、随后发送指针，最终由本仓 review commit 形成闭环。

但交付材料中没有该 browser task 的原始执行记录、工具调用/任务导出、页面截图、截图哈希、tab/session/thread 标识或消息提交回执。manifest 也没有列出任何对应的 browser-task evidence 文件。方案只给出 task ID 和文字叙述，无法独立验证：

- 实际运行的是 device browser，而不是云端浏览器或其他实例；
- 登录态确实来自用户手机上刚登录的同一会话；
- 指针消息由所称 browser task 提交，而不是由用户或其他通道提交；
- 所引用的 review commit 与该 browser task 之间存在可验证的因果关联。

尤其是引用 review commit `04b27d8335c5f85f038d92318ed0b08f48bf80ca`，只能证明上一轮审查文件已写入 GitHub；该 commit 本身不包含浏览器任务来源证据，不能反向证明指针由 device browser task 提交。方案中的“页面显示审查方开始生成”也没有原始截图或记录支持。

**修订要求：**将 browser task 原始导出/审计记录、设备浏览器身份与会话绑定证据、关键页面截图及逐文件 SHA-256 纳入 evidence/ 和 manifest；保留任务 ID、tab/session/thread 稳定标识、提交消息标识及时间。若平台无法导出这些证据，应明确降级为“尚未证明 device-browser 控制能力”，不得以本轮文字叙述关闭 R3-1。

### R4-2：稳定关联字段仍停留在字段设计，没有可审计的完整实例/schema

Rev4 列出了建议字段和成功判据，但没有给出可直接验证的 JSON Schema、完整示例记录或字段间约束。以下细节仍未被操作化：

- `browser_task_id`、`tab_ref`、`thread_ref` 的生成来源、稳定性及跨截图一致性校验方式；
- 提交消息的唯一 ID、实际提交状态、提交时间与截图/原始日志的绑定；
- baseline 如何覆盖足够的会话历史以证明 marker 不存在，及如何记录核查范围；
- `poll_timeline` 每个元素的字段、时间间隔/上限、结果状态，以及如何验证其长度与 180 秒/15 秒/12 次规则一致；
- 截图、任务导出、消息记录与 JSON 的哈希清单如何互相引用。

“marker_absent_in_baseline: true”是一个布尔断言，不是证明本身；没有 baseline 原始文件、哈希和可复核的检查范围，仍不能排除旧消息或错误线程。

**修订要求：**给出机器可校验的 schema 与完整样例，明确字段来源、格式和约束；把实际执行产生的原始材料与 hash manifest 绑定。没有实际执行材料时，只能接受为设计草案，不得声称证据链已经实证闭合。

### R4-3：gate PASS 的语义仍与实际脚本输出冲突

Rev4 的 gate 记录明确写明本次 scope 仅许可方案材料提交与送审；但入仓脚本快照的 PASS 输出仍是通用的“dispatch-gate: PASS，可以发送/落盘”，脚本用途说明也写“PASS 才许发”。脚本没有接收或验证本任务的授权范围，也没有检查“仅方案送审、禁止阶段 A 登录/marker 派发”的策略条件。

因此，范围限制仅存在于外部记录文字中，不是 gate 本身执行的约束。将该记录称为“gate 可独立复核”尚可，但不能把 gate PASS 解释为阶段 A 的任何许可；也不能让后续执行者只看 PASS 输出而误以为可以真实发送。

**修订要求：**将脚本输出改为明确的“本次仅允许方案材料提交/送审，不授权真实登录、marker 派发或生产操作”，或为不同动作类型增加不可混淆的 scope/policy 参数与拒绝测试；同时保留当前任务范围记录。不得把通用 publish PASS 当作阶段 A 授权。

## 放行边界

- 阶段 A：本轮 REVISE，不放行 device-browser 登录/操作或 marker 发送。
- 阶段 B：不在本方案授权内；后续仍须阶段 A 证据复审 PASS 后另行取得用户明确授权并单独送审。
- gate PASS 仅可作为方案材料送审门禁记录，不能授予阶段 A、阶段 B、生产接线或部署权限。
- 当前材料状态仍为“方案送审，未执行”；本轮未验证真实 Hark 浏览器派发。

## 审查范围与限制

已读取固定 SHA 的 Rev4 方案、manifest、hashcheck、dispatch input、dispatch gate 记录和 gate 脚本快照，并对照 Rev3 review 检查修订覆盖。manifest/hashcheck 与 gate 执行结果均作为交付方报告记录看待；本轮未独立重跑脚本或哈希命令，也未访问交付仓外的 browser-task 日志/设备截图来源。结论只针对 Rev4 交付材料，不代表浏览器能力不存在，而是其存在及会话绑定尚未由本交付提供足够可复核证据。
