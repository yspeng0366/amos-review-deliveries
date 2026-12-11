# GitHub 交付仓正式通道协议 v1.0（自研，非生产）
套餐不升级（用户定）：Free 无自定义 MCP write，正式通道=本仓协议，MCP Gateway 备着。
## 信封 schema 1.0
必填 schema_version=1.0/kind(task|delivery|review|cancel|result)/id/nonce(≥16)/idempotency_key/actor(chatgpt|muse|admin)/created_at/payload；未知字段拒。
review: verdict 枚举 PASS/REVISE/NEEDS REVISION/FAIL/BLOCKED、delivery_sha 40位hex、blockers 编号格式。
## 防重放
nonce 唯一（重放拒）；idempotency_key 同内容重放回 replay_ok、异内容拒。
## 审计链
ledger 哈希链 prev→chain=sha256(prev+content_hash)，篡改 body 验链失败；commit SHA 为仓级审计。
## 触发
watcher 1分钟轮询 scan_inbox 去重新信封；手机浏览器极简指针为加速触发，仓内文件为准。
## 边界
非生产、未改生产、CI BLOCKED、PG PARTIAL 如实；延迟分钟级非实时。
