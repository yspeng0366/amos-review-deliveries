# 小豆/Today/Hark 接入状态复核报告（只读核查）

状态：三者均 BLOCKED，无变化（与 2026-12-10 M2-1B 核查结论一致）；项目整体仍 PARTIAL。
非生产只读核查：未注册新账号、未改生产、未注入密钥、无代码改动。
实现 SHA（核查时当前版）：7bfcdcec06a1019b0c8a8a4640d7587b064f3430（amos-fix-wt）
核查日期：2026-12-11。基线：M2-1B（2026-12-10，官方公开资料核查）。

## 结论总表

| Agent | 现状态 | 官方入站任务 API/MCP Server/Webhook | 变化 |
|---|---|---|---|
| 小豆（字节，豆包旗下独立 App） | BLOCKED，Manual Handoff | 无；MCP 为客户端方向（小豆向外调插件） | 无 |
| Today 国内版（todayai.cn） | BLOCKED，Manual Handoff | 无；连接器/MCP 为客户端方向 | 无 |
| Hark Pro（Hark Labs Inc.） | BLOCKED，Manual Handoff | 无；且条款禁未授权自动化 | 无 |

## 逐个证据（2026-12-11 当日复核）

### 小豆
- 产品仍为邀请制公测的独立个人助理 App（2026-11-24 开启公测），插件广场/系统权限为其向外调用方向；当日检索未见官方开发者平台、任务 API、入站 MCP Server 或 Webhook 公告。
- 火山方舟豆包大模型 API 是模型推理接口，不能冒充小豆产品 Agent 接通（M2-1B 既定口径不变）。
- 若开放需备：官方开发者账号/应用审核、任务级 API 或 MCP Server 文档、鉴权方式（OAuth/Key）、配额与计费口径。

### Today 国内版
- 国内官网 todayai.cn，连接器以国内办公入口为主（飞书/钉钉/企微/腾讯文档/邮箱），为 Today 向外调用方向；当日检索未见第三方任务 API、入站 MCP Server 或 Webhook 官方公告。
- 旁证：2026-11-27 起配合生成式人工智能服务评估流程陆续从主要应用商店暂时下架（第三方资料汇总，截至 2026-12-05），现阶段更无开放接入迹象。
- 若开放需备：官方开发者文档、入站任务接口与鉴权、国内版与国际版账号体系差异确认。

### Hark Pro
- 官方条款当日实读（hark.com/terms，2026-12-11 抓取）：第 3.2.5 条明文禁止未经明确许可通过自动化手段（含 bots、scripts）访问服务；条款中无开发者 API/MCP Server/Webhook 条款。
- 第三方评测（2026-10 至 12 月多源）一致：无公开开发者 API、无外部 Agent 可调用的 MCP 端点；Hark 内部使用 MCP（客户端方向）不等于外部可调用 Hark。注意同名产品（通知工具、CRM 等）的 MCP 与 Hark Pro 无关，不计入。
- 若开放需备：官方开发者计划与文档、条款对自动化访问的许可变更、鉴权与配额口径。在此之前不做脚本/浏览器模拟接入。

## 我方 Adapter 就绪度
- 注册表三者卡片齐备（impl-snapshot/app/cards/xiaodou.json、today.json、hark.json，与实现仓逐字节一致），能力标注诚实：manual_handoff=supported，其余 unknown/unsupported，test_status=unverified。
- Coordinator BLOCKED_AGENTS 硬编码三者及原因（impl-snapshot/app/coordinator.py，与实现仓逐字节一致），机器派发不会误选三者。
- Adapter 骨架：app/adapters/base.py 九接口 + manual_handoff.py 人工交接链路可用；任一官方接口开放后，按 Cue/Manus REST 适配器同型新增一个 adapter 即可，缺口仍为 authorize/revoke 占位、无凭证注入/刷新骨架（M2-1A 既定，待真实接口出现时补）。
- 本轮实测：test_coordinator.py + test_registry.py 共 16 passed，EXIT=0（evidence/agent_access_recheck_tests.txt 原始输出）。

## 结论
- 三者维持 BLOCKED + Manual Handoff，无新官方接口前不做模拟接入；单账号接入优先 Cue 的顺序不变。
- 复核触发条件：任一官方发布开发者平台/任务 API/MCP Server 公告，或 Hark 条款自动化条款变更时，重新核查并按独立验收推进。
- 整体仍 PARTIAL；未改生产、未注入密钥、未注册账号。
