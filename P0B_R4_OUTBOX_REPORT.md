# R4-2 Outbox
指纹含 principal/type/action/resource/outcome/failure_reason/reason/correlation/execution/语义 payload，排除 attempts/retry/delivered/worker；规范化 JSON SHA256；同 key 异 reason 冲突实测 pending attempts=1 不误标 delivered。健康指标 DB 派生。崩溃恢复 PG 未全覆盖 PARTIAL。
