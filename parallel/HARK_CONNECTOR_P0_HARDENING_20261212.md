# Hark 连接器 P0 离线加固（2026-12-12）

用户 13:01 同意继续处理交付仓内容后执行。基线 Rev5 949eabc
transport/secret-file 组件，缺口清单为女娲 P0 八项。假材料，
未登录、未发真实消息、未录入秘密、未接生产。结论待复审，
不自宣 PASS。

## 逐项判定与处置

1. 账本提交后发送前被杀：既有语义已覆盖——状态
   recorded_before_dispatch 非 sent，重启同 key 返回显式
   unknown/duplicate_suppressed，零重发。补崩溃模拟测试。
   残余：无法区分未发与已发，只能人工对账，不自动重发。
2. 发送后落账前被杀：同上，账本无结果行概念，重启 unknown
   零重发。补同一测试。
3. fsync 顺序：synchronous=FULL 已有；真缺口为新建账本文件
   目录项未 fsync。已修：commit 后 fsync 目录 fd，失败
   fail-closed；synchronous 读回校验 =2。补 fsync 测试。
4. 并发同 key/BUSY：BEGIN IMMEDIATE+busy_timeout 已有；
   补 16 线程恰一赢家、锁超时 fail-closed 测试。并发新建
   账本的瞬时零字节竞态已修为有界重试后 fail-closed。
5. 账本篡改：schema/DDL/冲突策略/行校验已有；补 typeof
   逐列校验与状态篡改、blob 类型负测。残余：整行删除
   不可检测，需外部锚点，未冒充解决。
6. 损坏静默重建：真缺口——预置零字节文件被当空库初始化。
   已修：预置零字节拒绝且文件不动；垃圾内容拒绝。补负测。
7. 落账失败 fail-open：既有 claim 异常零 POST；补不可写
   账本负测。
8. 挂起/时钟跳变：真缺口——仅单调时钟。已修双时钟：
   单调与墙钟任一超限即过期，健康窗口同理；墙钟前跳
   fail-closed 判 unknown 不延长。补三项跳变测试。

## 测试

evidence/test_hark_stageB_p0_hardening.py 新增 10 项；
全量回归 transport 39 + secret-file 16 + P0 10 = 65/65，
原始输出 evidence/hark_p0_hardening_tests.txt，exit=0。
