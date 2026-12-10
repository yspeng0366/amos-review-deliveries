# R5 Transfer
with_for_update 行锁、目标 active chatgpt、清 lease/execution、fencing+1、事件+审计同事务、幂等冲突 409 回滚。PG 实测 transfer+fencing 旧 lease 404。双 ADMIN 并发转交未测 PARTIAL。
