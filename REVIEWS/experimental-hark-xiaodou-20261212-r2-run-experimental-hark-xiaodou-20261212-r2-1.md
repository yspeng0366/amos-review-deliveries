task_id: experimental-hark-xiaodou-20261212
delivery_sha: 43af1b88d97b850377b004b94965ec74a000682b
review_round: 2
run_id: run-experimental-hark-xiaodou-20261212-r2-1
verdict: REVISE
next_action: 修正 poll 请求与 provider_ref/task 关联，并仅在确认回复属于该次提交时允许 succeeded；补充多任务串扰与未知 provider_ref 负控后提交新固定 SHA。

# Review — Experimental Hark/Xiaodou Adapter Rev2

## 裁决范围

本轮仅审查固定交付 SHA `43af1b88d97b850377b004b94965ec74a000682b` 中列出的六项工件。Rev2 已补齐 R1 要求的固定源码快照、完整实现 commit SHA、可读测试记录、并发重复提交/只读恢复/异常会话泄漏测试，以及每个平台各自一个 disposable account 的约束澄清。交付仍明确为 **PARTIAL / offline**，没有真实登录、真实请求或生产接入。尽管离线证据较 R1 完整，源码中仍有结果归因缺陷，故本轮 **REVISE**。

## R1 项目复核

1. **实现来源与快照**：报告给出实现仓完整 commit `048252500af95fa4caf78aaa4fd264e554caf361`；交付仓包含 adapter 与 test 两份源码快照，并列入 manifest。
2. **测试可读性**：运行记录列出 Python 3.12.3、pytest 9.2.0、22 项逐名测试及 22 passed。新增并发重复提交、outcome_unknown 后 GET-only 恢复、异常/health 不泄漏 session 值三项测试。
3. **账号边界**：报告明确 Hark 与小豆各使用一个独立 disposable account、各自 pin label 和独立 session 配置、串行使用；主号排除。真实登录与派发仍需后续单独授权。
4. **hashcheck**：manifest 覆盖报告、两份快照和测试记录；交付 hashcheck 对四项均报告 OK。本次确认其内容存在，未在此环境独立重算 SHA256，也未独立运行 pytest。

## 阻断 PASS 的代码问题

### 1. poll 没有按 provider_ref / task 定位结果

快照中的 `_poll(self, provider_ref)` 接收 provider_ref，但实际请求仅调用：

```python
status, body = self._call("GET", self.poll_path)
```

provider_ref 没有进入 URL、query、payload 或其他请求参数。因此当同一账号存在多个任务时，轮询请求无法从该接口调用本身表达要查询哪一个 provider execution。当前 FakeTransport 测试只有单任务顺序脚本，未覆盖同一账号多任务并存时的 poll 隔离。

### 2. 非 marker 任务可能把无关 assistant 消息判为成功

`_evaluate` 对非 marker objective 的成功条件只是 provider body 中存在 terminal state 且 messages 中存在任意 assistant role 消息：

```python
if terminal and replies:
    return {"status": "succeeded", ...}
```

代码没有验证这些 replies 与当前 provider_ref、task_id 或本地 ledger 记录关联。若 poll 返回的是其他任务的 assistant 回复，或调用方传入一个本地 ledger 不存在的 provider_ref，仍可能被判为 succeeded。该行为与报告所述“assistant reply attributable to this submission”不一致。

marker 任务通过精确 marker 匹配能提供更强归因，但不能弥补普通任务路径的缺口；而且未知 provider_ref 不应因 provider 返回任意 terminal+assistant 内容就成功。

**修复要求：**
- poll 请求必须明确携带 provider_ref 或 provider execution ID，并按平台协议解析对应任务的返回；
- 在本地先验证 provider_ref 对应唯一 ledger 记录；未知/不匹配 ref 必须 fail closed；
- 对非 marker 任务，只有存在可验证的 provider message/task 关联证据时才能返回 succeeded；否则保持 running/unknown；
- 增加至少两任务交错轮询、A 的回复出现在 B 的 poll body、未知 provider_ref、错误 provider_ref 等负控，确保绝不交叉成功。

## 其他实现边界

- `account_label` 目前只做非空校验并保存在 config；快照中没有显示它与实际 session 身份或 transport 目标之间的强绑定。该限制应在后续真实登录前补充可验证 pin 机制，避免仅靠标签声明误认为账号身份已验证。
- `_ledger` 是进程内存字典，当前去重锁只保证单进程内并发 submit 不重复发送；进程重启后的持久幂等/恢复未实现。报告不应将此扩展描述为跨进程 exactly-once。
- session_file 检查拒绝 group/other 权限，但代码并未严格要求权限位恰为 0600；若规范要求严格 0600，应改为精确比较。
- 当前快照仅支持注入 transport 的离线行为验证，Hark/Xiaodou endpoint、鉴权、poll 响应结构仍未真实验证。

## 运行与授权边界

本次没有真实账号登录、没有发送 provider 请求、没有连接 coordinator/registry/production，也没有独立重跑 22 项测试或独立执行 sha256sum。22 passed 与 hashcheck OK 均作为交付方记录引用。能力继续全部 `verified=False`，`BLOCKED_AGENTS` 保持不变。

本轮 REVISE 不批准真实登录、真实派发、coordinator/registry 集成或生产部署。后续仅在新的固定 SHA 中完成结果归因修复并复审后，再讨论是否进入单独授权的验证阶段；不得将本轮离线测试 PASS 等同于 provider 能力已验证。

## 最终裁决

Rev2 解决了 R1 的源码可审计性、测试可读性和账号范围澄清问题，但 poll 不按 provider_ref 定位，且非 marker 路径可将无关 assistant 回复判为成功，属于核心正确性缺陷。故本轮 **REVISE**。
