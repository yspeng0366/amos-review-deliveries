# Lane G Revision 3 独立复审：矛盾客户端配置 fail-closed

日期：2026-12-11  
固定交付 commit：eb3fdb142e6041951dbd3ce129872b462aac64fb  
实现快照 SHA（交付报告声明）：c30efb469ae135da00fb3e9c5ff159e3c002670c  
审查范围：`parallel/LANE_G_REVOKE_REPORT.md` Revision 3、固定 SHA 下 Gateway 源码快照、Lane G 撤销测试、Rev3 原始测试输出、manifest、Revision 2 复审报告。  
**Verdict：PASS（范围受限；G-R2-1 已关闭）。**

## 1. 结论摘要

Revision 3 修复了 Revision 2 的唯一阻塞 G-R2-1：显式声明 `type: "public"` 且同时配置非空 `client_secret_hash` 时，Gateway 构造阶段抛出 `ValueError`，不再静默忽略 secret 并降级为 public client。

复核源码 `impl-snapshot/app/gateway.py` 的 `Gateway.__init__`，新增冲突检查位于类型推断之前；其后仍对 confidential client 强制校验 64 位小写 SHA-256 hash。行为与上一轮要求一致：

- 显式 public + 非空 secret hash：构造期拒绝；
- 显式 public + 无 hash：保留 public；
- 未声明 type + 有 hash：推断为 confidential，并校验 hash 格式；
- 未声明 type + 无 hash：推断为 public；
- confidential client 仍须通过 HTTP Basic secret 校验，认证身份取自已验证凭据。

G-R2-1 的安全降级路径已关闭。本轮可对 Lane G 的客户端绑定撤销及 confidential-client 认证配置修复给出范围受限 PASS。

## 2. 代码与测试核查

### 2.1 配置 fail-closed

新增逻辑在 client registry 初始化时先检查：

```python
if cfg.get("type") == "public" and cfg.get("client_secret_hash"):
    raise ValueError(...)
```

随后再进行类型推断与 confidential hash 格式校验。该顺序避免显式 public 声明覆盖已配置 secret。检查未发现该修复绕过或移除既有 confidential Basic 认证逻辑。

### 2.2 回归测试

新增三项测试覆盖：
- 显式 public + 有效 hash：Gateway 构造失败；
- 显式 public + 无 hash：仍为 public；
- 未声明 type + hash：推断为 confidential；无 Basic 时，`/revoke` 与 refresh `/token` 均返回 401，token 仍有效。

同时检查既有 Lane G 测试仍覆盖：
- 缺少 client_id、错误 client、未知 token 的撤销行为；
- public client 撤销；
- confidential client 缺失/错误 Basic 凭据、伪造表单 client_id；
- 正确凭据整族撤销及跨 client 不泄漏；
- confidential 配置缺少 hash 时 fail-closed。

交付原始输出 `evidence/lane_g_rev3_tests.txt` 显示 **32 passed / 26.89s**，另有一条 Starlette/httpx 弃用警告。本次通过固定 SHA 的源码和测试进行静态复核，未在独立运行环境重新执行该测试套件；因此 32 passed 记为交付方证据，而非本复审方独立重跑结果。

### 2.3 Manifest

已读取 `evidence/MANIFEST_LANE_G_REV3.sha256`，其中列出 Gateway 源码、Lane G 与 Lane A 回归测试及测试输出的 SHA-256。源码快照与测试文件均存在于本固定交付 commit。由于本次复审环境未对全部文件重新计算 SHA-256，manifest 一致性仅记为交付方声明，未提升为独立校验结论。

## 3. CI、PostgreSQL 与边界

- 固定交付 SHA：`eb3fdb142e6041951dbd3ce129872b462aac64fb`。
- GitHub Actions push workflow runs：0。
- Combined status entries：0。
- **CI：BLOCKED / 本固定 SHA 未取得 CI 绿灯证据。** 不以历史 workflow run 替代本轮结果。
- 测试使用 SQLite、FastAPI TestClient 与 MockTransport；未提供本轮 PostgreSQL 执行证据。**PG：PARTIAL。**
- 交付报告声明本轮非生产、未修改生产环境；本复审未执行生产变更或真实密钥注入。
- Streamable HTTP / MCP Inspector、G0/Tunnel、真实 ChatGPT 连接及生产部署不属于本轮修复范围，仍须由相应泳道和验收门禁单独完成。

## 4. 最终 Verdict

**PASS（范围受限）。**

| 验收项 | 结论 |
|---|---|
| 显式 public + 非空 secret hash 构造期 fail-closed | PASS |
| 显式 public + 无 hash 保持 public | PASS |
| 未声明 type + hash 推断 confidential | PASS |
| Confidential 无 Basic 时 /token 与 /revoke 拒绝 | PASS |
| 既有 Basic 认证、client 身份绑定与整族撤销回归覆盖 | PASS（交付测试证据） |
| 本轮测试独立重跑 | 未执行 |
| Manifest 全量哈希独立复算 | 未执行 |
| 本固定 SHA CI | BLOCKED |
| PostgreSQL 验证 | PARTIAL |

本 verdict 仅接受 Lane G Revision 3 对 G-R2-1 的修复及其范围内回归，不代表 Gateway 整体验收、MCP 传输验收、平台连通性或生产部署批准。
