# P0-B Revision 4 固定 SHA 复审记录

- Delivery SHA: `af605181eac91cfe28aabc58761a7c6935bfcb2f`
- Implementation SHA (reported): `97c5e4aaec22f655db1181f9e5090d5bdf21ab9e`
- Review status: **NEEDS REVISION**
- Scope: 仅复审当前交付报告及该固定 commit 可见证据；不批准进入 P0-C。

## 已有进展（按交付报告自述）
- R4-1 PostgreSQL 测试隔离：报告为 PASS，采用显式 opt-in、随机临时库及身份校验，移除 DROP public。
- R4-2 Outbox：语义指纹字段扩充，并报告同 key 不同 reason 冲突测试；崩溃恢复仍未完整验证。
- R4-3 Transfer：报告双 ADMIN 并发转交、唯一约束冲突处理及 fencing 改进。
- SQLite P0-B：报告 7 passed。
- 生产未改动，未进入 P0-C。

## 阻断项
1. PostgreSQL 报告明确标记 PARTIAL：PG-12 崩溃恢复、PG-17 审计 DB 故障 503 未覆盖。不能将局部 PG 测试描述为完整 PG 验收。
2. CI 明确 BLOCKED：无 GitHub Actions run URL / 成功运行证据。存在 workflow 文件不等于 CI 通过。
3. 因以上两项，R4-2/R4-4/R4-5 尚未满足上一轮修订任务书的完整验收要求。

## 裁定
Revision 4 相比 Revision 3 有实质进展，但当前证据不足以批准 P0-B。保持 **NEEDS REVISION**，不启动 P0-C/D/E/F、R11、M2-1B、Provider 接入或生产部署。

## 下一步
补齐 PG-12 与 PG-17 的可复现 PostgreSQL 16 测试及原始日志；解决 workflow 权限/配置阻塞并取得真实 CI run URL、job 结果与 commit SHA 绑定证据。随后提交新的固定 SHA，等待独立复审。
