# 基础设施盘点（I-FIX1 源码实查）
API app/api.py: /tasks CRUD+dispatch/poll/collect/cancel(154-225),
/coordinator/plan|run|blocked(286-300), /artifacts POST/GET/
download/verify(240-283), /audit(303), /agents Registry(47-93)。
Coordinator app/coordinator.py plan/run; Worker app/worker.py;
Queue app/queue.py Redis Streams; Models app/models.py;
Alembic migrations 001-005; Artifact app/artifacts.py+storage.py
Silo S3; 审计 AuditLog+/audit。
复用: Task/Artifact/审计/Registry/队列。需新增: review_tasks/
verdicts 表+迁移006、Manifest 生成、verdict 接受校验。
链接: Muse remote-storage 约2天过期可重生成,旧版文件不可变
(新上传新URL); 无登录可读(拿到链接者可开)须只放审查材料。
费用: 复用 VPS/Silo/DB,零新增,不调 OpenAI API,不改生产。
