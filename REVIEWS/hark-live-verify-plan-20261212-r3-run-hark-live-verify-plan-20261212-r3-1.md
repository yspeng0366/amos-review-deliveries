task_id: hark-live-verify-plan-20261212
delivery_sha: 8dba0332de37645f9f86f49bf565f3e24da50c40
review_round: 3
run_id: run-hark-live-verify-plan-20261212-r3-1
verdict: REVISE
next_action: 提供可核验的浏览器控制入口与同会话绑定证据，补齐稳定会话/消息关联字段，并提交可独立复核的 gate 命令、脚本来源和完整输出后重审。

# Hark Live Verify Plan Rev3 审查

## 结论

**REVISE。阶段 A 不放行；不得据此登录 Hark、控制浏览器或发送 marker。阶段 B 仍不在本方案授权范围内。**

本次审查固定在交付提交 `8dba0332de37645f9f86f49bf565f3e24da50c40`，仅审查该提交中的方案、manifest、hashcheck、dispatch input 与 dispatch gate 记录。未执行 Muse 浏览器操作、未登录 Hark、未发送 marker，也未调用任何真实派发通道。

## 已核验通过的部分

1. 固定 SHA 中的五项指定材料均已读取；未使用移动分支替代审查对象。
2. 独立按 UTF-8 文件内容重算 manifest 中三项 SHA-256，结果全部匹配：
   - `parallel/HARK_LIVE_VERIFY_PLAN_REV3_20261212.md`：`3cd312c312da66d4d4df6b39aaa3e2491c22523455eb1e0aeed75e7aa4d8148d`
   - `evidence/hark_plan_rev3_dispatch_input.md`：`13e0027bd52f0e295c8327e47da1da52ed6f5acdc94e9081bca150ba8348e91a`
   - `evidence/hark_plan_rev3_dispatch_gate.txt`：`3fadd7e9f0cc9ef0c266c95fba2314b6ef0026a1572c938a2265eb94ad93ae07`
   hashcheck 的三条 OK 与 manifest 覆盖的三项文件一致。该核验只证明固定交付内容与 manifest 一致，不证明 gate 执行本身正确。
3. Rev3 保留了 Rev2 的数值化等待边界（180 秒、15 秒间隔、最多 12 次）、单小号串行、异常即停、不重试规则。
4. 结构化 JSON 记录已加入 run_id、marker、生成/提交/回复时间、截图文件与哈希、poll_count 和 verdict；并规定只有满足时间顺序、同线程逐字匹配及截图哈希条件才可判 succeeded。
5. dispatch input 明确本轮只修改方案、提交送审，不登录、不派发、不接生产；gate 输出也将 PASS 限定为方案材料提交与送审，不构成阶段 A 登录或 marker 派发授权。阶段 A 仍要求本方案复审 PASS 后用户当场明确点头，阶段 B 另行授权。

## 阻断项

### R3-1：浏览器控制机制仍未达到可核验的能力证明

Rev3 将机制命名为“Muse 浏览器任务（browser task）”，并描述目标为用户手机上的 Muse 应用内浏览器，声称助手浏览器任务与用户手动浏览共用同一浏览器配置和登录态存储。但交付仍未提供：

- 可识别的实际工具/能力标识、调用入口或能力文档；
- 该 browser task 如何被绑定到用户手机上的 device browser，而不是云端/另一设备/另一浏览器实例；
- 用户登录后，登录态如何安全、可验证地交接给助手任务；
- 可核验的既有只读操作记录或不发送消息的 dry-run 证据，证明上述机制真实存在且可用。

方案中的“首步只读回读域名、路径、显示名、截图”是未来执行步骤，不是当前机制可用性的证据。页面信息可以核对目标页面，但不能单独证明浏览器实例、登录态来源及控制主体。因而“同一浏览器配置与登录态存储”以及“这一步同时证明同一会话”的表述目前属于未经证实的断言。

**修订要求：**提供实际能力标识和可审计的调用/会话绑定证据，说明如何确认用户登录的浏览器实例被同一助手任务接管，并在不发送 marker 的情况下验证只读回读能力。若不能提供，则将阶段 A 目标改为人工操作验证，并明确其不能证明助手/AMOS 浏览器通道具备派发能力。

### R3-2：结构化记录仍缺少稳定会话与消息级关联键

Rev3 的 JSON 结构和时间顺序规则较 Rev2 有明显改善，但字段仍不足以唯一绑定一次派发：

- 没有稳定的 browser task ID、tab/window ID 或 session/thread ID；`browser: "device (Muse in-app)"` 只是类型描述，不是实例标识。
- 没有提交消息的唯一标识或可审计的提交状态字段；`submitted_at` 和 submit screenshot 不能单独证明本次 marker 对应的具体消息由该任务提交。
- 关联规则要求回复在同一标签页/线程且位于提交之后，但没有定义如何记录和复核该线程/标签页身份。
- “身份核对截图可排除旧消息”不充分：未规定截图必须覆盖完整相关历史/基线视图，也未规定如何证明 marker 在提交前不存在于该会话中。
- `poll_count` 只有次数，没有每次只读轮询的时间/结果记录，难以复核 180 秒窗口内的观察过程。

**修订要求：**为实际任务、tab/session/thread 和提交消息提供稳定标识（可脱敏但须在同一 run 内一致），记录提交动作的可见状态/时间及只读观察时间线；明确提交前基线如何排除旧 marker，并把这些字段纳入截图/原始记录哈希清单。无法证明同一会话或同一消息时必须为 unknown/failed，不得判 succeeded。

### R3-3：dispatch-gate 记录仍不能独立复核执行

Rev3 相比 Rev2 增加了命令、脚本 SHA-256、Python 版本、主机、起始时间、PASS、退出码及范围说明，范围歧义已基本关闭。但仍有以下缺口：

- 命令写为 `dispatch-gate.py <dispatch_input> --kind=publish`，`<dispatch_input>` 是占位符，不是实际传入路径/参数。
- 只提供脚本 SHA-256，没有脚本源文件、固定版本/commit 或可取回的内容，因此无法独立检查 gate 实际执行的逻辑。
- 记录没有区分 stdout 与 stderr，也没有提供可识别的执行/run ID；“完整输出”是文件自述，无法从记录判断是否省略了输出。
- gate 输出引用仓库外 `hidden_files/hark-plan-rev3-dispatch-20261212.md`，只显示输入 SHA-256 的 12 位前缀；manifest 中 dispatch input 的完整 SHA-256 与该前缀吻合，但缺少完整输入路径、完整 digest 和明确的实际命令参数映射。

**修订要求：**记录真实执行命令及完整参数、实际输入路径和完整 SHA-256；提供可取得的 gate 脚本内容或不可变版本引用；保留完整 stdout、stderr、退出码、执行时间和唯一执行标识。若脚本/环境因私有路径不能公开，可提供可验证的不可变内容摘要与受控审查方式，但不能只留下无法取回的哈希声明。

## 放行边界

- 阶段 A：本轮 REVISE，不放行登录、浏览器操作或 marker 发送。
- 阶段 B：不在本方案授权内；即使阶段 A 后续通过，也必须另行取得用户明确授权并单独送审。
- dispatch gate PASS 仅是本轮方案材料送审门禁，不构成真实登录、marker 派发、生产接线或部署授权。
- 当前材料状态仍为“方案送审，未执行”；本轮没有证明任何真实浏览器通道已运行。

## 审查范围与限制

已从固定 SHA 读取方案及四项证据材料，独立重算并核对 manifest 中三项文件哈希，并对照 Rev2 审查意见检查修复情况。未运行交付方 dispatch gate，未访问其仓库外 hidden_files 文件，未取得或执行 gate 脚本，未启动浏览器任务，也未执行 Hark 登录或真实派发。
