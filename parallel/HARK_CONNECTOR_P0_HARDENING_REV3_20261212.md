# Hark 连接器 P0 加固 Rev3（2026-12-12，回应 r2 REVISE 5228a63）

纯离线假材料：未登录、未发真实消息、未录秘密、未接生产。不自宣 PASS。

## r2 唯一缺口：目录 fsync 事件顺序显式断言
test_claim_fsyncs_directory 补齐：
- fsync spy 在真实 os.fsync(dir_fd) 返回之后才记录独立
  dir_fsync_completed 事件，且事件绑定账本目录描述符身份
  （S_ISDIR 为真、dev/ino 与账本目录一致）。
- 显式断言事件下标顺序：
  dir_fsync_row_visible（独立连接查到已提交行）
  < dir_fsync_completed
  < claim_returned（claim() 返回 True 后记录）。
即证明目录 fsync 在 COMMIT 行可见之后完成、且在 claim()
返回 True 之前完成，不再是隐含顺序。

## 全套证据
transport 39 + secret-file 16 + P0 11 = 66 passed，三个
exit 均为 0，原始输出 evidence/hark_p0_hardening_rev3_tests.txt。
manifest 与 hashcheck 入仓，gate 输入与原始输出入仓。

申请复审 Rev3 断言补齐；PASS 不授权真实执行或生产接线。
