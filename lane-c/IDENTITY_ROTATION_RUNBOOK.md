# 身份轮换 Runbook（泳道 C，非生产演练版）

适用：chatgpt / muse / admin service identity 凭据轮换。生产执行须单独批准；
本文只定流程，凭据原文永不入仓/入日志/入对话，只进保险库。

## 原则
- 双凭据重叠窗口：先发新、验证、切流、再撤旧；禁止先撤后发造成断流。
- 每次操作带 reason（1–500 字），审计 outbox 必达；审计失败 = 503 失败关闭，不重试绕过。
- 轮换保留 scopes（`POST /admin/v1/credentials/{id}/rotate` 自动继承并 rotation_version+1）；
  需要改 scope 时走新发凭据（`POST /admin/v1/principals/{id}/credentials`）+撤旧，不用 rotate。

## 计划轮换（到期前 7 天提醒，到期前完成）
1. Admin 签发新凭据（重叠窗口开始），原文一次入保险库，记录 credential_id/rotation_version/到期日。
2. 消费方（Gateway 持 chatgpt 凭据 / Muse worker 持 muse 凭据）切换到新凭据。
3. 冒烟：chatgpt 建任务+读回；muse claim/ack；admin 只读查审计。确认审计 outbox 有对应 success 记录。
4. 撤销旧凭据（DELETE 带 reason），验证旧凭据 401、新凭据 200。
5. 台账更新：principal、credential_id、版本、到期日、下次提醒日。

## 紧急轮换（疑似泄露）
1. 立即 rotate（旧凭据同事务撤销，无重叠窗口），新原文入保险库。
2. 消费方切新凭据并冒烟（同上 3）。
3. 查审计：泄露窗口内 auth.rejected / 异常 action，确认无越权成功记录；有则升级事件处理。
4. 旧凭据验证 401；过期凭据应为 410 credential_expired（CC-01），撤销为 401，勿混淆。

## Principal 停用/撤销
- `PATCH /admin/v1/principals/{id}` 停用 / `POST .../revoke` 撤销（连带全部凭据撤销），均带 reason。
- 注意：owner 列现 nullable+FK SET NULL，删除 principal 会静默解绑任务——生产前定 RESTRICT 策略，
  在此之前只停用/撤销，不删行。

## 失败处置
- 503 audit_unavailable：审计落库失败，操作已回滚无副作用；先修 DB/outbox，再同参数重试，
  幂等键不变。禁止改走无审计路径。
- 410：凭据过期，走计划轮换；401：已撤销/无效，查台账是否已切流。
- break-glass：设计有、未实现，不得临时自创后门；admin 凭据丢失走 bootstrap 恢复流程另行审批。
