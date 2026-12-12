# Today 国内版单账号接入方案+验证清单（离线包，2026-12-12）

dispatch-gate PASS sha256:2413f2235e80。状态 PARTIAL / BLOCKED（官方入站通道缺失）。
未登录、未发真实消息、未接生产、未碰凭据原文。本包只做离线方案与台账模拟，不自宣 PASS。

## 1. 现状核查（带出处）

- 身份锁定：Today 国内版，齐俊元团队，销售方汇核智能（上海），官网 todayai.cn。
  M2-1B 官方核查（2026-12-10）：无开放平台、无第三方 API；其 MCP 为 Client 方向
  （Today 调用外部连接器，非反向被调用），只能 manual handoff。
  出处：~/memory/people/today.md（M2-1B 条）；台账
  ~/workspace/goals/amos-multi-agent-hub-and-cue-integration/files/AMOS-当前状态与任务交接清单-20261210.md
  「小豆 / Today 国内版 / Hark Pro：M2-1B 已查无官方入站任务 API/MCP」。
- Registry 现状：`today` status=unverified、verified_at=null、secret_ref=null、
  adapter_type=manual_handoff；capability card test_status=unverified、protocol=unknown、
  known_limits 明记「BLOCKED for automation: no official third-party API/MCP server/webhook
  (todayai.cn); MCP client direction only.」出处：source_snapshot/app/cards/today.json。
- 账号状态：无证据显示用户已注册/持有 Today 国内版账号；2026-12-09 Google「Today」应用
  授权是另一产品，已关闭不重问，不得当作本成员账号证据。出处：~/memory/people/today.md。
- 2026-12-11 叠号复审维持：Today still BLOCKED。出处：~/memory/people/ldjx7.md、
  chatgpt.md 同日条。
- 本轮公开资料复查（2026-12-12）：搜索结果中 core.today 的 MCP Server/API 是同名不同
  产品（模型调用计费平台），明确排除，不混入本成员。第三方笔记称国内版可绑微信作对话
  入口、接邮箱/飞书/钉钉等办公连接器（skyao.net 学习笔记，非官方），这仍是
  「Today 向外连」或「用户本人对话入口」，不是 AMOS 可调用的入站任务接口；未核实前
  不作为接入路径依据，仅列为真连前待核项。

## 2. 接入路径分级（单账号、独立验收）

- 路径 A（首选，当前不存在）：官方入站 API / MCP Server / Webhook。一旦官方开放，
  按 Cue/Hark 同款流程：contract 固定 → 离线模拟全绿 → 方案复审 → 用户当场授权真连。
  监测方式：每轮成员线启动时只读复查官方站/开放平台公告，不登录。
- 路径 B（待核，不预设可用）：用户本人绑定的官方对话入口（如微信绑定、邮箱连接器）。
  前提三项全满足才可进入验证设计：①官方条款允许该用法且非模拟登录/协议复用；
  ②入口确为用户本人账号、由用户本人绑定；③能形成可对账的单标记闭环（见 §4）。
  任一不满足即回落路径 C，不绕、不逆向、不复用社区协议（card known_limits 已明记）。
- 路径 C（当前唯一成立）：结构化 manual handoff。AMOS 生成带唯一标记的任务包，
  用户本人粘贴/发送，回收回复后按标记对账入台账。明确标注 manual，不冒充自动接入，
  capability gate 继续拦截自动派发（M2-FINAL-R1 既有机制）。

## 3. 身份核对（真连前，任一不符即停）

1. 产品身份：官网域名 todayai.cn、应用名/开发方与 M2-1B 锁定一致；同名产品
   （core.today、Google Today 等）一律排除。
2. 账号身份：用户本人账号、本人登录；只记录显示名与核对时间，不记录密码/验证码/
   cookie/token，不截图含秘密区域。
3. 通道身份：所用入口的官方说明页可查、方向为入站（AMOS→Today）而非 Client 向外连；
   方向不清按不存在处理。

## 4. 单标记验证设计（路径 A/B 成立后才执行）

- 标记：每次验证生成唯一 marker（如 AMOS-TODAY-YYYYMMDD-<随机6位>），任务内容仅要求
  原样回显 marker，无副作用、无外发、无付费动作。
- 发送前：台账先登记 (marker, idempotency_key, 状态=prepared)，再发送；发送动作只许一次。
- 回收：回复须含 marker 且逐字相等才记 succeeded；超时/畸形/标记不符记 unknown，
  unknown 只允许只读核对或人工裁定，绝不隐式重发；同 idempotency_key 再调用直接
  duplicate_suppressed。
- 对账：台账三方核对——prepared 登记、发送回执、回复 marker；任一缺失记 partial/unknown，
  不升级 registry 状态。单次成功只记「单标记验证通过（scoped）」，不写 fully verified；
  连续两轮不同 marker 成功且复审认可后，才议 registry 状态变更。

## 5. 恰好一次/对账离线模拟（本包证据）

- 实现：evidence/today_ledger_offline_tests.py（纯内存台账，无网络/账号/秘密）。
- 覆盖：正常单标记闭环、重复 key 抑制、响应丢失 unknown 不重发、marker 不符 unknown、
  未登记发送拒绝、迟到回复不接受、对账缺项 partial。
- 原始输出：evidence/today_ledger_offline_tests_output.txt。

## 6. 停止条件

- 身份三核任一不符；条款不允许或方向不清；出现验证码/风控/付费墙；回复 marker 不符；
  unknown 出现后需重发才能继续；用户未当场授权。命中即停在当前层，如实记录，不换说法重试。

## 7. 证据要求

- 每轮：marker、时间戳（Asia/Shanghai）、通道类型、台账状态迁移、回复原文中 marker 行、
  截图仅限无秘密区域；秘密原文永不入仓/入聊天。
- 交付：manifest sha256、gate 输入全文与原始输出、测试原始输出、提交号、远端回读。

## 8. 真连前门（用户动作）

1. 用户当场明确授权本轮真连（路径与范围写明）；
2. 用户本人完成登录/绑定，助手不经手密码验证码；
3. 若走路径 B，先共同核对官方条款与入口方向（§2 前提三项）；
4. 账号若尚未注册，注册与否由用户决定，本包不预设。
在此之前，Today 保持 unverified / manual_handoff / BLOCKED for automation，整体 PARTIAL。

## Rev2 修订（2026-12-12，回应 r1 TODAY-PLAN-R1-1）
标记比较改逐字节精确：`Ledger.reply()` 不再 strip 或任何规范化，收到值原样保留入账本作证据；首/尾/双侧空白、换行、制表、不换行空格变体一律 unknown 不成功。离线测试 10/10（原 7 + 新增 3 组负测），原始输出 evidence/today_ledger_offline_tests_output.txt。边界不变：未注册、未登录、未发消息、未接生产，Today 仍 unverified/manual_handoff/BLOCKED for automation。
