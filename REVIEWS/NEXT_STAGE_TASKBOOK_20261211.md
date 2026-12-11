# AMOS 下一阶段任务书（2026-12-11）

**状态：** 已发布规划稿；执行范围为零费用、非生产、Mock 优先的 pre-production hardening。  
**治理原则：** Muse 作为执行/编排中枢，GPT 负责方案、复审与验收。每阶段独立验收，前一阶段 PASS 不自动构成后一阶段 PASS。

## 0. 总目标与硬边界

目标是把已完成的 P0/P1/P2 限定范围成果整理成可复现、可审计的预生产加固流程，并补齐隔离 PostgreSQL、多实例共享后端和运行故障演练的证据闭环。

以下事项明确排除在本任务书执行授权之外：

- Cue 注入、生产接线、生产部署或生产数据变更；
- Manus Key 注入、生产凭据、真实账号执行；
- 升级套餐、付费 API、付费托管或付费自动化；
- 启动小豆/Today/Hark 等非官方协议实验车道。

任何上述事项都必须另行取得用户明确授权并制定独立任务书。本任务书不得被解释为默示授权。

## 阶段顺序与验收门

### Stage 0 — 证据基线与范围冻结（第一阶段，不改代码）

**工作项**
1. 为请求清单中的每项 PASS 建立 claim-to-evidence ledger。
2. 每项记录固定 commit SHA、证据路径、测试命令与输出、环境/版本、是否独立复跑、准确验收范围。
3. 重点核对 PG 16.2 矩阵与集成链、共享后端双实例 TCP（含 `8c20d61`）、Cue 前置核查及注入脚本复审、CI 替代路径、平台/厂商评估。
4. 无法定位、过期、部分缺失或无法复现的材料标为 `UNVERIFIED`，不得由摘要文字推定 PASS。
5. 固定干净基线 commit，记录工作树状态及依赖/运行时版本。

**验收判据**
- 每项声明均有不可变证据引用，或明确标为 `UNVERIFIED`。
- 已接受范围和非生产边界被原样保留，没有扩大解释。
- 未使用生产凭据、真实账号、Cue 注入或生产写入。
- 第三方复审者可根据 ledger 中的 commit 和证据复现结论。

**阶段门：** 若 PG 或共享后端证据无法绑定到不可变工件，Stage 1 仍可基于已接受的 Mock/offline 基线继续；PG/共享后端声明保持未验收。

### Stage 1 — 离线契约与集成加固

**工作项**
1. 仅通过既有接口组合 P1 上下文指纹去重/额度感知选号与 P2 bounded orchestration，不做无关重构。
2. 增加契约测试：幂等、指纹变化、quota 单位、cooldown 边界、terminal 状态转换、deadline/cancel 竞态、reviewer 身份绑定、畸形 findings、失败隔离。
3. 使用确定性 fake provider/session adapter，并证明测试不会发起网络请求或读取真实凭据。
4. 在一次性测试数据库中验证持久化 schema 兼容、迁移与回滚。

**验收判据**
- 定向契约测试通过；全套回归通过，所有 skip 与排除项有解释。
- 畸形、过期、重复、超额度、已取消任务均 fail closed。
- deadline/cancel 已先 terminalize 时，不得迟到调用 provider；只有已原子进入 running 的工作才按既定契约完成。
- 不引入生产配置、凭据或 Cue 路径。

### Stage 2 — 隔离 PostgreSQL 与多实例验证

**工作项**
1. 只使用一次性、隔离的 PostgreSQL 测试设施和合成身份/数据。
2. 复现声明中的 PG 版本矩阵及集成链，记录镜像/版本、schema 与 migration hash、命令、日志和 teardown。
3. 两个独立 AMOS 实例通过真实 TCP 连接同一隔离共享后端，覆盖并发 session ownership、合成 OAuth 状态协调、限流协调、lease 过期、进程重启及重复提交。
4. 增加并发 migration/startup 和连接中断恢复测试。

**验收判据**
- 所有要求的 PG 测试从干净环境通过，并产出不可变、run-bound 证据。
- 双实例测试证明共享状态唯一权威；在已覆盖场景中无重复副作用、split-brain lease 或已提交更新丢失。
- migration/startup 并发与回滚行为有明确测试。
- 测试设施可销毁且已 teardown；不使用生产 endpoint 或真实 OAuth 账号。

### Stage 3 — 零费用运行故障演练

**工作项**
1. 确定性演练 runner 重启、短时断网/恢复、旧 pointer replay、重复投递、readback timeout、畸形 receipt、commit/readback 中断。
2. 用 run-bound 证据验证 resident runner 对 pointer 的处理及 committed readback；单纯手动粘贴 pointer 不算 runner E2E 证据。
3. 验证 retry/backoff 与幂等边界；保留原 run identity，防止重试造成第二次外部副作用。
4. 生成 manifest，将每份日志/export 绑定 run ID、commit SHA 和 artifact digest。

**验收判据**
- 每项演练均有预期结果、实际结果和机器可核验证据。
- 恢复过程无重复提交或静默丢失。
- readback 确认精确 committed 结果及 identity fields。
- timeout、UI 不可用或缺少 run-bound 证据时，状态必须是 BLOCKED/NOT ACCEPTED，不得推断成功。

### Stage 4 — 预生产加固总验收与决策包

**工作项**
1. 从冻结 candidate commit 运行完整回归。
2. 输出验收矩阵：需求、证据 ref/hash、环境、结果、限制、review verdict。
3. 输出非生产车道风险登记表及 rollback/recovery 说明。
4. 列明剩余外部依赖及零费用替代方案。

**验收判据**
- Stage 0–3 每个阶段均为有证据的 PASS，或明确 BLOCKED 并注明责任人与下一动作。
- 已测试范围内没有未解决 P0/P1 正确性缺陷。
- 发布干净、不可变的 candidate SHA 和 evidence manifest。
- 只有全部必要阶段门通过，才可标注 **pre-production hardening accepted**；否则写明具体阻塞阶段。该状态仍不等于生产授权。

## 单独授权门（不属于本任务书执行内容）

Cue 注入、生产接线/部署、Manus Key 注入、真实账号和生产凭据，均须用户另行明确点头，并制定独立范围与验收任务书。在该授权出现前，Cue 保持 unverified，生产集成不进入执行路径。

## 证据与报告规则

- 固定 SHA 审查，不以移动分支内容替代交付 SHA。
- 报告测试数量时注明是交付方报告还是独立复跑。
- PASS 只对明确列出的 artifact、commit、环境和测试范围有效。
- 失败、缺证据、超时与无法复现如实标记，不用摘要结论覆盖。
- 每次提交后回读验证文件内容、commit SHA、run_id 与身份字段。

## 当前状态

本文件是下一阶段规划，不代表 Stage 0–4 已执行。历史测试没有在本次任务书审查中独立复跑；请求清单中的 PG、共享后端、Cue、CI 和平台/厂商条目须按 Stage 0 逐项核验。生产相关事项均未获授权。
