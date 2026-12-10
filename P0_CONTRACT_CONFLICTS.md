# P0 冻结合同冲突记录

## CC-01 凭据过期状态码：410 vs 401（已裁定：410）
| 文件 | 位置 | 语义 |
|---|---|---|
| 主规格 AMOS_CHATGPT_MUSE_INTEGRATION_TECHNICAL_PLAN_V3.md | §3.4/§9 错误表（行 189/243/265/650） | 过期 410 credential_expired |
| schemas/error-envelope-v1.json、chatgpt-api-v1.json、muse-api-v1.json | code→http 映射 | credential_expired: 410 |
| 权限矩阵 AMOS_CHATGPT_MUSE_PERMISSION_MATRIX_V3.md | §5 认证顺序（行 110） | 已过期 410 credential_expired |
| 权限矩阵同文件 | §10 错误语义表（行 163） | 无凭据/无效/已撤销/**已过期**/audience 错误统一 401 |
| 一致性报告 | V3.1 逐项关闭④ | 凭据过期 410（矩阵认证顺序、ST-04） |
冲突性质：同一冻结文件内部（矩阵 §5 vs §10）及矩阵 §10 与其余全部冻结文件不一致。影响：认证中间件过期分支、ST-04 断言、客户端轮换提示逻辑。
历史处置（已被 2026-12-11 正式裁定取代）：当时不擅自修改冻结合同、认证过期语义实现暂停（建议裁定 410 并修订矩阵 §10，或裁定 401 并同步主规格/Schema/ST-04）。当前有效规则：HTTP 410 `credential_expired`，见下裁定节。

## 裁定（2026-12-11，合同层正式裁定）
过期凭据统一采用 HTTP 410 `credential_expired`。依据：主规格 §3.4/§9、三个 Schema code→http 映射、矩阵 §5 认证顺序、一致性报告 V3.1 关闭④均为 410，矩阵 §10 为唯一异文。已修订权限矩阵 §10：401 行移除“已过期”，新增 410 credential_expired 行。认证过期语义可按 410 实现，ST-04 断言 410。
