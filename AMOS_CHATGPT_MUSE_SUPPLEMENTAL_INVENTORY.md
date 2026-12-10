# 补充盘点
主仓: 无公开主仓, 生产代码在 VPS /opt/amos (I-FIX1, Alembic005); 交付仓 yspeng0366/amos-review-deliveries
VPS: 六容器 api/worker/postgres/redis/minio/caddy healthy, /health 200 (2026-12-10实查)
API: /health /ready 公开; /agents /tasks /artifacts /coordinator /audit /reviews 均 ADMIN Bearer
模块: app/api.py coordinator.py worker.py queue.py models.py artifacts.py storage.py registry.py auth.py review.py
外部入口: 无 MCP/Webhook/SSE/WebSocket 对外; Hub 只绑 127.0.0.1:8080
ChatGPT 接入条件: 需公网入口+独立认证+权限隔离, 当前 BLOCKED
缺失: PG CI 授权 BLOCKED; Cue Key 未注入; 直连通道未建
