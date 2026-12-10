# P0-C Scheme Revision 4 独立复审报告

- 日期：2026-12-11
- 审查对象：`yspeng0366/amos-review-deliveries`
- 固定交付 commit：`fc0d97836f7c01e0f53c3e8613f2b4d01d8301e4`
- 文件：`P0C_SCHEME.md`
- 文件 blob：`a9719ba9f2c60903cdd1da832888bc047dc392c2`
- 前序复审：Revision 3 commit `6804e27`；报告 `REVIEWS/P0C_SCHEME_REVISION3_REVIEW_20261211.md`

## Verdict

**NEEDS REVISION — Revision 4 已正确消除长轮询 advisory-lock 命名空间别名与 principal hash 碰撞风险；但可配置全局上限 G 在多实例滚动升级/配置变更期间没有一致性约束，无法保证全局硬上限。P0-C1/C2 实施仍 NOT AUTHORIZED。**

本报告仅针对固定 commit `fc0d97836f7c01e0f53c3e8613f2b4d01d8301e4`，不审查 master 后续漂移。

## 1. Revision 3 阻塞 R3-1：接受，已关闭

Revision 4 §4.7、§5.8 将长轮询槽位改为 PostgreSQL `long_poll_slots` 表：
- global 槽以 `scope='global'` + `slot` 部分唯一索引隔离；
- principal 槽以 `scope='principal'` + 真实 `principal_id` + `slot` 部分唯一索引隔离；
- CHECK 约束区分 global/principal 行及各自槽位范围；
- 获取 global 与 principal 双槽在同一短事务完成，任一层失败则整体回滚，避免半占；
- 不再对 principal_id 做 hash，长轮询不再使用 advisory lock；
- holder_id 条件删除、expires_at 崩溃回收及续期丢槽停止等待均有定义；
- §6.20/§6.21 增加双层隔离、跨 principal、公平性边界、回收与误删保护的 PostgreSQL 测试计划。

因此，Revision 3 报告中的 global/principal 锁 key 别名和 principal hash 碰撞问题在结构上已消除。R3-1 接受。

## 2. 新阻塞 R4-1：G 配置变更/混合版本期间，全局槽表不能保证当前 G 硬上限

位置：§5.8 全局槽分配；§4.7 `long_poll_slots` schema。

当前设计允许 `LONG_POLL_GLOBAL_MAX=G` 在 1..64 之间配置，各进程按本地 G 尝试插入 global slot `0..G-1`。表的唯一索引只保证每个 slot 唯一，并不保存或强制一个跨进程一致的 active G。

反例：旧实例以 G=16 运行并持有 global slot 4..15；滚动升级时新实例以 G=4 启动并持有 slot 0..3。新旧实例共用同一张表，但各自按不同 G 取槽，活跃长轮询可能达到 16，而新配置声明的全局硬上限是 4。类似问题也会发生在配置热变更或多个实例环境变量不一致时。当前启动校验只检查单实例 pool 预算，不校验全体实例使用同一个 G。

**必须修正：**
1. 明确 G 是集群级一致配置，而非仅进程本地配置；所有实例必须使用同一个值。
2. 定义配置变更/滚动升级协议，确保旧、新 G 不同时对同一槽位表生效。可采用数据库持久化的 active G/config epoch 并在启动时校验；或要求先停止/排空全部长轮询、完成实例切换后再切 G，并用可验证的启动/部署门禁保证该顺序。仅写“运维需保持一致”不足以证明硬上限。
3. 补充 PG 多进程测试：人为启动两个使用不同 G 的实例，系统必须拒绝第二种配置或通过 epoch/排空协议阻止混合容量；验证任何时刻活跃数不超过当前生效 G。
4. §4.7 schema、§5.8 获取协议、§6.20/§6.21 测试和 §11 对照表同步更新。

该问题影响 Revision 3 已接受的“全局硬上限”保证，属于设计正确性阻塞。

## 3. 其余复核

- Revision 2 两项阻塞仍保持关闭：连接池总预算设计、release 重放返回任务现状。
- D1–D5 与 A–G 的既有裁定在本版中继续保留；未发现本轮文本引入的明显回退。
- `long_poll_slots` 的双层槽位事务方案方向正确；本轮不要求回退到 advisory lock，也不要求更换为 Redis。
- §6 所列仍是测试计划，不是测试结果；CI BLOCKED、PG PARTIAL 标注应继续保留。

## 4. 授权边界

**当前仍只有 P0-C 方案设计授权。**

在新固定 SHA 复审明确 PASS 前，不得实现 P0-C1/P0-C2，不得执行 migration 007，不得升级任何数据库（包括非生产库），不得部署 scanner 或修改生产 VPS/DB/Redis/容器；R11、M2-1B、P0-D/E/F 和 Provider onboarding 仍不启动。

## 5. 下一步

请提交 Revision 5，仅补齐 R4-1 的集群级 G 一致性、配置变更/滚动升级协议及多进程测试；其余已接受设计保持不变。固定 SHA 后暂停，等待独立复审。