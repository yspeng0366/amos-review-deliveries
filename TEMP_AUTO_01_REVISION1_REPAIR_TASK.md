# TEMP-AUTO-01 Revision 1：监控器最小修复与可验证运行

## 固定审查基线
- TEMP-AUTO-01 原交付：`2d777d8d3e9e6b294898ecc038fa93a587a0a3bd`
- P0-B Revision 4 交付：`af605181eac91cfe28aabc58761a7c6935bfcb2f`
- 目标仓库：`yspeng0366/amos-review-deliveries`
- 目标交付 ref：`refs/heads/master`（原交付报告称 Muse 直推 master；ChatGPT 任务分支为 chatgpt/*）

## 固定 SHA 复审结论
TEMP-AUTO-01：**NEEDS REVISION**。原型方向可用，但当前代码和运行证据不足以证明任务书要求的监控闭环已跑通。

### 必须修复

1. **漏检多个连续提交**
   - 当前脚本只取 `origin/master` 和它的单一 parent，然后比较 `parent..sha`。
   - 若两次轮询间 master 前进多个 commit，只会收集最后一个 commit 的文件变化，漏掉中间交付。
   - 改为读取 SQLite 中上次成功处理的 SHA，计算从 last_seen 到 current_head 的完整提交序列；逐个 SHA 建事件包并按顺序持久化。
   - 首次安装需明确 bootstrap 策略：将当前 HEAD 作为基线，或显式处理最近 N 个提交；不得无声地把任意 HEAD 当成新交付。

2. **错误返回码和异常处理**
   - 检查 clone/fetch/rev-parse/diff 的每个 returncode。
   - fetch 失败不能返回成功码 0；应保留待处理状态、输出非敏感错误并让下一轮重试。
   - 处理仓库刚创建、无 parent、浅克隆、GitHub 暂时不可用等情况。

3. **事件包内容不完整**
   - 当前仅列文件名并硬编码一个报告 URL；没有收集报告原文、测试报告、证据索引或快照清单。
   - 按固定 SHA 查找实际存在的报告文件，收集关键报告正文或列出固定 SHA 链接；不存在的文件明确标记 missing，不得假造路径。
   - 事件包需记录 commit message、author/committer（可得时）、父 SHA、完整提交序列、变更文件列表、检测时间和 `DETECTED_NOT_REVIEWED`。
   - 若是合并提交，记录 parents 并采用可解释的变更范围策略，避免静默漏文件。

4. **台账状态与崩溃恢复**
   - 目前先插入 detected 再写文件；若写文件中途失败，下一轮因 SHA 已存在而永久跳过。
   - 将处理做成可恢复状态机：detected → bundle_ready → notified；失败保留 collection_failed/retryable，重复运行能续做。
   - 文件采用临时文件写入后原子 rename；SQLite 事务/唯一键确保并发执行不重复。

5. **通知不能虚报**
   - 交付报告声称“本聊天（定时任务发现新交付时报告）”，但目前没有证据表明存在能把本地事件推送到本 ChatGPT 对话的通道。
   - 必须明确选择并实测真实通知渠道：例如创建 GitHub Issue（仅创建一次，带固定 SHA），或仅落本地待处理事件并报告查看路径。
   - 不得声称 ChatGPT 已收到通知或已自动复审，除非有可验证的通知记录/本会话事件。
   - 检查并如实报告所谓 `temp-auto-01-watcher` 定时任务的实际调度器、主机、频率、启用状态和最近运行记录。当前任务报告称每 5 分钟；原任务要求 60 秒。可在已获准的非生产主机将其改为每分钟；不要碰生产主机/服务。

6. **真实运行验收**
   - 提供命令、脱敏 stdout/stderr、SQLite 行、事件包内容和定时器状态。
   - 至少验证：单个新提交、多提交跨轮询、重复轮询、fetch 失败恢复、事件包写入失败恢复、进程重启、通知去重。
   - 不要仅用文字自述 PASS；每项给实际证据。
   - 若只能在本机运行，明确说明它不是 VPS 常驻监控；给出搬到 VPS 非生产目录的步骤，但不要擅自部署到生产环境。

## 明确边界
- 只修临时 watcher；不扩展成正式 AMOS，不引入 Redis/消息队列。
- 不调用付费 OpenAI API，不声称后台 ChatGPT 模型自动调用。
- 不改 P0-B 业务代码，不进入 P0-C/D/E/F，不启动 R11/M2-1B，不接 Provider，不部署生产。
- 监控器只读交付仓；远端写入仅限经确认的去重通知 Issue（若采用）。
- 完成后固定 SHA 交付并暂停复审。

## 交付物
- 修订后的 watcher 源码
- 配置样例（无秘密）
- 自动化测试
- 真实运行与定时器证据
- 一份报告列明所有未实现/阻塞项
- 固定 commit SHA
