# TEMP-AUTO-01 交付报告
- 真实交付 ref：refs/heads/master（Muse 交付直推 master；ChatGPT 任务书走 chatgpt/* 分支，监控器忽略）
- 部署位置：本机非生产 ~/workspace/delivery-watcher/（未动 VPS 生产 /opt/amos；脚本可整体搬到 VPS 非生产目录）
- 通知渠道：本聊天（定时任务发现新交付时报告）+ 本地事件包 bundles/<sha>.md；未用 GitHub Issue 避免自触发
- 实现：watcher.py 每轮 fetch master、固定 SHA、SQLite 台账 (repo,sha) 唯一去重、事件包含 delivery/parent/detected/ref/文件清单/DETECTED_NOT_REVIEWED
- 实测：首跑发现 af60518（31 文件）生成事件包；二跑去重 no new delivery。网络失败下轮重试不丢事件（台账持久化）。
- 安装/停止/卸载：python3 watcher.py 单次运行；定时任务 temp-auto-01-watcher 每 5 分钟；卸载删 ~/workspace/delivery-watcher 与定时任务即可，临时组件。
- 状态：DETECTED_NOT_REVIEWED，不代表验收通过。暂停等固定 SHA 复审。
