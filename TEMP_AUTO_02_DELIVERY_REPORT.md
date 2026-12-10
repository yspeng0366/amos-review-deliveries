# TEMP-AUTO-02 交付报告
- VPS 非生产隔离目录 /opt/delivery-watcher（与生产 /opt/amos 分离，未改生产容器/DB/配置）
- VPS 无 git，watcher 改 GitHub 公共 API 版（watcher/watcher_vps.py），无 token 入仓/入日志
- cron 每分钟：* * * * * WATCHER_HOME=/opt/delivery-watcher python3 /opt/delivery-watcher/watcher.py >> watcher.log
- 实测：bootstrap baseline 2d9ba1d；手动二跑 no new delivery；cron 日志已出现分钟轮次 no new delivery
- 通知：GitHub Issue 需窄权限 token，未在 VPS 存 token 故 BLOCKED；当前通知为本地事件包+日志，及 Muse 本机 3 分钟自动轮询执行（用户 2026-12-11 授权自动读完执行）
- 回滚：crontab 删 delivery-watcher 行 + rm -rf /opt/delivery-watcher
- 状态 DETECTED_NOT_REVIEWED，不声称 ChatGPT 已通知/自动复审。暂停等复审。
