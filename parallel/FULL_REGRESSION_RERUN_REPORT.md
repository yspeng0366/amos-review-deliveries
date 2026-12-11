# 全套回归当前版复跑报告（非生产隔离）

状态：PARTIAL（438 passed / 1 failed / 1 skipped，失败项隔离单跑 PASS，判为并发负载下 flaky；项目整体仍 PARTIAL，未改生产、未注入密钥、未部署）。

## 基线与版本
- 实现 SHA：617368a0d5fc0a0d89f5b97800ab65ddb3fc5031（隔离 worktree，detached）
- 基线：CI 437 passed / 1 skipped（实现 733effe，run 48720321263）；617368a 新增集成链 2 项，故 collect 应为 440，实测 collect 440，一致。
- 平台连通车道新提交 7bfcdce 在本轮全套跑完后落地：其新测试 tests/test_platform_connectivity.py 单独实测 1 passed（evidence/platform_connectivity_test_rerun.txt）；7bfcdce 全套未重跑，如实标注（改动为工具描述/注解+instructions）。

## 环境与命令
- Python 3.12.3，pytest -v 全套（CI 口径 uv run pytest -q，本地 -v 留逐项）
- 隔离 PG 16.2（127.0.0.1:54334），AMOS_PG_TEST_ALLOW_RESET=YES，AMOS_ALLOW_DESTRUCTIVE_TEST_DB=1；REDIS_URL 未设（本地无 redis，与 CI 差异如实标注，相关测试未因此失败）
- worktree 在 workspace 文件系统（首跑在 /tmp tmpfs 512M，同一失败项 storage_unavailable，证据 evidence/full_regression_rerun_run1_tmpfs.txt）

## 实测
- 全套：440 collect，438 passed, 1 failed, 1 skipped, EXIT=1（386.37s）。原始输出 evidence/full_regression_rerun.txt（含 collect 清单与逐项结果）。
- 失败项：tests/test_p0c2_rev2.py::test_http_memory_bound_50mb_and_concurrent。两跑失败点不同（首跑 text 上传 503 storage_unavailable；二跑并发 4 上传其一 500），同机多车道并行负载下出现。
- 隔离单跑该项：1 passed, EXIT=0（20.61s，evidence/full_regression_memory_bound_single.txt）。判 flaky（并发/资源敏感），非确定性回归；不掩盖：全套 EXIT=1 如实记录。
- 平台连通新测试（7bfcdce）：1 passed, EXIT=0。

## 结论
- 无确定性回归：438/440 通过，唯一失败隔离复跑通过，失败形态两跑不一致。
- 整体仍 PARTIAL：真实 ChatGPT 平台连通、Cue 闭环等 BLOCKED 项不变；非生产，未改生产、未注入密钥。
