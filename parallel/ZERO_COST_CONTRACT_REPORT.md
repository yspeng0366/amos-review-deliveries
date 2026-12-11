# 零费用正式通道 P0 合同冻结报告（车道 A）

日期：2026-12-11
依据：`REVIEWS/ZERO_COST_FORMAL_CHANNEL_TASKBOOK_20261211.md`
（固定 SHA `78f4b3c647142db9c82b7a1cd6057a6d926dd623`）第 3 节 + 第 4 节 P0
「正式通道合同冻结」。本报告所在 commit 即交付 commit，固定 SHA 以仓
master 回读为准（报告内不自引自身 SHA）。

## 交付物

| 文件 | 内容 |
|---|---|
| `channel/CHANNEL_PROTOCOL.md` | 唯一协议正本：第 1 节指针合同 v1.0 冻结（字段/状态迁移/目录约定 `chatgpt-inbox/`·`REVIEWS/`/结果回链/固定 SHA 校验/路径白名单/体积上限/超时与错误分类/committed 消费确认），第 2 节保留 Rev5 信封层原文不漂移 |
| `channel/pointer.schema.json` | 指针 JSON Schema（draft 2020-12，严格模式，未知字段拒绝） |
| `channel/examples/valid-{pending,committed,failed-retryable}.json` | 正例 3 |
| `channel/examples/invalid-*.json` | 反例 10（分支名/短 SHA 作 delivery_sha、凭据字段、路径穿越、未钉 SHA 的 URL、committed 无结果、未知状态、未知字段、缺 task_id、failed 无 last_error） |
| `channel/validate_pointer.py` | 校验器（纯标准库）：字段/跨字段/白名单/凭据排除/体积、状态迁移、重放去重判定；CLI 退出码 0/1 + JSON 裁决 |
| `channel/test_validate_pointer.py` | 合同测试 15 个（unittest/pytest 均可跑） |

## 合同要点（冻结结论）

- 指针 13 字段全必填（可空显式 null）、未知字段/未知 schema_version
  fail closed；`delivery_sha`/`review_commit_sha` 只接受完整 40 位小写
  hex，分支/tag/短 SHA 拒绝；指针 ≤16 KiB、不放正文、不放凭据
  （字段名与值形双重拦截）。
- 状态机 `pending→claimed→submitted→replied→committed`（终态），
  旁路 `failed`；`claimed→pending` 仅限可证明未提交；
  `failed→pending` 仅限 retryable 且 attempt<5，新 run_id 重试；
  `SUBMISSION_UNKNOWN` 不可自动重试，人工核对后新 round。
- 重放不二次执行：去重键 `(task_id, delivery_sha, review_round)`，
  watcher claim 前持久化；同指针重放/重启重读一律 SKIP，
  新 round/新 delivery_sha 才算新任务版本。
- 目录：`chatgpt-inbox/<task_id>.json` 只放指针（一任务一文件、无
  latest 别名）；结果 `REVIEWS/<task_id>-r<round>-<run_id>.md`，
  文件头五行回链 + 固定 commit message 格式。
- 固定 SHA 校验四步（格式/祖先/按 SHA 读 artifact/结果回链一致），
  任一失败 fail closed；路径白名单（前缀+扩展名+钉 SHA 的
  github URL）；体积上限指针 16 KiB、单 artifact 2 MiB、合计 16 MiB、
  结果 256 KiB。
- 超时冻结：轮询 ≤60s、claim 租约 900s、UI 提交确认 120s、
  响应等待 1800s、单 attempt 3600s、replied 超 24h 告警；
  16 类错误码各带可重试性与恢复动作（协议 1.6 表）。
- committed 只由 Muse 回读验证 review commit（祖先性+文件头身份
  一致+verdict 枚举）后标记；claimed/submitted/replied 均不算完成。

## 实测证据

```
$ python3 channel/test_validate_pointer.py
Ran 15 tests in 0.149s
OK
$ python3 channel/validate_pointer.py channel/examples/valid-pending.json
{"ok": true, "action_if_unseen": "EXECUTE", "errors": []}   # exit 0
$ python3 channel/validate_pointer.py channel/examples/invalid-branch-as-sha.json
{"ok": false, ... "code": "SHA_MISMATCH" ...}               # exit 1
```

测试覆盖：正例 3/3 通过、反例 10/10 拒绝、JSON Schema 与校验器在
可表达范围内一致（路径白名单/钉 SHA URL 为校验器独有规则，已在测试中
显式标注）、同一指针重放 3 次只执行 1 次、非 pending/已见键 SKIP、
全程迁移合法、committed 终态且不可跳步/不可换结果、身份字段不可变、
同状态幂等重写、retryable 失败恢复与不可重试/attempt 耗尽终局、
claimed 回 pending 的未提交证明门、凭据值拦截、体积上限、白名单正反。

复现：仓根执行 `python3 channel/test_validate_pointer.py`（无第三方
依赖；装有 jsonschema 时额外校验 schema 一致性）。

## 边界与未验证项

- 非生产：未改生产、未注入任何密钥、未启用付费服务，新增费用 $0。
- 本车道只冻结合同与校验器；watcher 实际接入本指针合同、云电脑登录、
  UI 闭环联调属任务书后续 P0，状态 `NOT YET VERIFIED`，
  不宣称 E2E PASS。
- 固定 SHA 的祖先性校验依赖 watcher/Muse 侧 fresh fetch 后执行，
  校验器本身只做格式与合同校验，不联网。
