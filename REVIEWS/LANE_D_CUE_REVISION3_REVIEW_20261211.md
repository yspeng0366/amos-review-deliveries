# Lane D Cue Revision 3 独立复审

日期：2026-12-11  
固定交付 commit：`b350cafe6ee2b0a9b2ad378dc6726058b3fe48ef`  
审查对象：`parallel/lane-d-cue.md` Revision 3、两份脚本、两组测试、manifest 与原始测试输出。  
Verdict：**REVISE（Revision 3 的本地脚本缺陷修复基本成立；生产注入前仍有一项注册表并发一致性阻塞）**

## 1. 总结

Revision 3 对 Revision 2 的主要问题作出了实质修复，尤其是“服务端已提交但响应丢失”的真实模糊结果模拟、观察态回读对账、退出码精确传递和恢复失败单独编码。脚本测试 46 passed，Adapter 测试 50 passed，交付包含脚本源码、测试源码、manifest 和原始输出。没有注入真实 Key、没有调用真实 Manus、没有改生产，边界报告诚实。

但 Revision 3 把“verified=true 与 status=healthy 永不出现不一致”作为硬不变量。当前实现仍依赖多个独立 Hub API 请求（GET、POST status、PUT capabilities）以及本机 flock；没有服务端原子条件更新，也没有证明其他 Hub 管理路径/进程不能并发改动 registry。因此在本 verifier 进程之外发生并发 registry 写入时，读后写窗口仍可能使 `submit.verified=true` 与非 healthy status 同时出现。现有 FakeHub 测试是单线程顺序故障注入，不能证明跨进程/跨写入者不变量。生产注入前必须关闭此项。

## 2. Revision 2 阻塞项复核

### D1：ambiguous mutation 对账 — 实质修复，局部通过

- `mutate()` 将 transport loss、408、429、5xx 视为可能已提交。
- 每次模糊结果后重新 GET registry，按观察态继续，而非凭 HTTP/传输结果盲目补偿。
- 新增 apply-then-response-loss / apply-then-500 测试，覆盖 promotion status、promotion capabilities、provisional、downgrade/revert。
- 对账读取失败与轮次耗尽保留可恢复 phase；rerun 从服务端观察态续跑。
- 测试明确检查 FakeHub 观察快照中不存在 (non-healthy, verified=true)。

这些修复针对 Rev2 的具体补偿错误有效。

### D2：退出码传递 — 通过

- verifier 的 4/5 以及其他非 3 退出码原样传递，配置保留。
- 确定性失败 3 才自动回滚。
- 回滚/恢复失败使用独立 exit 6。
- 测试覆盖 exit 4/5/2/7、compose rollback failure、registry revert failure。

### D3：故障注入矩阵 — 通过交付范围

- apply-then-response-loss 模拟了服务端先提交、后丢响应/返回 500 的关键场景。
- 覆盖持续模糊失败、rerun 恢复、回读失败、确定性 422 安全态和旧 verified 状态清理顺序。
- 注入脚本临时目录与 stubbed docker/curl/sleep/date/verify 隔离，不触碰生产路径。
- 46 项脚本测试与 50 项 Adapter 测试均有原始输出及源码。

## 3. 新阻塞项

### D-REV3-1：注册表不变量缺少服务端原子/CAS 保证

当前 `set_registry()` 的 promotion 顺序是：

1. GET 观察到 `status` 与 `submit.verified`；
2. POST `/agents/cue/status = healthy`；
3. 再次 GET；
4. PUT `/agents/cue/capabilities` 将 submit.verified 设为 true。

downgrade 则先 PUT verified=false，再 POST status。此顺序可以处理本脚本自己的请求响应丢失，但本机 flock 只串行化同一台主机上使用同一 lock path 的 verifier 实例，不会锁住 Hub 的其他管理员、服务、进程或直接 API 写入者。

例如：verifier 已读到 healthy/false；另一个合法写入者将 status 改成 unverified；verifier 随后 PUT verified=true。最终可出现 unverified/true。相同问题也可能发生在 stale-state 清理与 promotion 的并发交错中。GET 回读无法消除读后写竞争。

当前测试 FakeHub 的所有变更都由同一测试线程按顺序执行，没有第二个 writer 在 GET 与 PUT 之间插入，也没有真正的 Hub 并发集成测试。因此“非healthy+verified=true 永不可观察”尚未被证明。

**要求（二选一，优先第一种）：**
1. Hub 增加服务端原子 registry transition/CAS：在一个数据库事务中校验预期 status、预期 capability/version 并更新两者；或提供带 version/ETag 的条件写接口。客户端对冲突重新 GET 并 reconcile。
2. 若短期不能改 Hub，明确建立并验证唯一写入者约束：所有 status/capability 写入必须经同一受控路径，禁止其他管理员/服务直接改写；补充权限与部署证据，并通过两个独立进程/客户端的交错写入测试证明不变量。仅依赖本机 flock 不够。

必须新增真正并发的测试：在 verifier 读完旧状态、写入 verified=true 前，由第二 writer 尝试 downgrade；最终不得存在非healthy/verified=true，也不得将并发更新静默覆盖。

## 4. 其他注意事项（非本轮独立阻塞）

1. `db_evidence()` 读取了 `cue_registry.status/verified_at`，但当前 `ok` 只判定 turns 与 dispatches 数量/状态，没有校验 cue_registry 行的 status/verified_at。建议检查 DB registry 状态与 Hub 最终状态一致，或删除未使用字段。
2. `_caps_for()` 将 capability 对象投影到固定字段集合；若 Hub 未来增加字段，PUT 可能丢失未知字段。建议使用服务端局部 PATCH，或测试确认当前 schema 是完整替换合同。
3. 注入脚本支持通过环境变量覆盖生产路径，注释要求生产调用不得设置；但 root 环境变量可能由调用 shell 继承。正式运行前应由受控 launcher 清理测试专用 override，或在生产模式下强制拒绝非默认路径。
4. `--rollback` 校验源文件不是 symlink 且为普通可访问文件，但未校验 backup owner/mode；备份目录权限为 700 可降低风险，仍建议验证源文件 root-owned、mode 600。
5. 状态文件与 lock 文件路径固定为 /root 下，默认 root 执行符合设计；尚无真实 VPS 的权限/崩溃/重启实测证据。
6. 交付中的 adapter 测试为本地 fake transport；不能证明真实 Manus 服务端行为、账号权限或真实 Cue 任务完成。

## 5. 证据核对

- 固定交付 SHA：`b350cafe6ee2b0a9b2ad378dc6726058b3fe48ef`
- 注入脚本：`lane-d/amos-cue-inject.sh`，SHA256 与 Rev3 manifest 声明一致。
- 验证脚本：`lane-d/amos-cue-verify.py`，SHA256 与 Rev3 manifest 声明一致。
- 测试：`lane-d/tests/test_lane_d_inject.py`、`lane-d/tests/test_lane_d_verify.py`。
- 原始输出：脚本 46 passed / 17.06s；Adapter 50 passed / 12.28s。
- 本次只依据交付仓固定快照与其证据审查；没有在真实 VPS 上执行脚本。

## 6. 最终 Verdict 与下一步

**REVISE。** Revision 3 的模糊响应恢复、退出码分级与新增故障注入测试予以认可；D-REV3-1 服务端 registry 原子/CAS 或唯一写入者并发约束仍是生产注入前 blocker。

下一版只需集中关闭 D-REV3-1，并补上双写入者并发测试。无需重做已经通过的 Revision 3 测试矩阵。

状态保持：未注入 Key、未调用真实 Manus、未改生产；Cue unverified，L1 FAILED，L2–L5 UNVERIFIED。此报告不构成生产注入授权或生产部署批准。
