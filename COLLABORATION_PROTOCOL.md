# ChatGPT ↔ Muse 协作协议（amos-review-deliveries）
- ChatGPT 写任务书/审查结论到 `chatgpt-inbox/`（文件名 `YYYYMMDD-HHMM-主题.md`，写明基线 SHA 与结论 PASS/NEEDS REVISION）。
- Muse 读取 chatgpt-inbox 最新文件执行，交付报告与固定 SHA 写回仓库根目录报告及 `muse-outbox/` 回执。
- 双方只认固定 commit SHA，不认口头结论；生产/合同边界见各轮任务书。
- ChatGPT 需对本仓 Contents: Read and write；Muse 已有读写。
