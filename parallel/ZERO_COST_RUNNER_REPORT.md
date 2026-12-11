# 零费用车道 B — P0 云电脑常驻执行器盘点与 watcher 修整

日期：2026-12-11（Asia/Shanghai）
任务书：`REVIEWS/ZERO_COST_FORMAL_CHANNEL_TASKBOOK_20261211.md` 第 4 节
「P0 云电脑常驻执行器」+「P0 最小闭环联调」
状态：**PARTIAL / 非生产未改生产**。盘点与可补缺口已落地并隔离测试；
无人值守 E2E **未验收**（见第 4 节分段结论），不冒充 E2E PASS。
边界：未改生产、未注入密钥、未付费、未读取/导出 cookie/token/密码/
local storage、未保存任何会话材料。基线 HEAD（开工时）：
`78f4b3c647142db9c82b7a1cd6057a6d926dd623`。

## 1. 现有 runner 盘点（现状与缺口）

证据来源分三类，逐项标注：[仓内] 交付仓代码实读；[本地副本] 本机
`~/workspace/chatgpt-runner-probe/` 的 probe/启动脚本/systemd unit 副本；
[父级事实] 父代理提供的背景事实，本车道未亲验（无浏览器通道）。

| 面 | 现状 | 缺口 |
|---|---|---|
| 进程守护 | Chrome 常驻 unit `Restart=always, RestartSec=10`，独立 profile 目录，CDP 只绑 127.0.0.1:9222 [本地副本]；VNC unit 按需启动、当前 inactive（水位文件 2026-12-11 15:31 CST 核查：chrome active / vnc inactive） | watcher 本体无 systemd unit 入仓；指针发送脚本不在交付仓、无版本化副本 [仓内查无] |
| 心跳/探针 | probe 每 5 分钟（systemd timer）三查：进程→CDP→DOM 登录标记，状态落 `status.json`，变化写 `alerts.log` [本地副本]；水位 15:31 CST 为 `logged_in` | 状态只有 `logged_in/logged_out/dead/unknown`，无任务书要求的 `online/idle/busy/login_required/degraded/offline`；`status.json` 非原子写，读者可能读到撕裂文件；探针自身死亡时旧状态不降级，会假装健康 |
| 状态文件 | probe `status.json`（ts/state/detail/since）；交付侧分钟级 watcher 水位文件（本机 goal hidden_files，15:37 CST 仍在逐分钟落盘） | 无统一心跳文件格式；无 current_task 字段 |
| 去重 | `watcher/watcher_vps.py`：SQLite `events(repo,sha)` 主键去重 + 未完成先重试 [仓内]；`channel/watcher.py`：(name,content_hash) claim/lease/fencing，崩溃窗口 exactly-once 合同 [仓内] | **指针发送层无持久去重**：同一 task 指针重放是否会二次提交 UI，无账本可查；去重键未按任务书 `(task_id, delivery_sha, review_round)` |
| 运行锁 | `watcher_vps.py` 有非阻塞 flock（第二实例跳过）[仓内] | 锁只在旧交付 watcher，UI 提交路径无单任务串行锁入仓证据 |
| 超时 | probe CDP 5s、GitHub API 20s [仓内/本地副本]；channel executor 子进程 60s [仓内] | UI 提交/等响应超时未入仓、未定义错误分类 |
| 崩溃恢复 | systemd 拉起 Chrome、profile 持久故登录态重启不丢 [本地副本]；watcher_vps 重启先重试 pending/failed、游标不丢 [仓内]；channel watcher lease 过期接管+fencing [仓内] | **整机/watcher 重启后恢复未做真实演练**；claim 后崩溃的指针层接管无实现 |
| 登录态 | 常驻浏览器已登录、探针报 `logged_in`、对话接续到（18）、指针脚本多轮实测 [父级事实] | 本车道未亲验 UI；登录失效时无 `login_required` 心跳对外 |

## 2. 本轮补齐（隔离实现，未部署到云电脑）

新增 `watcher/runner_state.py`（纯本地状态层，不碰浏览器/会话材料）：

1. **心跳状态机** `heartbeat_state()`：probe 粗状态 →
   `idle/busy`（logged_in，online 的细化，`is_online()` 判活）、
   `login_required`（logged_out）、`offline`（dead）、
   `degraded`（unknown 或探针数据过期 >900s——探针死了不许假装 idle）。
   `write_heartbeat()` 原子写（tmp+os.replace），含 current_task。
2. **已处理 task 去重持久账本** `TaskLedger`（SQLite WAL）：
   主键 `(task_id, delivery_sha, review_round)`；`claim→done/failed`；
   done 后重放永不二次 claim；同 task 新 round/新 SHA 视为新版本；
   failed 可重试。
3. **单任务串行锁** `SerialLock`：非阻塞 flock，第二实例拒绝运行；
   持有者进程死亡由 OS 自动释放，不会锁死。
4. **崩溃恢复语义**：claim 带 lease，过期可接管且 fencing+1，
   旧持有者迟到 finish 被拒（防重复副作用的指针层防线）。

未补（需部署/亲验，超出本车道隔离范围，如实留缺口）：把 runner_state
接进云电脑上的 probe/指针脚本并部署、指针发送脚本入仓版本化、
UI 超时与错误分类、真实重启演练。

## 3. 隔离测试

`watcher/tests/test_runner_state.py`，11 项全过（unittest，本环境无
pytest；原始输出 `evidence/zero_cost_runner_tests.txt`，EXIT=0）：
心跳映射/过期降级/原子写/非法状态拒绝、串行锁互斥、**持有者进程
os._exit 死亡后锁释放（重启恢复模拟）**、done 重放不重 claim、
活 claim 挡第二 runner、**lease 过期接管+fencing 拒旧 finish
（崩溃恢复模拟）**、failed 可重试、账本跨进程对象重启仍去重。

## 4. 最小闭环三段证据（今天真实轮次，分段结论）

### 4.1 静态链路（仓 → 检出）：已真实运行
分钟级 watcher 今日持续落盘，15:37 CST 一轮以 `git ls-remote` 核查
远端 HEAD=`78f4b3c647142db9c82b7a1cd6057a6d926dd623` 与水位一致、
无新任务书时不重复触发。交付提交被逐轮检出并进入复审（见 4.3 配对）。

### 4.2 UI 链路（指针 → ChatGPT 会话）：有真实轮次，本车道未亲验
[父级事实] 常驻浏览器已登录、探针每 5 分钟报 `logged_in`（水位文件
15:31 CST 核查 state=logged_in 与之相符）、指针发送脚本已多轮实测、
对话接续到（18）。本车道无浏览器通道，未独立复验 UI 提交与响应捕获；
唯一 run_id 的 WAKE_TEST 固定格式响应捕获**未做**，不宣称。

### 4.3 回写链路（verdict → 仓 → 消费）：已真实闭环多轮
交付 SHA → 复审回写 SHA（git log 实读，CST）：
- `87873ada98d065ddac914bdc442832e1e88eeca4` 14:09 →
  `95c77e7195fb4af773bf08bb5e092ea49c49b2a5` 15:05（Cue readiness PASS 限定范围）
- `1669eaad8d7a96ea369dd71280320b54b11ed8c8` 14:45 →
  `985088689e2e78327db6f2483d293a1ecfd3ec2a` 15:07（全量回归 Rev2 复审）
- `23f930bfb79d943f59264de5ae69314b8ad381eb` 15:25 →
  `ac3da9e09e27753b30178556458ec281068e519c` 15:27（全量回归 Rev3 复审，2 分钟回写）
分钟级 watcher 随即检出回写并更新水位（15:37 一轮已含 15:34 任务书提交）。

### 4.4 分段结论（不冒充无人值守 E2E）
- 静态检出：PASS（真实运行证据）。
- UI 提交：PARTIAL——真实轮次存在但靠现有指针脚本+已登录会话，
  本车道未亲验、无 WAKE_TEST 捕获证据、指针层去重账本本轮才补且未部署，
  「同一 SHA 不重复发送」在部署前靠人工/水位纪律，非机制保证。
- 回写消费：PASS（多轮固定 SHA 配对可查）。
- 重启/断网恢复：**未真实测试**；仅隔离模拟（锁死亡释放、lease
  接管、账本跨重启去重，见第 3 节）。真实演练待部署轮次做。
- 总结：路线分段建设中，E2E 未验收，与任务书第 7 节口径一致。

## 5. 交付物

- `parallel/ZERO_COST_RUNNER_REPORT.md`（本报告）
- `watcher/runner_state.py`、`watcher/tests/test_runner_state.py`
- `evidence/zero_cost_runner_tests.txt`、
  `evidence/MANIFEST_ZERO_COST_RUNNER.sha256`
