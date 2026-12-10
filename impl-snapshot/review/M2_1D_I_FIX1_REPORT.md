# AMOS M2-1D-I-FIX1 报告：Storage Delete 自动化回归测试补齐

基线：M2-1D-I（源码包 SHA-256 26456cb4…5a51）
性质：只补测试，未改任何生产逻辑；未调用真实 Silo/Manus，
未部署，未执行真实 harness（门控保持关闭）。

## 一、变更

仅新增 1 个文件：`tests/test_storage_delete.py`（+117 行）。
生产代码零改动——测试未发现真实缺陷，M2-1D-I 补的两个
delete() 实现与任务书预期行为一致。

注：原 `tests/test_artifacts.py` 中的 MockTransport handler
对 DELETE 返回 405 的问题，新测试文件自带支持 DELETE
状态可控的 handler，未修改原有测试文件。

## 二、新增测试清单与结果（13 项，全过）

| 测试 | 覆盖要求 |
|---|---|
| test_local_delete_existing_file | Local 删除已有文件，exists 转 False |
| test_local_delete_missing_file_is_idempotent | Local 删除不存在文件幂等成功（连删两次） |
| test_local_delete_rejects_path_escape | Local 删除路径越界（../ 与 a/../../）均抛 StorageError |
| test_minio_delete_success_statuses[200] | MinIO DELETE 200 成功且对象消失 |
| test_minio_delete_success_statuses[204] | MinIO DELETE 204 成功且对象消失 |
| test_minio_delete_404_is_idempotent | MinIO DELETE 404 幂等成功，不抛错 |
| test_minio_delete_error_status_raises[400/403/500/503] | 其他错误状态抛 StorageError（4 参数） |
| test_artifact_service_delete_local_backend | ArtifactService.delete：本地后端对象与 DB 记录均删除，get 抛 ArtifactError |
| test_artifact_service_delete_minio_backend | ArtifactService.delete：MinIO（MockTransport）后端对象与 DB 记录均删除 |
| test_artifact_service_delete_discovered_metadata_only | 仅元数据（discovered）Artifact 删除只删 DB 记录、不触存储、不报错 |

单文件运行：13 passed。全部使用假凭据（fake-ak/fake-sk）
与 MockTransport，DELETE 请求同样断言 SigV4 Authorization 头。

## 三、全量回归

- SQLite：**267 passed**, 15 skipped, 3 warnings
  （= I 基线 254 + 新增 13，skip 数不变）
- PostgreSQL 16：**281 passed**, 1 skipped, 3 warnings
  （= I 基线 268 + 新增 13，skip 数不变）
- 真实 harness：门控关闭，未执行

## 四、验收含义

本阶段只表示 delete() 行为已有自动化回归覆盖，
不代表 VPS 已部署或真实 Cue 闭环已验证。
最终由 ChatGPT 独立审查。
