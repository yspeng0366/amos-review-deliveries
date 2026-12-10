# AMOS V3 证据索引

前置审查提交：`8af3caad077731900e879d634f0bd7d0d903a504`。本交付全部文件在同一 commit，固定链接以交付报告中的 commit SHA 为准（raw.githubusercontent.com/yspeng0366/amos-review-deliveries/<SHA>/<path>）。

| 文件 | 用途 | 字节 | SHA256 |
|---|---|---:|---|
| `AMOS_CHATGPT_MUSE_INTEGRATION_TECHNICAL_PLAN_V3.md` | 见交付报告 | 63763 | `a672910a74c54bf7dd90f9760f743ad4cc56025111973c73824c5c625514bedb` |
| `AMOS_CHATGPT_MUSE_SOURCE_EVIDENCE_V3.md` | 见交付报告 | 40189 | `4458de88051ef5d6d2a0fa79fe730d4db1f9ffb095e1ccee439f6dd3253ca7d6` |
| `AMOS_CHATGPT_MUSE_PERMISSION_MATRIX_V3.md` | 见交付报告 | 19927 | `d204f16397f661b77a17a95c780d550fdb95de2c547481f458af871e81af5098` |
| `AMOS_CHATGPT_MUSE_TASK_STATE_MACHINE_V3.md` | 见交付报告 | 22791 | `1dc72a05bbc4b8098e1275b51e6659bbf4b24bf9d2f0c3755094259710b18613` |
| `AMOS_CHATGPT_MUSE_ACCEPTANCE_TEST_PLAN_V3.md` | 见交付报告 | 23886 | `98a6f75e81405543ef0f1ec241414d4626a0e4cc4f71b17fcad2350fb7f6e38b` |
| `AMOS_CHATGPT_MUSE_SECURITY_TEST_PLAN_V3.md` | 见交付报告 | 20876 | `928e49e0a25ab7879605daa249fb3fbd1962e24cd3077e90d5c6a71fa92476c5` |
| `schemas/chatgpt-api-v1.json` | 见交付报告 | 14979 | `b920955159bb074fc55f8c00ee8c80843182ccb65decc43a0a2f65f46577c71a` |
| `schemas/muse-api-v1.json` | 见交付报告 | 17313 | `83c59ce2bb923075914c821f1b655e369fe8884920d2ae0e931fdd738040ce47` |
| `schemas/result-envelope-v1.json` | 见交付报告 | 2256 | `29c53dfe50eb613b3c9ba2b829cff3e6df46f73017ba02f50217c46c14d68fd7` |
| `schemas/error-envelope-v1.json` | 见交付报告 | 1502 | `9daf6be14ebe2c881c9bd21de7f73a6904f0e2c5045a2c71440c14eb99d6a4f4` |
| `SOURCE_SHA256SUMS.txt` | 见交付报告 | 10716 | `79d57576d394691918708087371b2fe77bc3c91e7133e3f085ffb7725801da83` |

`source_snapshot/`：102 文件，生产 `/opt/amos` 只读快照（排除 .env 与 candidate compose），逐文件哈希见 `SOURCE_SHA256SUMS.txt`，与生产宿主机 87/87、api 容器 48/48 一致。

证据来源：2026-12-11 01:07–01:15 CST SSH 只读采集（命令与原始输出在 SOURCE_EVIDENCE §2）；本地隔离静态检查（compileall/import/OpenAPI）；交付仓前置 commit 比对。未读任何凭据值。
