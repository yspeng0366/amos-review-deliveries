# AMOS ChatGPT ↔ Muse 任务状态机 V3
> 文档性质：目标设计规格，未实施。适用范围：ChatGPT 经 AMOS Hub 提交任务、Muse 领取执行并回传的外部任务生命周期。
> 本文定义目标统一状态与转换规则，不表示当前生产已按此对外提供接口；完成本文不等于生产部署授权。

## 1. 已验证现状基线
现有内部状态机位于 `app/task_state.py`，状态集合为：`draft`、`validating`、`planned`、`approval_required`、`queued`、`dispatched`、`running`、`waiting_user`、`waiting_external`、`verifying`、`unknown`、`succeeded`、`partial`、`failed`、`cancelled`、`timed_out`。
已验证终态集合为：`succeeded`、`partial`、`failed`、`cancelled`、`timed_out`。
任务模型已有租约字段：`lease_owner`（`app/models.py:97`）、`lease_expires_at`（`app/models.py:98`）、`fencing_token`（`app/models.py:99`）。
现状说明：现有状态机服务于 AMOS 内部编排，不是 ChatGPT/Muse 外部 API 合同；Redis Stream、Consumer Group 与内部 Worker 是内部机制，不能直接当成 Muse 外部领取协议；租约字段存在不等于外部租约协议完成。本文在保留内部编排能力前提下定义对外统一状态视图。

## 2. 外部状态（唯一集合，八个）
外部状态集合：`queued / claimed / running / succeeded / partial / failed / cancelled / timed_out`。
内部状态单独定义：`draft`、`validating`、`planned`、`approval_required`、`dispatched`、`waiting_user`、`waiting_external`、`verifying`、`unknown` 仅属于 AMOS 内部状态机，不属于 ChatGPT/Muse 外部 API 状态，外部主体不可见、不可操作；外部创建直接进入 `queued`。

| 外部状态 | 含义 | 终态 | 对外可见主体 |
|---|---|---|---|
| `queued` | 已提交、等待领取，唯一可正常领取状态 | 否 | owner、ADMIN；Muse 仅领取时可见 |
| `claimed` | 已被 Muse 领取、租约已建、尚未 ack 开始执行 | 否 | owner、当前 lease_owner、ADMIN |
| `running` | Muse 已 ack 或已提交首个进度，执行中 | 否 | owner、当前 lease_owner、ADMIN |
| `succeeded` | 执行成功完成 | 是 | owner、ADMIN |
| `partial` | 部分完成，有可用结果但未完全达成 | 是 | owner、ADMIN |
| `failed` | 执行失败，无可用完整结果，须带结构化 error | 是 | owner、ADMIN |
| `cancelled` | 已取消，须记取消发起者与原因 | 是 | owner、ADMIN |
| `timed_out` | 超过时限未完成，须记判定依据与时间 | 是 | owner、ADMIN |

语义细则：`partial` 是终态而非“运行中已有部分结果”，运行中间产出用 progress 事件表达；`failed`/`cancelled`/`timed_out` 必须携带原因信息；终态语义见第 6 节。

## 3. 现有内部状态映射
### 3.1 映射原则
对外只暴露八个外部状态（§2 集合）；内部状态可保留为子状态供 Coordinator 与内部 Worker 编排；对外状态由内部状态确定性映射，写死在服务端，客户端不能提交内部状态；内部子状态变化可记事件但不必然改变对外状态；内部终态必须一对一映射为对外终态。
### 3.2 映射表
| 现有内部状态 | 对外统一状态 | 处理方式 | 说明 |
|---|---|---|---|
| `draft` | （不对外） | 内部状态 | 仅内部状态机，ChatGPT/Muse 接口不暴露、不可领取 |
| `validating` | （不对外） | 内部子状态 | 校验中未入队；失败回内部 `draft` 记事件或按合同转 `failed`；不映射为任何外部状态 |
| `planned` | （不对外） | 内部子状态 | 已规划未入队，对外不可领取；不映射为任何外部状态 |
| `approval_required` | （不对外） | 内部子状态 | 待审批；通过转 `queued`，拒绝转 `cancelled` 或回内部 `draft`；审批前不映射为外部状态 |
| `queued` | `queued` | 直接对应 | 进入领取池 |
| `dispatched` | `claimed` | 映射 | 已派发等价已领取，外部以租约建立为准 |
| `running` | `running` | 直接对应 | 执行中 |
| `waiting_user` | `running` | 内部子状态 | 等用户输入仍属执行中，以 progress 事件说明 |
| `waiting_external` | `running` | 内部子状态 | 等外部系统仍属执行中，续租规则不变 |
| `verifying` | `running` | 内部子状态 | 结果验证中，验证通过才进终态 |
| `unknown` | 见 3.3 | 特殊处理 | 不直接对外，必须收敛到确定状态 |
| `succeeded` | `succeeded` | 直接对应 | 终态 |
| `partial` | `partial` | 直接对应 | 终态 |
| `failed` | `failed` | 直接对应 | 终态 |
| `cancelled` | `cancelled` | 直接对应 | 终态 |
| `timed_out` | `timed_out` | 直接对应 | 终态 |
### 3.3 `unknown` 的处理
`unknown` 表示内部无法确认执行真实状态（如执行者失联、外部调用结果不明），不能原样对外：ChatGPT 无法据此决定等待/重试/放弃，Muse 无法判断能否重领，长期悬挂会掩盖租约与超时处理。收敛规则：
1. 进入 `unknown` 记事件与原因，对外暂映射 `running`。
2. 租约仍有效时等待回传或续租，不重复派发。
3. 租约过期后按第 7 节回收：未超最大领取次数且未超时回 `queued`；超领取次数转 `failed`（执行者失联）；超 deadline 转 `timed_out`。
4. 外部副作用可能已发生时，重新执行须带相同 `execution_id` 语义或外部幂等键（见第 10 节）。
5. `unknown` 停留须有上限告警，不得无限期悬挂。
### 3.4 取舍说明
保留内部子状态因现有编排依赖细粒度状态、审批/等待/验证是真实阶段、内部 Worker 与外部 Muse 可共用任务表与事件表；对外收敛八个外部状态因外部主体只需领取/执行/终态语义、内部状态变化频繁暴露会造成兼容负担、权限与租约判断只需围绕对外状态与租约字段。代价：服务端须维护映射一致性；事件可附内部子状态供 ADMIN 排障，但 ChatGPT 侧不得依赖其做逻辑判断；新增内部状态必须先补映射表再上线。

## 4. 合法状态转换表
触发主体：`chatgpt`/`muse`/`admin`/`system`（Hub 定时器、回收器、超时判定器）。所有转换写任务事件，关键转换同时写审计。
| # | From | To | 触发主体 | API / 机制 | 前置条件 | 事件名 |
|---|---|---|---|---|---|---|
| 1 | （无） | `queued` | chatgpt/admin | `POST /chatgpt/v1/tasks` | 认证与 `tasks:create` 通过；owner 服务端绑定；创建直接 queued（draft 不对外） | `task.created` |
| 2 | （无） | `queued` | chatgpt/admin | `POST /chatgpt/v1/tasks`（直接提交） | 同上；参数校验通过 | `task.created`、`task.queued` |
| 4 | `draft`（内部） | `cancelled` | admin（内部管理） | AMOS 内部管理操作，非 ChatGPT/Muse 外部协议，外部 API 不可操作 draft | 内部任务未对外发布 | `task.cancelled` |
| 5 | `queued` | `claimed` | muse | `POST /muse/v1/tasks/claim` | `tasks:claim`；在授权池；行锁内无有效租约 | `task.claimed` |
| 6 | `claimed` | `running` | muse | `POST /muse/v1/tasks/{task_id}/ack` | 当前 lease_owner；fencing 有效；租约未过期 | `task.running` |
| 7 | `claimed` | `queued` | muse | `POST /muse/v1/tasks/{task_id}/release` | 当前 lease_owner；fencing 有效 | `task.released` |
| 8 | `running` | `queued` | muse | `POST /muse/v1/tasks/{task_id}/release` | 当前 lease_owner；fencing 有效；无不可逆副作用或已声明 | `task.released` |
| 9 | `claimed` | `queued` | system | 租约回收器 | 租约过期；未超最大领取次数；未超 deadline | `task.lease_expired`、`task.requeued` |
| 10 | `running` | `queued` | system | 租约回收器 | 租约过期；未超最大领取次数；未超 deadline | `task.lease_expired`、`task.requeued` |
| 11 | `running` | `running` | muse | `POST /muse/v1/tasks/{task_id}/progress` | 当前 lease_owner；fencing 有效 | `task.progress` |
| 12 | `claimed`/`running` | 同状态 | muse | `POST /muse/v1/tasks/{task_id}/renew` | 当前 lease_owner；fencing 有效；非终态 | `task.lease_renewed` |
| 13 | `running` | `succeeded` | muse | `POST /muse/v1/tasks/{task_id}/result` | 当前 lease_owner；fencing 有效；result 校验通过 | `task.succeeded` |
| 14 | `running` | `partial` | muse | `POST /muse/v1/tasks/{task_id}/result` | 同上；结果明确标记部分完成 | `task.partial` |
| 15 | `running` | `failed` | muse | `POST /muse/v1/tasks/{task_id}/result` | 同上；携带结构化 error | `task.failed` |
| 16 | `claimed` | `failed` | muse | `POST /muse/v1/tasks/{task_id}/result` | 当前 lease_owner；fencing 有效；ack 前判定无法执行 | `task.failed` |
| 17 | `queued` | `cancelled` | chatgpt/admin | 取消 API | owner 成立（ADMIN 除外）；无有效租约或租约可撤销 | `task.cancelled` |
| 18 | `claimed` | `cancelled` | chatgpt/admin | 取消 API | owner 成立；通知执行者；租约作废 | `task.cancel_requested`、`task.cancelled` |
| 19 | `running` | `cancelled` | chatgpt/admin + muse 协作 | 取消 API + 执行者确认 | 见第 8 节协作取消 | `task.cancel_requested`、`task.cancelled` |
| 20 | `queued` | `timed_out` | system | 超时判定器 | 超 deadline 或最大排队时长 | `task.timed_out` |
| 21 | `claimed`/`running` | `timed_out` | system | 超时判定器 | 超 deadline 或最大执行时长；租约作废 | `task.timed_out` |
| 22 | `claimed`/`running` | `failed` | system | 租约回收器 | 租约过期且超最大领取次数 | `task.failed` |

补充：`draft` 仅内部状态、不对外开放，ChatGPT 创建直接 `queued`，无 submit 公开路径；validating/planned/approval_required 为内部子状态，对外映射为 queued 前的内部处理、不暴露为 ChatGPT 入口；转换 5 同事务写 lease_owner、lease_expires_at 与递增后 fencing_token；转换 13–16 的 result 写入与状态转换同事务；转换 18/19 取消后旧 fencing 立即失效，后续回传按终态冲突处理；ADMIN 强制转换须记原因并审计且不违反终态不可重开。

## 5. 非法转换清单与 409 处理
以下转换一律非法，服务端必须拒绝：
| 非法转换 | 原因 |
|---|---|
| 内部 `draft → claimed` / `draft → running` | 内部状态未入队，外部不可领取或执行 |
| 内部 `draft → succeeded/partial/failed` | 内部状态未执行不可产生结果 |
| `queued → running` | 必须先领取建立租约 |
| `queued → succeeded/partial/failed` | 无执行者回传不可终结 |
| `claimed → succeeded`（未 ack 且非失败报告） | 成功结果须经 running 阶段回传 |
| `running → claimed` / `running → draft` / `queued → draft` | 不可倒退；需取消后新建 |
| 任意终态 → 任意非终态或另一终态 | 终态不可重开、不可改写（第 6 节） |
| `cancelled → queued` / `timed_out → running` | 已取消/超时不可复活或继续 |
| `failed → queued`（自动） | 重试须新建任务或显式重试创建 |

拒绝方式：状态冲突返回 `409 Conflict`，响应含当前状态与允许操作集合（不泄露他人信息）；拒绝不改变状态、租约、结果；拒绝写审计，事件表可记 `task.transition_rejected` 但不得污染正常事件语义；越权主体触发先按权限返回统一 `404`，不得用 `409` 泄露存在与状态。
错误区分：不存在/不可见 `404`；缺 scope `403`；状态不允许 `409`；租约过期未接管 `410 lease_expired`、已被接管 `409 stale_fencing_token`；Schema 错误 `422`；幂等键冲突 `409`。

## 6. 终态不可重开
终态：`succeeded`、`partial`、`failed`、`cancelled`、`timed_out`。规则：状态不可再变更、结果不可覆盖、租约视为失效且续租拒绝、不可重新领取、不可取消/提交/回传新结果；重复回传按第 10 节幂等处理（同执行同结果返回原结果，不同结果 `409`）；重试创建新任务并以 `retry_of_task_id` 关联原任务，新任务独立 owner 校验与幂等范围；ADMIN 也不得直接重开，纠错只能新建并在审计关联说明；终态 Artifact 保留与下载规则不变，不因终态放宽授权。理由：保证 ChatGPT 读到结果稳定、审计与验收可追溯、过期执行者不能覆盖新结论。

## 7. 租约机制与过期回收
### 7.1 租约字段语义
| 字段 | 语义 |
|---|---|
| `lease_owner` | 当前执行者 principal_id（已有，`app/models.py:97`） |
| `lease_expires_at` | 租约到期时间，服务端时钟为准（已有，`app/models.py:98`） |
| `fencing_token` | 单调递增整数，每次领取或回收递增（已有，`app/models.py:99`） |
| `lease_id` | 本次租约唯一 ID，每次领取新生成（目标补充） |
| `claim_count` | 累计领取次数，判最大领取次数（目标补充） |
| `execution_id` | 本次执行唯一 ID，关联结果与 Artifact（目标补充） |
`lease_id`/`claim_count`/`execution_id` 是否新增字段在实现规格定版。
### 7.2 领取与 fencing 递增
领取事务内原子完成：行锁锁定候选任务 → 校验 `queued` 且无有效租约 → 写 `lease_owner` → 生成新 `lease_id`/`execution_id` → 设 `lease_expires_at = now + lease_duration` → `fencing_token + 1` → `claim_count + 1` → 状态转 `claimed` 并写事件审计 → 提交后才返回任务与 fencing_token。并发领取同一任务仅一个事务成功，失败方得“无可领取任务”或下一候选，不得到半成品租约；正确性以 PostgreSQL 行锁为准，不依赖 Redis 锁为唯一依据。
### 7.3 续租规则
仅当前 `lease_owner` 且携带当前 `fencing_token` 可续租；旧 fencing 返回 `410`/`409`；终态、已取消、已超时不可续租；续租只延长 `lease_expires_at`，不改状态与 fencing；续租间隔应小于租约时长二分之一，合同给推荐值；服务端可设单次续租上限与总执行时长上限。
### 7.4 过期回收转换
回收器周期扫描 `claimed`/`running` 且租约过期任务。回 `queued` 前置条件（全满足）：`lease_expires_at < now`（服务端时钟）、未超 deadline、`claim_count` 未达最大领取次数、未取消未终态。回收单事务：行锁复查 → `fencing_token + 1` 使旧执行者立即失效 → 清空/作废 lease_owner、lease_id、lease_expires_at → 状态转 `queued` → 写 `task.lease_expired`、`task.requeued` 事件与审计（记原 lease_owner 与原因）。不满足回队时：超领取次数转 `failed`（失联/反复过期），超 deadline 转 `timed_out`，已取消保持 `cancelled` 仅作废租约。
### 7.5 过期执行者防护
旧执行者以旧 fencing 回传结果、上传 Artifact、续租、进度、释放一律拒绝；新执行者结果不得被旧执行者覆盖；判定依据是 fencing 与 lease_owner 的原子条件更新，不是应用层先查后写。

## 8. 取消语义
| 当前状态 | 取消方式 | 结果 |
|---|---|---|
| `draft`（内部） | 内部管理取消（非外部取消 API） | 立即 `cancelled`；ChatGPT/Muse 外部 API 不可达此路径 |
| `queued` | 直接取消，HTTP 200 | 立即 `cancelled`，移出领取池 |
| `claimed` | 直接取消并作废租约、fencing 递增，HTTP 200 | 立即 `cancelled`；后续 ack/回传被拒 |
| `running` | 协作取消，HTTP 202，状态仍 `running`，设置 cancel_requested | 见下 |
| 终态 | 拒绝取消 | `409`，状态不变 |

Running 协作取消：owner/ADMIN 发起写 `task.cancel_requested` 事件并设置独立布尔标志；确认前对外状态始终保持 `running`，通过 `cancel_requested` 事件及独立布尔标志表达取消请求。`cancel_requested` 不是任务状态，不得增加第九个外部状态，不得引入 cancelling/cancel_pending 等额外外部状态。Muse 在下一次进度/续租/轮询得知后尽快停止并清理未完成副作用，Muse 确认停止后，Hub 才将任务状态转换为 `cancelled`；或服务端按已冻结的超时规则（宽限期内未确认且租约失效）强制取消后转 `cancelled` 并作废租约、递增 fencing。取消与成功结果竞态按主规格 §5.13 先提交者胜规则执行，后到者 `409` 并记事件。
权限与记录：ChatGPT 只能取消自己任务（`tasks:cancel-own`）；Muse 不能取消，只能释放或报失败；ADMIN 可取消任意任务须记原因审计；取消事件记发起者、原因、时间；已上传 Artifact 不自动删除；取消不删历史事件与审计。

## 9. 超时判定（timed_out）
| 超时类型 | 判定依据 | 适用状态 |
|---|---|---|
| 排队超时 | `queued` 停留超最大排队时长 | `queued` |
| 任务 deadline | 当前时间超任务 `deadline` | `queued`/`claimed`/`running` |
| 执行超时 | `running` 时长超最大执行时长 | `running` |
| 领取未 ack 超时 | `claimed` 后未在时限内 ack | `claimed`，优先回收回队而非直接超时 |

判定规则：以服务端时钟为准；判定器周期扫描并行锁复查防竞态误判；回传与超时竞态先提交者胜、后者 `409`；转 `timed_out` 作废租约并递增 fencing；事件记超时类型、deadline、判定时间；已有部分 Artifact 保留但状态仍 `timed_out`，不自动改 `partial`——有可用部分结果须执行者在 deadline 前主动回传，系统不事后改判。
与租约过期区别：租约过期是失联信号优先回收重试；任务超时是整体时限耗尽进终态；同时发生以 deadline 为准转 `timed_out`；领取次数耗尽转 `failed` 不冒充 `timed_out`。

## 10. 重复请求与幂等处理
总原则：重复请求不得产生重复副作用；同请求重试返回与首次一致结果；不同请求冒用同一幂等标识返回 `409`；幂等判定在服务端事务内完成。
| 操作 | 重复情形 | 处理 |
|---|---|---|
| 创建任务 | 同 principal 同幂等键同请求体 / 不同请求体 | 返回原任务不新建 / `409` |
| 创建任务 | 不同 principal 同幂等键 | 各自新建，互不可见 |
| 领取任务 | 同 claim_request_id 重试 | 返回同一领取结果或明确无任务 |
| ack | 已 `running` 且同租约同 fencing 重复 | no-op 成功，返回当前状态 |
| ack | 租约过期未接管 / 已被接管旧 fencing | `410 lease_expired` / `409 stale_fencing_token` |
| 续租 | 同租约重复续租 | 正常延长，以服务端时间为准 |
| 进度 | 同 progress 幂等键重复 | 只记一条事件，返回成功 |
| 回传结果 | 同 execution_id 同 fencing 同结果重复 | no-op 成功，返回原结果 |
| 回传结果 | 终态后不同结果 | `409`，不覆盖 |
| 上传 Artifact | 同幂等键同内容 / 不同内容 | 返回原 artifact_id / `409` |
| 取消 | 已 `cancelled` 重复取消 | `409` state_conflict |
| 释放 | 已回 `queued` 后重复释放 | 旧 fencing 拒绝，`409` |

No-op 边界：请求与已生效操作完全一致、当前状态正是目标状态、操作者/租约/fencing 与首次一致时可 no-op；目标状态相同但内容不同、操作者或 fencing 不同、已进其他终态、幂等键同但请求体实质不同时必须 `409`。
外部副作用：数据库幂等不能保证外部 Agent 操作只执行一次，重新领取可能重复副作用；缓解靠稳定 `execution_id`、外部调用幂等键、执行前检查、回传前核对；payload 应声明副作用等级与可重入要求；不可重入任务在领取次数与回收策略上更保守。

## 11. 事务边界与并发控制
单事务原则：状态转换、租约变更与 fencing 递增、结果/error 写入、任务事件、审计记录必须同事务；任一失败整体回滚，不出现“状态已变无事件”或“结果已写状态未变”对外可见。
行锁与条件更新：转换以任务行锁或带状态条件原子 UPDATE 实现，条件至少含 `task_id` 与期望当前状态；Muse 写入额外含 `lease_owner`、`fencing_token`、`lease_expires_at > now`；ChatGPT 操作额外含 `owner_principal_id`；影响行数为 0 时按不可见/冲突/租约失效分类返回，不盲目重试同一写入。
隔离与重试：并发领取、并发回传、取消与回传竞态以行锁串行化；死锁或序列化失败可有限重试且须重新校验条件；重试不得绕过 fencing 与 owner；PostgreSQL 为验收基准，SQLite 通过不等于 PostgreSQL 通过。

## 12. 事件记录规则
每条事件至少含：`event_id`、`task_id`、`event_type`（如 `task.claimed`）、`from_status`、`to_status`、`actor_type`（`chatgpt`/`muse`/`admin`/`system`；内部审计另记 actor principal，ChatGPT 事件视图只输出 actor_type、不暴露其他主体 principal ID）、`execution_id`（适用时）、`correlation_id`、`created_at`（服务端时间）、`detail`（脱敏，不含 Token 与敏感内容）。
记录规则：每次状态转换必记；领取、续租、释放、回收、取消请求必记；进度记 `task.progress` 并限单条长度与频率；结果回传记对应终态事件并关联 result 摘要；Artifact 上传记 `task.artifact_uploaded` 含 artifact_id 与 SHA256；非法转换拒绝记审计，是否记任务事件合同统一且不得像成功转换；事件只追加不改不删（保留归档除外）；顺序以服务端序号/时间为准；ChatGPT 只读自己任务事件，Muse 只在租约内写事件。
一致性：事件 `to_status` 必须与事务提交后任务状态一致；内部子状态变化可记事件但对外 `to_status` 填映射后统一状态；终态事件后不得再出现改变状态的事件。

## 13. 现状差距
口径：`PASS` 有直接证据；`PARTIAL` 部分具备；`FAIL` 已验证不符合目标；`NOT STARTED` 未实施；`BLOCKED` 外部条件无法验证。
| # | 目标能力 | 现状 | 状态 |
|---|---|---|---|
| 1 | 内部状态机存在 | `app/task_state.py` 已有十六状态 | PASS |
| 2 | 终态集合明确 | succeeded/partial/failed/cancelled/timed_out | PASS |
| 3 | 对外八状态映射 | 未建立映射层 | NOT STARTED |
| 4 | `unknown` 收敛规则 | 未建立对外收敛 | NOT STARTED |
| 5 | Muse 领取转换 | 无 Muse 外部身份与领取 API | NOT STARTED |
| 6 | 租约字段 | lease/fencing 字段已存在 | PARTIAL |
| 7 | fencing 回收递增协议 | 未形成外部协议与验收 | NOT STARTED |
| 8 | 协作取消 | 未建立对外取消语义 | NOT STARTED |
| 9 | 超时判定对外语义 | 内部有 `timed_out`，对外合同未定 | PARTIAL |
| 10 | 重复回传幂等 | 未建立 execution 级幂等合同 | NOT STARTED |
| 11 | 事件对外可见性隔离 | 无 owner 维度隔离 | FAIL |
| 12 | PostgreSQL 并发验收 | 未按本规格验收 | NOT STARTED |
结论：内部状态机基础存在，但对外状态合同、领取转换与租约协议均未实施，不得标记为已连通。

## 14. 验收要点（状态机相关）
1. `queued` 被两 Muse 并发领取仅一个成功；ack 转 `running`，同租约重复 ack no-op。
2. 租约过期回收回 `queued` 且 fencing 递增，旧执行者回传被拒。
3. 领取次数耗尽转 `failed`，deadline 到达转 `timed_out`。
4. `queued` 取消立即终态；`running` 取消走协作流程。
5. 终态回传不同结果 `409` 且状态结果不变；同结果重复回传返回原结果。
6. 非法转换逐项 `409`，越权触发统一 `404`。
7. 每次转换事件与状态一致，审计含 actor 与 correlation_id。
8. PostgreSQL 下并发领取、取消竞态、超时竞态均通过。

## 15. 未决事项
已冻结：draft 不对外开放（创建直接 queued）；租约过期 `410 lease_expired`、fencing 被取代 `409 stale_fencing_token`；终态重复取消 `409`；lease_duration=120s、续租间隔 40s、max_claims=5（主规格 §7）。`waiting_user` 是否需要 ChatGPT 补充输入回路接口，如需要单独设计且不改变八个外部状态集合。未决事项不改变终态不可重开、fencing 防护与合法转换表基本结论。
