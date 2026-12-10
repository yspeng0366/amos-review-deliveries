# P0-B 独立身份与任务归属设计（待审查，未实现）

> 依据冻结合同 V3.1/1.0。设计 PASS 不代表实现。本文件为 P0-B 代码前设计，审查通过后实施。

## 1. Principal 模型
三个独立 principal 类型：`chatgpt`、`muse`、`admin`。服务端表 `principals`（id UUID、type、display_name、status active/revoked、created_at）与 `credentials`（id、principal_id、token_hash HMAC-SHA256+pepper、audience 固定 `amos-hub`、scopes 数组、expires_at、revoked_at、last_used_at）。不透明 Token，原文只在签发时出现一次，库中只存哈希；ADMIN_BOOTSTRAP_TOKEN 仅作 admin 引导/ break-glass，不冒充 chatgpt/muse 身份，P0 完成 admin 凭据迁移后评估停用。

## 2. 认证与上下文
认证中间件：解析 Bearer → 查哈希 → 校验 audience/status/过期（过期 410 credential_expired，无效/撤销/audience 不符 401）→ 注入不可变 principal context（principal_id/type/scopes/correlation_id）。请求体 requester/actor/owner 字段一律忽略或按合同 422（服务端字段注入）；身份只来自认证层。scope 不足 403，principal_type 与端点不匹配 403。

## 3. Scope（冻结合同）
ChatGPT：tasks:create/read-own/cancel-own、artifacts:read-own。Muse：tasks:claim（含 ack）、tasks:execute（renew/progress/result/release）、artifacts:write。ADMIN：合同内管理 scope，全部审计，Gateway 不暴露 ADMIN。

## 4. 对象级授权（全链路）
- 创建：服务端绑定 owner_principal_id=认证 principal；幂等键作用域 (principal_id, idempotency_key)，同键同内容重放原任务、同键异内容 409、跨 principal 互不可见不可探测。
- ChatGPT 读/事件/结果/Artifact list/download/cancel：WHERE id=? AND owner_principal_id=?，不命中统一 404（防 IDOR/枚举）。
- Muse 操作：必须持有当前有效 lease（lease_id+fencing_token+execution_id 与行内一致且未过期）；过期未接管 410、旧 fencing 409、非当前执行者 404、终态写入 409。
- Artifact upload：校验身份+租约+task 一致+非终态+大小/MIME 魔数/SHA256，owner 服务端继承任务 owner；download 校验 owner 或 admin。
- ADMIN：跨 owner 操作须 scope+审计（actor principal、原因、correlation_id）。

## 5. 数据模型变更（迁移 006 起，非生产）
principals、credentials 新表；tasks 加 owner_principal_id（FK，索引）、execution_id、lease_id、claim_count、deadline_at、cancel_requested 布尔、external_status 映射列或视图；idempotency 唯一约束改为 (owner_principal_id, idempotency_key)；artifacts 加 owner_principal_id、sha256、idempotency 作用域 (task_id, idempotency_key)；audit_logs 补 actor_principal_id/correlation_id。回滚：每迁移配 downgrade，测试库验证 up/down/up。

## 6. 威胁与对策
IDOR/枚举→统一 404+owner 条件查询；伪造 requester/owner→服务端绑定+注入 422；幂等跨身份泄露→复合作用域；旧执行者写→fencing 原子条件更新；Token 泄露→哈希存储+撤销+过期；ADMIN 越权→scope 分离+审计+Gateway 不暴露。
