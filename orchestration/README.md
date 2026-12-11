# orchestration/ — P1-A 上下文指纹去重（Mock/离线）

任务书：`REVIEWS/DIEHAO_AMOS_NEXT_TASKBOOK_20261211.md` 第 2 节（P1-A）。

## 盘点结论（2026-12-11，先盘点后实现）

仓内现有 prompt/context assembly 只有两处，均不涉及共享上下文/角色/技能拼装：

- `watcher/watcher_auto.py:build_pointer_text` — 拼极简 review pointer 文本；
- `watcher/send_pointer.py` — 把文本原样发进常驻浏览器会话。

`channel/` 是 pointer 校验/状态机，`parallel/` 是报告与 CI 校验。没有可复用的
context assembly，因此本模块为**新增独立组件**，不重写、不接入现有
channel/watcher 路径；调用方显式 opt-in。凭据形状规则与
`channel/validate_pointer.py` 的 `FORBIDDEN_KEYS` / `SECRET_VALUE_RE` 对齐并扩展。

边界：Mock/离线，不接真实账号，不改生产。

## 设计

- **Bundle**：`shared_context` / `role` / `skills` / `task_summary` /
  `version`（含 `context_revision`）五段，缺段或多段直接拒绝。
- **规范化**：Unicode NFC、CRLF→LF、逐行去尾空白、首尾去空白；
  `skills` 按集合处理（去重排序）；其余列表保序；映射键在规范 JSON 中排序。
- **Fingerprint**：`sha256("amos-context-fingerprint/v1\n" + 规范化 JSON)`
  （sort_keys、紧凑分隔符、UTF-8）。同输入同指纹；role/skills/context/
  task_summary/version 任一变化（含 task/context revision）即新指纹。
- **账本**：SQLite，按 `(task_id, agent_id, context_revision)` 记录，
  只存 fingerprint + 分段 hash + 记录校验和，不存上下文内容。
  不跨 task/agent 复用。
- **决策** `plan()`：
  - `reference`：同 task+agent 最近交付指纹相同 → 只引用，不重复发送；
  - `incremental`：有可信历史但指纹变化 → payload 只含变化段；
  - `full`：无历史 / 账本损坏不可读 / 记录 hash 不匹配 / 记录畸形 →
    安全全量发送，绝不猜测已同步。
- **交付** `deliver(task, agent, bundle, send_fn)`：plan→send→落账在
  独占锁内（文件账本用 `<ledger>.lock` flock，跨实例/进程串行）；
  send 成功后才落账，失败不落账、下次重试。并发同 task/agent
  未变上下文只发送一次。
- **凭据**：凭据形状字段名/值在生成 fingerprint/payload/prompt/日志/
  账本之前整体拒绝（`CredentialRejectedError`，只报字段路径不报值）；
  日志只含 task/agent/action/reason/指纹前缀，不含内容。

## 用法

```python
from orchestration.context_fingerprint import ContextDeduper, render_prompt

deduper = ContextDeduper("ctxfp.sqlite3")
decision = deduper.deliver(task_id, agent_id, bundle,
                           lambda d: send_to_agent(render_prompt(d)))
# decision.action: "reference"（未发送）| "incremental" | "full"
```

## 测试

```
python3 -m pytest orchestration/test_context_fingerprint.py -v
```

覆盖任务书 5 项（同输入同指纹；role/skills/context/task revision 变化改指纹；
相同上下文重试不重复注入；历史丢失安全全量；并发同 task/agent 不冲突）
+ 增量 payload、跨 task/agent 不复用、账本损坏/hash 不匹配/畸形记录全量、
send 失败不落账、凭据形状拒绝且不入 prompt/日志/账本。
