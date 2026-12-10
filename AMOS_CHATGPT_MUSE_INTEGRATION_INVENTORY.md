# AMOS 集成盘点
仓库 https://github.com/yspeng0366/amos-review-deliveries (审查交付仓)
生产 VPS DediRock 96.44.177.20 /opt/amos 六容器 healthy, Alembic 005, 只绑127.0.0.1:8080
Relay Hub 已实现: app/api.py /tasks /coordinator /artifacts /audit /agents (ADMIN Bearer)
ChatGPT 直连 Hub: 缺失(无对外公网 API/MCP), 现靠 GitHub 链接人工转发
Review Bridge: 阶段1 PASS, 阶段2 R10 commit 2d877964, SQLite 11 passed, PG CI BLOCKED(workflow scope)
Provider: Cue unverified 未注入 Key; 小豆/Today/Hark 无官方入站 API, Manual Handoff
最小闭环: ChatGPT->GitHub链接->用户转发->Muse->push->ChatGPT 读取 (现行); 直连需公网 API+认证(待开发)
缺失: PG CI 授权、ChatGPT 直连通道、Cue Key 注入验收
