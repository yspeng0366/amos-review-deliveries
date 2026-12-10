# Transfer 安全
目标须 active chatgpt（ADMIN 422）；owner+清 lease/execution+fencing+1+状态回 queued+事件+审计同事务；幂等冲突 409 拒绝；reason 入审计。测试：转交后旧 lease 404、旧 owner 404、新 owner 200、fencing 5→6。PG NOT RUN。
