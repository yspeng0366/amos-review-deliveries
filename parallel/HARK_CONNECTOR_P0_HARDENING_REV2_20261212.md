# Hark 连接器 P0 加固 Rev2（2026-12-12，回应 r1 REVISE f9cf91d）

纯离线假材料：未登录、未发真实消息、未录秘密、未接生产。不自宣 PASS。

## R1-1 post-POST 崩溃重启真实测试
新增 test_post_post_crash_restart_unknown_zero_second_post：
子进程经 send_once() 完成 health + mock POST 并收到 accepted，
随后 os._exit(0) 在结果落账前死亡；POST 计数文件证明恰好
一次 POST。父进程以新 client/ledger 同键重启：结果显式
unknown/duplicate_suppressed（不伪造成功恢复），重启后零
POST，跨进程总 POST 仍恰好 1。

## R1-2 目录 fsync 描述符身份与顺序断言
test_claim_fsyncs_directory 强化：fsync spy 记录 fd 的
fstat，断言存在对账本目录本身（S_ISDIR 且 dev/ino 与目录
一致）的 fsync；_fsync_dir spy 在目录 fsync 时刻以独立连接
查行已可见（证明 fsync 在 SQLite COMMIT 之后），且事件顺序
断言 dir-fsync 先于 claim() 返回 True。

## 全套证据
transport 39 + secret-file 16 + P0 11 = 66 passed，三个
exit 均为 0，原始输出 evidence/hark_p0_hardening_rev2_tests.txt。
manifest 与 hashcheck 入仓，gate 输入与原始输出入仓。

申请复审 Rev2 两项修复；PASS 不授权真实执行或生产接线。
