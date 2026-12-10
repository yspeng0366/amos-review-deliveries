# Review Bridge + Context Manager 设计
复用: AMOS Task/Coordinator/Worker/Artifact(Silo)/Postgres/Redis/
审计,零新增费用。数据模型: review_tasks(id,task_id,version_id,
source_sha,state), verdicts(reviewed_task_id,version_id,sha,
reviewer,verdict,findings,evidence_refs,spec_version,created_at),
versions 不可变目录+SHA256SUMS。状态 REVIEW_PENDING/IN_PROGRESS/
PASS/FAIL/NEEDS_INFO/CANCELLED; SHA 不匹配拒 verdict; FAIL 自动
建返工任务(隔离副本); PASS 非生产授权。
Context Manager: PROJECT_OVERVIEW/PROGRESS/DECISIONS/REVIEWS/
NEXT_ACTION/HANDOFF 六文档,任务结束更新,压缩保留决策与验收。
Manifest: 单 URL 列任务/版本/SHA/源码独立链接/ZIP/测试/差异/历史。
模式A人工转发链接(当前); 模式B OpenAI API 独立 reviewer(后续,
需预算批准,不继承 ChatGPT 会话记忆)。
实施: 1盘点(本包) 2 Bridge API 3 Manifest 服务 4 Context 5 真闭环。
