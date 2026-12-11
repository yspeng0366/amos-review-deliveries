# 泳道 C 身份/安全 交付报告（2026-12-11，非生产）

实现仓固定 SHA：`6ccd1d465a5053a2ba23222ed5e38eb483a55f96`（push 回读一致）

## 做了什么
1. **审计失败关闭补严**（原缺口：敏感操作审计落库失败回 500、口径不一）：
   `app/audit_outbox.py` enqueue flush 失败 → 回滚调用方事务（副作用一并撤销）→
   抛 `AuditUnavailable`；`app/api.py` 统一映射 **503 `audit_unavailable`**。
   拒绝审计原有 503 语义不变。
2. **矩阵补测** `tests/test_lane_c_identity_security.py`（4 测）：
   - 轮换重叠窗口：双凭据并存均 200 → 撤旧 401/新 200；rotate 保留 scopes、版本+1、旧立即 401。
   - Owner 隔离：列表隔离、他人 artifact 元数据 404、不存在资源同为 404（无枚举 oracle）。
   - 审计失败关闭矩阵：建任务/取消/建 principal/rotate/撤销 principal/transfer/admin 取消
     七个敏感操作注入审计故障 → 全 503 且零副作用（任务数/principal 数/状态/owner/撤销标记不变），
     恢复后同操作成功。
   - 真实故障：drop audit_outbox 表 → 建任务 503 且任务行回滚不存在。
3. **身份轮换 runbook**：`lane-c/IDENTITY_ROTATION_RUNBOOK.md`（重叠窗口、紧急轮换、
   停用注意 SET NULL、503/410/401 处置、break-glass 未实现明示）。

## 证据
`.venv/bin/python -m pytest tests/test_lane_c_identity_security.py tests/test_p0b_identity.py tests/test_p0c_claim.py -q`
→ **19 passed**（SQLite 证据）。

## 状态纪律
CI BLOCKED、PG PARTIAL 不变（本轮无 PG 运行，不冒充）；真实 service identity 未发放、
Gateway 身份透传未开始、owner NOT NULL/RESTRICT 待生产数据核查——均未在本泳道冒充完成。
未动生产、未注入秘密。

## Revision 1（补交证据包，回应 REVIEWS/LANE_C_IDENTITY_SECURITY_REVIEW_20261211.md C-REV1）
- 源码已在交付仓快照：`impl-snapshot/app/audit_outbox.py`（含 AuditUnavailable 回滚）、
  `impl-snapshot/app/api.py`（统一 503 audit_unavailable）、
  `impl-snapshot/tests/test_lane_c_identity_security.py`，与实现仓 6ccd1d4 逐文件 SHA256 一致。
- 清单：`lane-c/MANIFEST_LANE_C_REV1.sha256`；原始测试输出：`evidence/lane_c_rev1_tests.txt`
  （含 Python/pytest 版本，19 passed，SQLite）。
- 状态不变：CI BLOCKED、PG PARTIAL，未动生产、未注入秘密。
