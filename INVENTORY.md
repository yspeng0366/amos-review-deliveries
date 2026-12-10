# 基础设施盘点（content commit 9912644d 源码实查）
src/api.py: /health33 /ready36 /agents47-84 /tasks154,175,181,
events187 result193 dispatch213 poll216 collect219 cancel222
continue225 /artifacts240,249,257 download266 verify277
/coordinator/plan286 run291 blocked299 /audit303。
src/coordinator.py plan/run; src/worker.py Worker; src/queue.py
Redis Streams; src/models.py; migrations 001-005;
src/artifacts.py+storage.py Silo; src/registry.py Registry。
复用 Task/Artifact/审计/Registry/队列; 新增 review_tasks/
verdicts+迁移006/Manifest/verdict校验。零新增费用,不改生产。
行号经 git show 9912644d:src/api.py | nl -ba 核对: health33 ready36 agents47 tasks154 artifacts240 plan286 audit303
