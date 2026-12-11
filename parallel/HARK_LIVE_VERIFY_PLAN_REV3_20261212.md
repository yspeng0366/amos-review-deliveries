# Hark 小号真实验证操作方案 Rev3（回应 r2 REVISE，2026-12-12）

状态：**方案送审，未执行**。r2 三项阻断逐条修复；
Rev2 已通过部分（180 秒/15 秒/12 次时限、单小号串行、
异常即停、阶段 B 另行授权）全部保留。

## 修复 1：通道标识与会话绑定

- 机制标识：Muse 浏览器任务（browser task），目标浏览器为
  用户手机上的 Muse 应用内浏览器（device browser）。
  助手以浏览器任务在该浏览器内打开/操作标签页，
  与用户手动浏览共用同一浏览器配置与登录态存储。
- 会话绑定步骤：
  1. 用户在应用内浏览器打开 hark.com/chat 并登录小号，
     停留在聊天页，告知助手「已登录」。
  2. 助手启动绑定 device browser 的浏览器任务，
     首步只读回读当前页：域名、路径、显示名、界面截图。
     三项与预期（hark.com / 聊天页 / yuyin）不符即停，
     不输入任何内容——这一步同时证明助手操作的是
     用户刚登录的同一会话，而非另一设备或另一账号。
  3. 核对通过后，同一浏览器任务内输入并提交标记消息一次；
     提交动作由该任务执行并回读界面确认，
     用户全程不手动发送，派发主体可归因。
  4. 后续只读观察在同一任务、同一标签页内完成；
     任务结束即释放，不保留额外会话。
- 显示名仅作目标核对之一，与域名、路径、用户当场确认
  （小号、已登录）共同构成身份判据，不单独使用。

## 修复 2：结构化证据记录与关联判据

执行后提交一条 JSON 记录，字段固定：

```json
{
  "run_id": "hark-stageA-YYYYMMDD-<随机6位>",
  "marker": "<12位十六进制>",
  "marker_generated_at": "<ISO8601>",
  "browser": "device (Muse in-app)",
  "identity_check": {"domain": "hark.com", "path": "/chat",
    "display_name": "yuyin", "screenshot": "<文件>", "sha256": "<哈希>",
    "checked_at": "<ISO8601>"},
  "submitted_at": "<ISO8601>",
  "submit_screenshot": {"file": "<文件>", "sha256": "<哈希>"},
  "reply_text": "<原文>",
  "reply_at": "<ISO8601>",
  "end_screenshot": {"file": "<文件>", "sha256": "<哈希>"},
  "poll_count": 0,
  "verdict": "succeeded|unknown|failed"
}
```

关联判据（全部满足才 succeeded）：
- marker 生成时间 < submitted_at < reply_at，顺序可核；
- 回复出现在同一标签页、同一会话线程中，位于本次提交消息之后；
- reply_text 与 marker 逐字相等，且该回复在提交前界面中不存在
  （身份核对截图可排除旧消息）；
- 三份截图齐全且哈希与记录一致。
任一缺项、会话变化、顺序不明、无法排除旧消息、多条相同回复，
一律 unknown/failed。

## 修复 3：门禁完整执行记录

- 输入：`evidence/hark_plan_rev3_dispatch_input.md`
- 记录：`evidence/hark_plan_rev3_dispatch_gate.txt`
  （含命令、脚本 SHA-256、Python 版本、主机、起时、
  完整输出、退出码）。
- 范围限定：gate PASS 仅许可本轮方案材料提交与送审，
  不构成阶段 A 登录或标记派发授权；阶段 A 执行仍须
  本方案复审 PASS 后用户当场明确点头。

## 阶段划分（不变）

- 阶段 A（本方案申请）：上述通道单标记验证，
  成功结论仅限「受控浏览器通道可派发一条标记」。
- 阶段 B（不在授权内）：适配器真实 transport，
  须阶段 A 证据复审 PASS 后另行授权、单独送审。

## 请求审查方判定

1. 通道标识与四步绑定是否足以证明同一会话与派发主体。
2. JSON 记录与关联判据是否足以审计同一次派发。
3. 门禁记录是否可独立复核且范围无歧义。
