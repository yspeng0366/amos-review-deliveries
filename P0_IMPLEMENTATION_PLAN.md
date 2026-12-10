# P0 实施计划（非生产）

> 边界：仅开发/测试环境；不改生产/证据/快照；不启 R11/M2-1B/Cue/豆包/Today/Hark；无付费 API；合同缺陷只报证据不擅改。每阶段固定 SHA 交付后暂停等复审。

## 模块依赖图
```
ChatGPT ──(MCP Gateway, P0-E)──▶ /chatgpt/v1 ─┐
Muse ───────────────────────▶ /muse/v1 ─────┤
ADMIN ────────────────────────▶ /admin ───────┤
                                              ▼
 auth 中间件(principal context) → 对象级授权 → tasks 服务(状态机/租约/fencing)
                                              ├─ PostgreSQL(权威, 事务+行锁)
                                              ├─ Redis(队列/通知, 非权威)
                                              ├─ Artifact 存储(Silo/本地测试桶)
                                              └─ audit_outbox → 异步投递 → audit_logs（写入型同事务落 outbox，只读同步落 outbox，见 P0_AUDIT_RELIABILITY_DESIGN.md）
复用：Task/Artifact/Coordinator/Worker/queue/storage/task_state；新增：principals/credentials、外部 API 路由、脱敏响应层。
```

## 阶段与验收
| 阶段 | 内容 | 验收证据 | 状态 |
|---|---|---|---|
| P0-A | 基线确认（本交付） | P0_SOURCE_BASELINE.md | PASS（PG/Redis 环境 NOT STARTED） |
| P0-B 设计 | 身份/归属设计 | P0_AUTHORIZATION_DESIGN.md | 已完成设计审查，阶段一文档收口待最终复审 |
| P0-B 代码 | principals/credentials/中间件/owner 绑定/对象级授权+迁移006 | 单元+PG 集成测试报告 | NOT STARTED |
| P0-C | ChatGPT/Muse 外部协议全端点、租约/fencing/取消202/幂等 | 合同校验+API 矩阵+测试 | NOT STARTED |
| P0-D | 安全/并发/Redis 中断/Artifact 测试，PG 真实运行 | P0_SECURITY/POSTGRESQL 报告 | NOT STARTED |
| P0-E | MCP Gateway 可行性（平台阻塞则最小复现） | P0_MCP_CONNECTIVITY_REPORT | NOT STARTED |
| P0-F | 非生产 E2E 十步闭环 | P0_E2E_ACCEPTANCE_REPORT | NOT STARTED |

## 迁移与回滚
迁移 006+ 仅非生产库；每迁移 up/down 可逆，测试库 up→down→up 验证；数据回填 owner 仅测试数据。生产迁移不在本任务授权内，另行立项审批。

## 环境计划
一次性 PG16 + Redis7（compose test profile 或 CI service，独立凭据、独立卷、用后销毁）；测试命令固定：`pytest -q`（sqlite 层）与 `AMOS_PG_TEST_URL=... pytest tests/test_postgres_integration.py`（PG 层），报告注明环境/版本/结果。CI：实现仓建 GitHub Actions（pg/redis service）后才可称 CI，未建前如实标注未执行。

## 阻塞项
实现仓已建（amos-hub-impl 私有，基线 974f6c3）、uv.lock 已提交；CI workflow 因 token 无 workflow scope 被拒推送（BLOCKED），PG/Redis 一次性环境待 CI 落地。P0-B 代码 NOT STARTED；阶段一审查通过后允许启动 P0-B 身份权限实现。

审计架构（R13 定版）：audit_outbox → 异步投递 → audit_logs；去重/退避/死信/积压告警，DB 不可用时写入与敏感只读 503。
