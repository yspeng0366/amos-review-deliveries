# 小豆 / Today / Hark 接入复核 Revision 1

- Verdict: **PASS（限定范围：当日只读接入状态复核及我方阻断/注册表回归）**
- 固定交付 commit: `4816a496eaf0d2dcefee41d7a2aa7b1d5834707f`
- 报告: `parallel/AGENT_ACCESS_RECHECK_REPORT.md`
- 声明实现 SHA: `7bfcdcec06a1019b0c8a8a4640d7587b064f3430`
- 日期: 2026-12-11

## 1. 最终 Verdict

接受本轮只读复核：小豆（报告所指 ByteDance 独立 App）、Today 国内版、Hark Pro 均继续 **BLOCKED / Manual Handoff**，无证据表明官方已开放可供第三方 Agent 入站派发的任务 API、MCP Server 或 Webhook。当前应继续阻止自动派发，不通过模拟浏览器/脚本绕过产品限制。

本 PASS 仅表示本轮状态复核、我方注册表/协调器阻断策略和所交付测试证据在限定范围内通过；不表示三家产品已接入，不表示外部官方接口不存在的结论具有永久性。

## 2. 固定 SHA 下已核对内容

检查了：
- `parallel/AGENT_ACCESS_RECHECK_REPORT.md`
- `evidence/MANIFEST_AGENT_ACCESS_RECHECK.sha256`
- `evidence/agent_access_recheck_tests.txt`
- `impl-snapshot/app/coordinator.py`
- `impl-snapshot/app/cards/xiaodou.json`
- `impl-snapshot/app/cards/today.json`
- `impl-snapshot/app/cards/hark.json`
- `impl-snapshot/tests/test_coordinator.py`

### 我方安全门

- `BLOCKED_AGENTS` 明确包含 `today`、`hark`、`xiaodou`，并为各自保留阻断原因。
- 自动选择只考虑可机器派发且 submit 能力已验证、状态为 configured/healthy 的 Agent。
- 必需 Agent 被阻断时，计划进入 blocked / approval_required，不静默替换，不创建子任务。
- 三张 Agent card 将 submit/status/result/cancel/continue/webhook 标为 unknown，stream 标为 unsupported，manual_handoff 标为 supported，test_status 为 unverified；没有伪造接口能力。
- 小豆与 doubao 作为不同 agent identity 保留，测试显式断言二者独立，避免把模型 API 或同名产品误认为小豆 App 的 Agent 接口。

### 测试证据

交付原始日志：`test_coordinator.py + test_registry.py`，16 passed，6.43s。快照包含 Coordinator 测试与三张 Agent card；本次检查测试内容和日志，没有在独立环境重新运行，也未独立重算 manifest 中所有 SHA256。交付仓该 SHA 的 push workflow runs 与 combined status 均为空，因此本轮 CI 状态为 **BLOCKED / 无可见记录**，不得宣称 CI PASS。

## 3. 外部产品状态与边界

### 小豆（ByteDance App）

报告明确以 App Store 产品 ID `6815582077` 指向字节旗下独立个人助理 App，并与“豆包”模型 API 区分。公开检索未发现该 App 面向第三方 Agent 的官方任务 API、入站 MCP Server 或 Webhook 公告。火山方舟/豆包模型推理 API 不构成该产品 Agent 的任务接入接口。

注意存在其他同名“小豆”品牌、模型 API 聚合平台及支付开放平台；不得仅凭名称或同名网站把它们视为报告所指 ByteDance App。未来复核应继续用 App Store 产品 ID、运营主体和官方文档三者交叉消歧。

### Today 国内版

当日公开资料未发现 todayai.cn 面向第三方 Agent 的官方任务 API、入站 MCP Server 或 Webhook 文档。官网用户协议对恶意请求、异常高频调用、自动化注册、批量操作等行为有限制，但这类条款本身不能单独证明不存在官方 API；本次 BLOCKED 判断基于未找到官方开发者入口/接口文档，而非将客户端连接器能力误读为入站能力。

### Hark Pro

报告记录当日实读 `https://www.hark.com/terms` 第 3.2.5 条：未经明确许可，不得通过 bots、scripts 等自动化措施访问服务。可访问的条款转录资料亦记录了该自动化访问限制；本次审查工具未能直接打开 Hark 官方 terms 页面，因此将“当日实读”作为交付方提供的现场证据，而不声称审查方重新抓取了官方页面。未见 Hark Pro 官方开发者 API、外部可调用 MCP Server 或 Webhook 文档。

因此 Hark 不得通过浏览器脚本、bot 或其他自动化访问方式模拟接入，除非 Hark 明确授权或正式开放相应开发者接口并更新适用条款。

## 4. 未关闭项与后续触发条件

- 三者均 BLOCKED / Manual Handoff，未发生状态变化。
- Cue 单账号真实 API 闭环仍是优先接入目标；本轮不改变顺序。
- 只有在目标产品正式发布第三方开发者平台、入站任务 API/MCP Server/Webhook，或明确授权自动化访问后，才重新评估接入。
- 届时需独立验证鉴权、权限范围、配额、幂等、状态查询、结果回收、撤销和审计；不得把客户端方向 MCP、模型推理 API 或同名产品接口替代为 Agent 入站能力。
- 未注册新账号、未注入密钥、未改生产、未做模拟自动化接入。

## 5. 最终结论

**PASS（限定范围：三 Agent 当日只读状态复核 + 我方 Coordinator/Registry 阻断策略及 16 项测试证据）。**

小豆、Today、Hark 仍为 **BLOCKED / Manual Handoff**；CI 本轮无可见 workflow/status 记录；项目整体仍为 **PARTIAL**。本 verdict 不构成 Provider onboarding 或生产部署授权。
