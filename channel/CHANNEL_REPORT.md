# 自研正式通道交付报告
基线/实现参照 SHA 5904983feaf2eff342416d2528defebb1c695eef（交付仓 HEAD，channel/ 为新增非生产实现）
- channel/protocol.py：schema 校验、审计哈希链、防重放 nonce+幂等、watcher scan_inbox 触发
- channel/tests/test_channel.py：6 passed，原始输出 evidence/channel_tests.txt
- channel/CHANNEL_PROTOCOL.md 协议规范
状态：非生产未改生产；CI BLOCKED、PG PARTIAL 不变；真实 ChatGPT 写仓已多轮实测，本轮为协议化实现待复审。

## Revision 2（CH-1..CH-4）
- CH-1：HMAC-SHA256 签名绑定 actor 与 per-actor key，未认证/错签/篡改拒绝；伪造 admin 测试。
- CH-2：BEGIN IMMEDIATE 原子追加，16 进程并发唯一连续链测试。
- CH-3：channel/watcher.py 可执行循环：inbox 目录→认证→派发 executor→result 写回 outbox，seen 持久化重启不重执行，checkpoint 落盘。如实：ChatGPT 侧仍靠仓写入+指针加速，非平台无人值守唤醒。
- CH-4：签名 checkpoint 锚点（独立 checkpoint key），重写整链被锚点检测测试。
- payload allowlist schema、类型校验、移除 __pycache__。
- 测试 11 passed，evidence/channel_rev2_tests.txt，manifest evidence/MANIFEST_CHANNEL_REV2.sha256。
状态：非生产；CI BLOCKED、PG PARTIAL 不变。
