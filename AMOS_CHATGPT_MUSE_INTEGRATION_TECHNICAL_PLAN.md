# 接入技术方案
VPS证据: 六容器 healthy /health200 (12-10实查), 只绑127.0.0.1:8080, 公网仅443/22
API合同: 见 src/api.py 路由 (agents47 tasks154 artifacts240 coordinator286 audit303, ADMIN Bearer)
认证: 现 ADMIN 全权; 设计 ChatGPT 独立 service identity, 仅建任务/查己任务/读授权结果, 可轮换撤销审计
方案比较: Custom Connector/MCP 需 ChatGPT 侧支持; HTTPS API 需域名+TLS+反代+防火墙, 当前缺域名入口 BLOCKED
闭环: ChatGPT->HTTPS->Hub->Muse轮询->回传->ChatGPT取结果, 幂等键+超时重试
