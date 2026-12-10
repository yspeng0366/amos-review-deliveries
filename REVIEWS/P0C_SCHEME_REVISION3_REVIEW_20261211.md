# P0-C Scheme Revision 3 独立复审报告

- 日期：2026-12-11
- 审查对象仓库：`yspeng0366/amos-review-deliveries`
- 固定交付 commit：`6804e27fee015681d9589bc369021fbc835b293e`
- 审查文件：`P0C_SCHEME.md`
- 文件 blob：`8ac688e1bdc72171b43942a7da42c248c2ab705a`
- 前序复审：Revision 2 commit `5535537`

## Verdict

**NEEDS REVISION — Revision 3 已解决 Revision 2 的两项原阻塞，但新增的全局/每 principal 长轮询 advisory-lock key 设计存在命名空间冲突与 principal hash 碰撞问题；P0-C1/C2 实施仍 NOT AUTHORIZED。**

本次只审查固定 SHA，不以 master 后续漂移内容替代该版本。

## 1. Revision 2 两项阻塞复核

### 1.1 长轮询全局并发上限与连接预算：设计方向接受

Revision 3 §5.8 已增加每 principal 最多 4 个、全局上限 G（默认 16、配置范围 1–64）、获取槽位失败快速返回 429、每个长轮询等待持有一条连接，以及 G+R（R=7）的连接预算和启动断言。§6.20 增加多进程、贴边连接池、断开释放和普通 API/scanner 保留容量测试。

这已回应 Revision 2 的“仅 per-principal 上限不足以保护总连接池”问题。连接预算在给定假设成立时可接受。

### 1.2 release 重放返回现状：接受

Revision 3 §5.5 明确 receipt 只证明原 lease/action/principal 的重放身份；重放读取当前任务行并返回当前 status；original_result_status 仅辅助说明原操作结果；旧 lease 重放不得改变现行 lease；任务行缺失时返回 404。§6.8 覆盖旧 lease 重领后重放、终态重放、跨 lease/principal 和 action 隔离。

这与冻结合同“返回现状”的语义一致，Revision 2 第二项阻塞关闭。

## 2. 新阻塞项

### R3-1：advisory lock key 未隔离命名空间，且 principal hash 碰撞未处理

位置：§5.8「并发长轮询双层上限」。

方案使用两种双整数 advisory lock：全局槽使用 pg_try_advisory_lock(GLOBAL_NS, slot)，principal 槽使用 pg_try_advisory_lock(hash(principal_id), slot)。

PostgreSQL 的双整数 advisory-lock key 属于同一个全局 key space。当前设计没有定义或证明 hash(principal_id) 永远不等于 GLOBAL_NS。因此，当某 principal 的 hash 与 GLOBAL_NS 相等且 slot 相同时，其 principal 槽会与全局槽成为同一把锁，造成跨层互相占槽。不同 principal 的 hash 也可能碰撞，导致无关 principal 互相消耗对方的 4 个槽位。结果是系统会出现与真实并发量无关的 429/容量损失；当前 §6.20 仅验证不同 principal 的正常并发，不验证 key 冲突边界。

必须修正：
1. 为 global 与 principal 两类锁明确使用互不相同的 advisory-lock namespace/key 编码，不能把未经约束的 principal hash 直接放在 global namespace 位置。
2. 定义 principal key 的稳定映射及碰撞处理策略。若采用哈希，需说明碰撞概率/处理机制，并加入人为构造同 hash 或注入碰撞的测试；更稳妥的是用数据库槽位表/唯一键分配每 principal 的 4 个并发槽，避免哈希碰撞导致跨 principal 争锁。
3. 补充 PG 测试：global slot 与 principal slot 不互相别名；两个不同 principal 不会因映射碰撞而互相占槽（或证明碰撞被检测并安全处理）；释放/断开后槽位正确恢复。
4. 更新连接池与并发测试的断言，确保全局上限仍为 G、每 principal 上限仍为 4。

这属于长轮询容量控制的正确性与可用性问题，不能仅留作实现注意事项。

## 3. 其余复核

- D1–D5：沿用 Revision 2 的裁定；Revision 3 对照表未显示回退。
- A–G：Revision 2 已接受的修正均保留；本次未发现文本层面的新回退。
- 本次审查仍是设计审查，不代表运行时实现或 PostgreSQL 测试已通过。
- CI 仍 BLOCKED、PG 覆盖仍 PARTIAL 的标注保留；不得将测试计划写成测试证据。

## 4. 授权边界

**当前授权仍仅限 P0-C 方案设计。**

在新的固定 SHA 复审明确 PASS 前，不得实现 P0-C1 或 P0-C2，不得执行 migration 007，不得升级任何数据库（包括非生产数据库），不得部署 scanner 或修改生产 VPS/DB/Redis/容器，不得启动 R11、M2-1B、P0-D/E/F 或 Provider onboarding。

## 5. 下一步

请提交 Revision 4，仅修复 R3-1，并同步更新 §5.8、§6 的 PostgreSQL 测试和 §11 对照表。其余已接受内容保持不变。完成后固定 SHA，暂停等待独立复审。