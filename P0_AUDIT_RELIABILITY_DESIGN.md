# P0 审计可靠性设计（R13，待审查，未实现）

## 机制：PostgreSQL 事务性 outbox
表 `audit_outbox`(id UUID, dedupe_key unique, payload jsonb, status pending/delivered/failed, attempts, next_retry_at, created_at, delivered_at)。审计事件先落 outbox（持久化），投递器异步写入 `audit_logs`（dedupe_key 唯一防重），成功标记 delivered 并定期清理已投递记录。
- 写入型操作：业务变更+事件+audit_outbox 同一 DB 事务，任一失败整体回滚，API 503，不产生无审计状态变更。
- 只读成功/拒绝：处理请求时同步写 audit_outbox（单行 insert），成功后才返回响应；禁止进程内内存队列作唯一重试手段。
- 审计字段：principal_id/type, action, resource_type/id, correlation_id, execution_id, outcome, failure_reason, created_at；不记 Token/Cookie/API Key/完整 payload/Artifact 内容。

## 故障策略
| 场景 | 策略 |
|---|---|
| DB 不可用 | 写入型与敏感只读（跨 owner 查询、Artifact 下载、全局审计读、ADMIN 操作）503 拒绝；普通只读拒绝亦 503（无法持久化拒绝审计时不返回未审计响应） |
| outbox 写成功、audit_logs 投递失败 | 响应正常返回；投递器指数退避重试（1s→5m 上限），dedupe 防重 |
| outbox 积压 | 积压量/最老年龄指标告警（阈值：>10000 或 >10min）；积压不阻塞业务但触发运维告警，超硬阈值（>100000）敏感操作降级 503 |
| 最终失败 | attempts≥20 转 failed 死信，告警人工处理，记录保留不删除；恢复后可重放 |
| 恢复 | DB 恢复后投递器自动续投；死信经 ADMIN 审计入口重放并审计该操作本身 |

## 完整性口径
审计完整 = outbox 已持久化且最终投递成功；存在 failed 死信或积压超阈值时不得宣称审计完整，交付报告须标注。越权 404 外部一致、内部审计记真实原因。
