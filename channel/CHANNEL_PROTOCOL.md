# GitHub 交付仓正式通道协议

本文件是正式通道的唯一协议正本，避免实现、旧协议与任务书三者漂移。
依据：`REVIEWS/ZERO_COST_FORMAL_CHANNEL_TASKBOOK_20261211.md`（固定 SHA
`78f4b3c647142db9c82b7a1cd6057a6d926dd623`）第 3、4 节 P0。
边界：非生产；不注入密钥；新增费用 $0；指针与日志不放任何凭据/会话材料；
GitHub 轮询成功 ≠ ChatGPT 已唤醒，claimed/submitted ≠ 已完成。

通道分两层，互不替代：

1. **极简指针层（零费用正式通道，本文第 1 节，2026-12-11 冻结）**：
   Muse ↔ 常驻云电脑 watcher ↔ ChatGPT Web UI 的任务索引与状态。
2. **信封层（自研通道 Rev5，本文第 2 节）**：仓内签名信封/账本/执行端幂等。

## 1. 极简指针合同 v1.0（冻结）

机器可读正本：`channel/pointer.schema.json`（声明式）+
`channel/validate_pointer.py`（可执行式，含跨字段/迁移/重放/凭据排除，
纯标准库）；正反例 `channel/examples/valid-*.json` / `invalid-*.json`；
测试 `channel/test_validate_pointer.py`。三者冲突时以校验器实测为准并
同轮修正文档，不得各说各话。

### 1.1 数据流与目录约定

```
Muse/生产者 -> 交付正文以不可变 commit 入仓 (delivery_sha)
             -> chatgpt-inbox/<task_id>.json 写指针 (status=pending)
watcher      -> 轮询指针, 校验+去重, claimed -> UI 提交 submitted
ChatGPT      -> REVIEWS/<task_id>-r<round>-<run_id>.md 写结果,
                指针 replied (result_ref + review_commit_sha)
Muse         -> 回读验证 review commit 后才标 committed
```

| 目录 | 只放什么 | 谁写 |
|---|---|---|
| `chatgpt-inbox/` | 指针 `<task_id>.json`（一任务一文件）+ README；不放正文、不放凭据、无 "latest" 别名文件 | Muse 建/确认，watcher/ChatGPT 更新状态 |
| `REVIEWS/` | 审查结果与任务书；结果文件按 1.5 命名回链 | ChatGPT（结果）、Muse（任务书） |
| `parallel/`、`evidence/`、`lane-*/`、仓根 `*.md/*.txt/*.json` | 交付正文与证据（指针 `artifact_refs` 引用对象） | Muse |
| `channel/` | 本协议、schema、校验器、示例、测试 | Muse |

watcher 扫描 `chatgpt-inbox/*.json`，按 `requested_at` 升序、单任务串行处理。

### 1.2 指针字段（全部必填，可空字段显式写 null，未知字段拒绝）

| 字段 | 类型/约束 | 说明 |
|---|---|---|
| `schema_version` | const `"1.0"` | 未知版本 fail closed；新增字段须升版本 |
| `task_id` | `^[A-Za-z0-9][A-Za-z0-9._-]{2,127}$` | 全局唯一、不可变 |
| `delivery_sha` | `^[0-9a-f]{40}$` | 完整 commit SHA；分支名/tag/短 SHA 一律拒 |
| `review_round` | int 1..999 | 同 task 新一轮审查递增 |
| `artifact_refs[]` | 1..32 条、唯一、每条 ≤512 字符 | 白名单见 1.4；在 `delivery_sha` 处读取 |
| `requested_at` / `updated_at` | RFC3339 UTC（`…Z`），updated ≥ requested 且不倒退、不超前 >300s | |
| `status` | `pending\|claimed\|submitted\|replied\|committed\|failed` | 迁移见 1.3 |
| `run_id` | null 或同 task_id 格式 | 每次 UI 执行唯一；pending 首版为 null，claimed 起必填，同一 attempt 内不可变 |
| `result_ref` | null 或 `REVIEWS/*.md` | replied 起必填，此前必须 null |
| `review_commit_sha` | null 或 40 位小写 hex | 结果所在 commit；replied 起必填 |
| `attempt` | int 0..5 | 已启动的执行次数；claim 时恰 +1 |
| `last_error` | null 或 `{code,message,at,retryable}` 恰四键 | failed 必填；message 1..500 字符，不含凭据/会话内容；code 见 1.6 |

身份字段 `schema_version/task_id/delivery_sha/review_round/artifact_refs/
requested_at` 对一个任务版本不可变；交付内容变了 = 新 `review_round`
（或新 task_id），禁止原地改指针冒充旧任务。
任务版本去重键 = `(task_id, delivery_sha, review_round)`。
指针文件 ≤16 KiB，只做索引与状态，不复制报告正文。
凭据禁入：字段名命中 token/password/secret/api_key/cookie/authorization/
credential/private_key/session 等，或值形似 `sk-…`/`ghp_…`/`Bearer …`/私钥
块，校验器一律拒绝。

### 1.3 状态迁移与重放/恢复合同

```
pending -> claimed -> submitted -> replied -> committed (终态)
   |          |            |           |
   +----------+------------+-----------+--> failed
claimed -> pending   仅当可证明从未提交 (租约过期/未发 UI)
failed  -> pending   仅当 last_error.retryable 且 attempt < 5
```

- 同状态重写只允许幂等 no-op（run_id/result_ref/review_commit_sha/attempt
  不变）；其余迁移一律非法，校验器 `validate_transition` 判定。
- **重放不二次执行**：watcher 在 claim 前把去重键持久化记录；同一指针
  无论轮询多少次、watcher 重启后重读，只有首次 `pending` 且键未见过
  才 EXECUTE，其余 SKIP（`decide_action`）。新 round/新 delivery_sha 是
  新任务版本，可执行。
- **提交结果不明**（UI 已点发送但响应丢失）：`failed` +
  `SUBMISSION_UNKNOWN`（retryable=false），禁止自动回 pending 重发；
  人工核对 UI 会话后以新 round 恢复。
- **错误状态恢复**：retryable 失败（登录失效/UI 超时/GitHub 读写失败等）
  经 `failed -> pending -> claimed` 以**新 run_id** 重试，attempt 递增；
  attempt 达 5 或不可重试错误为终局失败，恢复只能新 round/task_id。
- 指针更新原子提交：一次 commit 只改该指针文件；replied 允许与结果文件
  同 commit（否则先结果 commit、后指针 commit）。push 非快进时 fetch
  最新指针、按最新状态重验迁移、最多重试 3 次，永不强推。

### 1.4 固定 SHA 校验、路径白名单、体积上限

固定 SHA 校验（claim 前与 committed 前各做一次，任一失败 fail closed）：

1. 格式为完整 40 位小写 hex（校验器已拒分支/tag/短 SHA）；
2. fresh fetch 后该 commit 存在且为 `origin/master` 的祖先
   （不存在/孤儿 → `SHA_NOT_FOUND`）；
3. `artifact_refs` 逐条在 `delivery_sha` 处存在（按 SHA 读，不按 HEAD 读；
   缺失 → `SHA_MISMATCH`）；
4. `review_commit_sha` 同理校验，且 `result_ref` 在该 SHA 处内容与指针
   身份字段一致（不一致 → `RESULT_MISMATCH`）。

路径白名单（`artifact_refs`）：仓内相对路径，前缀限
`REVIEWS/ parallel/ channel/ evidence/ impl-snapshot/ chatgpt-inbox/ lane-*/`，
或仓根 `*.md/*.txt/*.json`；扩展名限 `.md/.txt/.json/.py`；禁绝对路径、
`..`/`.`/空段、反斜杠。URL 形式仅 `https://github.com/…` 或
`https://raw.githubusercontent.com/…` 且路径含完整 40 位 SHA 段（钉死版本）。
越界 → `PATH_NOT_ALLOWED`。

体积上限：指针 ≤16 KiB；`artifact_refs` ≤32 条；单 artifact ≤2 MiB、
合计 ≤16 MiB（超限先拆分/清单化，watcher 不整载）；结果文件 ≤256 KiB。
超限错误码 `POINTER_TOO_LARGE` / `ARTIFACT_TOO_LARGE`，不可重试。

### 1.5 结果回链与消费确认（committed 规则）

结果文件 `REVIEWS/<task_id>-r<review_round>-<run_id>.md`，文件头固定五行：

```
task_id: <task_id>
delivery_sha: <40hex>
review_round: <n>
run_id: <run_id>
verdict: PASS|REVISE|NEEDS REVISION|FAIL|BLOCKED
```

并含 `next_action` 一行。结果 commit message 固定格式：
`review(<task_id>): r<round> <verdict> run <run_id>`。
指针以 `result_ref` + `review_commit_sha` 回链该结果。

**committed 只由 Muse 在回读验证后标记**，条件全满足才可
`replied -> committed`：fresh fetch；`review_commit_sha` 存在且为
master 祖先；`result_ref` 在该 SHA 处存在；文件头 task_id/delivery_sha/
review_round/run_id 与指针逐项一致；verdict 在枚举内。watcher 领取、
UI 已提交、ChatGPT 已回写都**不**构成完成确认。验证失败 →
`failed` + `RESULT_MISMATCH`（不可自动重试，新 round 处理），
禁止把未验证结果标 committed。

### 1.6 超时与错误分类

超时（冻结值）：轮询间隔 ≤60s；claim 租约 900s（心跳 60s，过期且未提交
可回 pending）；UI 提交确认 120s；等待可见响应 1800s；单 attempt 总上限
3600s；`replied` 超 24h 未 committed 告警（不自动改状态）。
超时一律落 `failed` + 对应错误码，不留悬空 claimed/submitted。

| code | 可重试 | 恢复动作 |
|---|---|---|
| `SCHEMA_INVALID` | 否 | 生产者修指针后新 commit |
| `SHA_NOT_FOUND` / `SHA_MISMATCH` | 否 | 生产者以固定 SHA 重新交付 |
| `PATH_NOT_ALLOWED` | 否 | 生产者修 artifact_refs |
| `POINTER_TOO_LARGE` / `ARTIFACT_TOO_LARGE` | 否 | 缩指针 / 拆 artifact |
| `DUPLICATE_TASK` | 否 | no-op，既有 run 为准 |
| `LOGIN_REQUIRED` | 是 | 用户在云电脑 profile 本人登录后重试 |
| `UI_TIMEOUT` | 是 | 新 run_id 重试 |
| `UI_STRUCTURE_CHANGED` | 是 | 修 UI runner 后重试 |
| `SUBMISSION_UNKNOWN` | 否 | 人工核对 UI 会话，新 round 恢复 |
| `GITHUB_READ_FAILED` / `GITHUB_WRITE_FAILED` | 是 | fetch 成功后重试（写冲突按 1.3 重验，≤3 次） |
| `RESULT_MISMATCH` | 否 | 新 review_round，永不自动 committed |
| `WATCHER_OFFLINE` | 是 | watcher 重启，指针保持 pending 不丢任务 |
| `INTERNAL` | 是 | 查 watcher 日志后重试 |

兼容策略：v1.0 严格模式（未知字段/未知版本拒绝）；未来只允许以升
`schema_version` 方式加可选字段，旧消费者对新版本 fail closed 而非猜测执行。

## 2. 信封 schema 1.0（自研通道 Rev5，严格）

必填 schema_version=1.0/kind(task|delivery|review|cancel|result)/id(≤128)/nonce(16-128,[A-Za-z0-9_-])/idempotency_key(≤128)/actor(chatgpt|muse|admin)/created_at(ISO8601 可解析)/payload/signature(64位小写hex)；未知字段拒。
payload allowlist：task{objective,base_sha?} delivery/result{summary,base_sha?} review{verdict,delivery_sha,blockers?} cancel{target_id}。
objective/summary 字符串 1-2000；target_id 字符串≤128；verdict 枚举 PASS/REVISE/NEEDS REVISION/FAIL/BLOCKED；*_sha 40位hex；blockers 编号格式。

### 签名与权限（CH-1）
HMAC-SHA256，canonical=sort_keys 紧凑 JSON（不含 signature），per-actor key 绑定 actor，compare_digest 校验。
权限矩阵：chatgpt={task,review,cancel}、muse={delivery,result}、admin={task,cancel}；认证后强制。
密钥生命周期/轮换/生产注入未实现（生产前置）；对象级授权未定义。

### 防重放与审计链（CH-2）
nonce 唯一（重放拒）；idempotency_key 同内容 replay_ok、异内容拒。
ledger BEGIN IMMEDIATE 原子追加，哈希链 prev→chain=sha256(prev+content_hash)。

### Watcher 与执行端（CH-3）
job identity=(inbox 文件名, 内容 sha256)，同名新内容是新 job。
状态机 claimed→executed→done，合法前置状态约束；claim 单事务+租约+fencing，接管 fencing+1，旧 owner 转移被拒。
结果信封先持久化再写 outbox（tmp+os.replace）；executed 恢复不重执行。
执行端 DurableExecutor（独立进程）：副作用与幂等记录同一 SQLite 事务提交——提交前崩溃两者皆无可安全重试；提交后响应丢失重试回存储结果不重复副作用。fencing 传执行端，低于已见最大值拒绝；更高 fencing 重放既有 key 时须在同一事务内原子推进持久化最大值后才返回既有结果，旧 owner 随后即 stale；executor 接口统一 (env,idempotency_key,fencing)，旧 2 参适配器只在注册阶段显式包装，运行时 TypeError 永不触发二次调用或丢 fencing；同 key 并发 BEGIN IMMEDIATE 串行恰一副作用。
保证边界：exactly-once 仅对接入 DurableExecutor 事务模型的副作用成立；外部系统须原生幂等键或同事务记录，否则为 at-least-once+幂等契约。

### 锚点（CH-4）
checkpoint={seq,hash,HMAC(checkpoint_key)}，前缀锚定：锚后增长可验，锚前重写/截断被检。
push 用 plumbing 建只含锚点文件的 commit，推专用 ref refs/heads/channel-anchor，永不推工作分支、本地未推提交不搭车；父=远端锚点，seq 严格递增，回滚/同seq异hash 拒绝，非快进竞态 fetch 重检重试。
read 先 fetch 锚点 ref 取最新，远端不可达/锚点缺失/畸形 fail closed。
权限域：checkpoint key 仅锚点写入方与验证服务持有，ledger writer 无需持有；远端 channel-anchor ref 保护（独立写权限/禁强推）为托管侧配置，须部署时在 GitHub 设置，本仓代码不冒充已配置。HMAC 非公开可验证签名，验证方持 key 即具伪造能力——key 持有边界如上，生产前评估非对称签名。

## 边界
非生产、未改生产、未注入密钥、零新增费用；套餐不升级，平台原生 MCP/Work
事件不在关键路径（可选增强）。CI/PG/E2E 状态以交付报告为准如实标注，
本合同冻结不等于 E2E PASS。
