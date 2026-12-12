# VPS ChatGPT 复审自动通道修复（2026-12-12）

dispatch-gate PASS sha256:016f49c68580（父任务，MED split）；
诊断 gate 33bf2001da16 / 486ee73ea965，部署 gate fea2a7ddc323，
重置 gate e42e03bd4ab3，回读 gate d2caa8bc0519，入仓 gate d46a3a21c9e1。

## 根因（实测）
runner 配置 URL 为 https://chatgpt.com/c/<conv>，常驻页面实际 URL
带项目前缀 /g/g-p-.../c/<conv>。send_pointer 以字符串相等判同页，
每次派发都 goto() 整页重载上下文已满的重对话；旧逻辑单次
wait_for_selector(COMPOSER, attached, 30s) 在重载渲染期超时，
错误原文甚至显示 locator 已 resolved to visible 元素仍超时。
04:23–05:08 UTC 连续 15+ 指针同因 submission_unknown/needs_manual。
Pi 清单根因排序未命中此 URL 前缀问题，按实测修正。

## 修复 diff（4 文件）
- send_pointer.py：按 /c/<id> 会话 id 判同页跳过 goto；生成中先等
  停止标记消失（有界）；可见 composer 轮询等待 150s、中途重载
  一次；超时抛 ComposerNotReady（fill/Enter 前，证明未提交）。
- runner_state.py：mark_not_submitted_failed，ComposerNotReady 证明
  下 submission_started → failed/claimed_not_submitted/UI_TIMEOUT
  retryable，不再误判 SUBMISSION_UNKNOWN。
- runner_p2.py：捕获 ComposerNotReady，result=composer_not_ready。
- watcher_auto.py：composer_not_ready 分类 retryable/watcher 续驱，
  ui_may_have_started=False，上限由既有 attempts 机制管。
- unit：--runner-url 指向当前复审对话「复审并写回 (5)」
  （项目前缀完整 URL）。
部署哈希：send_pointer 0042d991…、runner_p2 2d3b5abb…、
runner_state 2e93cc81…、watcher_auto c3802e3f…（sha256 前 8）。
备份：/opt/chatgpt-runner/backups-runnerfix-20261212001040
（脚本+双状态库+unit），异常可回滚。

## 旧记录重置
按 REVIEWS/ 已有结论关闭 25 条 needs_manual（watcher done 62→87，
needs_manual 28→3；runner submission_unknown 27→3），审计
/opt/chatgpt-runner/runnerfix-reset-audit-20261212.json。
无结论且未确认发送的 3 条保留 needs_manual，不重发。

## 自动消费验证（真实指针，未双发）
xiaodou-transport-20261212 r2（567f034a）05:11:46Z 被 watcher
自动发现派发，runner 05:13:26Z 到 submitted 相位（composer 清空
确认），服务 chatgpt-watcher-auto/chatgpt-chrome 均 active。
此前同因失败的 r1 为 05:08:56Z submission_unknown，对照成立。
注：cue-waiting-recovery r2 指针 artifact_refs 含
source_snapshot/ 前缀不在 allowlist，watcher 校验拒绝未派发，
属指针本身问题，非通道问题。

状态仍 PARTIAL：通道修复待复审，不自宣 PASS；degraded 标志因
残余 needs_manual 仍在，待其结论回仓后清零。
