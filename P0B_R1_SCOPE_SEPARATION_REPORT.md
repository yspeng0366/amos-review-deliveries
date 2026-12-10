# R1 scope 分离
agents/providers/config/principals/credentials/audit 读写 scope 分离（read 路由只读 scope、写路由 write/replay）；只读凭据 GET 200、POST/PATCH 403 实测（sqlite）。冻结外部 scope 未改名，新增为 ADMIN 内部 scope。
