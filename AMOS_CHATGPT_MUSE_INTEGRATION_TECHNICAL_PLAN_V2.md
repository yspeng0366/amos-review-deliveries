# V2
源码对应: src/ 为 I-FIX1 快照, 与 VPS /opt/amos 逐文件一致(12-10实查); 缺失模块已补 auth/db/schemas/tasks/task_state
身份: ChatGPT service identity 独立 token, scopes tasks:create/read-own/artifacts:read-own, 所有权服务端绑定, 轮换撤销审计
交接: Hub 任务队列 -> Muse 轮询领取 -> 执行 -> 回传 result/artifact -> ChatGPT 轮询下载; 幂等键/超时/重试/取消
网络: HTTPS MCP Gateway vs Secure Tunnel, Gateway 不暴露 ADMIN, 不开放 127.0.0.1:8080; ChatGPT 套餐权限 BLOCKED 未确认
验收: 正常往返/重复/超时/越权任务/越权Artifact/撤销后失败
