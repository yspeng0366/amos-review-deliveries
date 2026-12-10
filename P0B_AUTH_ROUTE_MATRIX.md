# P0-B 逐路由认证矩阵（真实 app OpenAPI 实测）
- /chatgpt/v1/tasks POST chatgpt tasks:create owner=服务端绑定；GET list/detail/events/result tasks:read-own owner 条件 404；artifacts artifacts:read-own 联表 owner；cancel tasks:cancel-own。
- /muse/v1/tasks/{id}/artifacts GET muse tasks:execute + lease_owner=principal/lease_id/fencing/未过期。
- /admin/v1/* admin 对应 admin:* scope（见 P0B_ADMIN_SCOPE_COVERAGE.md）；bootstrap 仅 x-bootstrap-token 一次性。
- 旧 /agents* admin agents:write；/tasks,/artifacts,/adapters,/coordinator admin admin:tasks:read；/audit admin admin:audit:read；/health,/ready 公开。
- OpenAPI 实测 P0-B 路径 30 条（/admin/v1 21、/chatgpt/v1 7、/muse/v1 1、/admin 页面 1）。
