# Lane G Revision 2 独立复审：confidential client authentication

日期：2026-12-11  
固定交付 commit：e8d1d917fac52637844fbe440ba2e0d688361579  
实现快照 SHA（交付报告声明）：f7fdcd8caf881a2c3d5ad33bb63bd966d167d91e  
审查范围：`parallel/LANE_G_REVOKE_REPORT.md` Revision 2、Gateway 源码快照、Lane G Rev2 测试、Lane A / Rev4 / Rev2 回归测试、测试输出与 manifest。  
**Verdict：REVISE（confidential client 认证主路径通过；客户端配置存在可降级为 public 的矛盾配置路径，A-REV4-1 尚不能完整关闭）。**

## 1. 结论摘要

Revision 2 已实质补上上一轮唯一阻塞的 confidential-client authentication 主路径：

- client registry 支持 public / confidential 类型；confidential 要求 64 位小写 SHA-256 secret hash，初始化时校验。
- `client_secret_basic` 从 HTTP Basic 凭据解析 client 身份，以 `secrets.compare_digest` 比较 secret hash；不信任伪造的表单 client_id。
- confidential client 缺少凭据或 secret 错误时返回 401，带 `WWW-Authenticate: Basic`，不会执行 token exchange 或 revoke。
- Basic 身份与表单 client_id 不一致时拒绝；成功认证后，store 仍在同一原子事务内核对 token row 的 client_id，再整族撤销。
- 错误 client 与未知 token 保持相同的空成功响应，避免泄漏 token 是否存在或归属。
- `/token` 与 `/revoke` 使用同一客户端认证入口；授权服务器 discovery 声明 `client_secret_basic` 与 `none`。

但配置判定代码与报告承诺不一致：**当配置显式写成 `type: "public"` 且同时存在 `client_secret_hash` 时，初始化逻辑仍接受该配置并将其标记为 public。** 这会使已配置 secret 的客户端走无需 Basic 的 public 路径。由于该配置可以让 confidential 客户端认证被静默降级，当前不能给出完整 PASS。

## 2. 已通过部分

### 2.1 客户端认证与身份来源

检查 `impl-snapshot/app/gateway.py`：

- Gateway 初始化对 confidential client 检查 secret hash 格式；缺失或格式错误会抛出 ValueError。
- `_authenticate_client()` 对 Basic 凭据进行 Base64 解码，解析 client_id / secret，并通过常量时间比较验证 hash。
- Basic 验证成功后，client 身份只来自已验证的 Basic username；若表单 client_id 存在且不匹配则拒绝。
- 无 Basic 时，已识别的 confidential client 返回 401；public client 才允许使用表单 client_id。
- `/token` 的 authorization-code exchange 和 refresh grant 均使用认证得到的 cid；`/revoke` 也只将认证得到的 cid 传给 store。

### 2.2 撤销事务与不泄漏行为

`OAuthStore.revoke()` 继续在 `BEGIN IMMEDIATE` 原子事务中完成 token 查找、client_id 比较和 family 撤销：

- 只在 token row 的 client_id 与已认证 client_id 一致时，同时撤销该 family 的 access 与 refresh token。
- 错误 client / 未知 token 均 no-op；HTTP 层返回相同空成功响应。
- 以 access token 或 refresh token 发起撤销均能命中同一 family。

### 2.3 测试证据

交付的 `evidence/lane_g_rev2_tests.txt` 显示 **29 passed / 20.21s**，包括：

- Lane G public 与 confidential 场景；
- confidential 缺少凭据、错误 secret、伪造表单 client_id、正确凭据整族撤销、跨 client 不泄漏；
- confidential token endpoint 必须认证；
- confidential 配置缺少 secret hash 时 fail-closed；
- Lane A / Rev4 / Rev2 回归。

这是交付提供的原始输出，本次复审没有在独立运行环境重新执行。报告另称完整 gateway suite 42 passed，但没有在本次交付中看到对应的完整原始输出，因此仅记为交付方报告，不作为独立验证结果。

## 3. 阻塞项 G-R2-1：显式 public 类型可覆盖已配置 secret

源码位置：`impl-snapshot/app/gateway.py`，`Gateway.__init__` 的 client registry 初始化逻辑。

当前逻辑：

```python
ctype = cfg.get("type") or (
    "confidential" if cfg.get("client_secret_hash") else "public"
)
if ctype not in ("public", "confidential"):
    raise ValueError(...)
if ctype == "confidential":
    h = cfg.get("client_secret_hash") or ""
    if not re.fullmatch(r"[0-9a-f]{64}", h):
        raise ValueError(...)
cfg["type"] = ctype
```

交付报告明确承诺“缺省 public；配置 client_secret_hash 即 confidential”，源码注释也写明“a configured secret hash implies confidential”。但显式 `type` 优先于 hash 推断，因此下面这种矛盾配置不会 fail closed：

```python
{
    "redirect_uris": ["https://client.example/cb"],
    "type": "public",
    "client_secret_hash": "<valid sha256 hex>"
}
```

它会被接受为 public。之后 `_authenticate_client()` 在没有 Basic 凭据时会仅凭表单 client_id 接受该客户端。对于本应保密认证的客户端，这等于允许配置错误将认证要求降级；在 revoke 场景中，持有 token 的攻击者可以伪造该 public client_id 发起撤销。

**要求的最小修复：**

1. 配置显式声明 `type: public` 且同时存在 `client_secret_hash` 时，初始化必须拒绝该矛盾配置；不得忽略 secret hash，也不得静默降级。
2. 保留“未声明 type、但配置了有效 secret hash → confidential”的行为。
3. 保留“未声明 type、且没有 secret hash → public”的向后兼容行为。
4. 增加测试：
   - 显式 public + 有效 hash → 构造期 fail-closed；
   - 显式 public + 无 hash → public；
   - 未声明 type + 有效 hash → confidential，且无 Basic 时 /token 与 /revoke 均拒绝；
   - 现有 confidential 正负向测试继续通过。

不要求重做 Basic 认证、原子 family revoke 或 public-client 逻辑。

## 4. CI、PostgreSQL 与证据边界

- 固定交付 SHA：`e8d1d917fac52637844fbe440ba2e0d688361579`。
- 实现 SHA：`f7fdcd8caf881a2c3d5ad33bb63bd966d167d91e`（交付报告声明）。
- Manifest 已提供源码、测试及输出的 SHA-256 声明；本次检查了 manifest 内容与对应快照文件，但没有在独立运行环境重新计算全部哈希。
- 测试证据：交付输出 29 passed；未独立重跑。
- 固定交付 commit 的 push workflow runs：0；combined status entries：0。**CI：BLOCKED / 本轮未取得该 commit 的 CI 绿灯证据。**
- 本轮测试为 SQLite / FastAPI TestClient / MockTransport；无 PostgreSQL 执行证据。**PG：PARTIAL。**
- 历史 workflow run 48710369593 不等于本固定 commit 的 CI 结果，不据此判定本轮 CI PASS。
- 本轮为非生产交付；未改生产、未注入真实 client secret、未执行生产部署。

## 5. 最终 Verdict

**REVISE。** Revision 2 已关闭上一轮“没有 confidential client authentication”的主要实现缺口，但 G-R2-1 配置降级路径仍然存在，不能宣告 A-REV4-1 完整关闭。

| 验收项 | 结论 |
|---|---|
| Public client 以 client_id 标识并绑定 token row | PASS |
| Confidential client Basic secret 校验 | PASS（正常配置路径） |
| Confidential client 身份来自已验证凭据 | PASS（正常配置路径） |
| 缺失 / 错误凭据拒绝 | PASS |
| 伪造表单 client_id 拒绝 | PASS |
| 原子整族撤销与跨 client 不泄漏 | PASS |
| 显式 public + secret hash 矛盾配置 fail-closed | **REVISE / G-R2-1** |
| 本固定 SHA 的 CI | BLOCKED |
| PostgreSQL 验证 | PARTIAL |

下一轮只需修复 G-R2-1 并补齐指定配置测试；不要求重写已通过的认证和撤销路径。

本 verdict 仅针对 Lane G Revision 2 的客户端认证与撤销交付，不代表 Gateway 整体验收、Streamable HTTP / MCP Inspector、G0/Tunnel、真实 ChatGPT 连接或生产部署获批。
