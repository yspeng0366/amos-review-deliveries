# ADMIN scope 测试（sqlite）
只读 admin:tasks:read：GET /tasks 200，POST /tasks 403，POST /coordinator/plan 403；chatgpt 用旧 /tasks 403；正确 scope 全通（全套 273 passed）。PG NOT RUN。
