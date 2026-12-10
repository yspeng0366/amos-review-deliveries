# Reason 审计
disable/revoke/issue/rotate/provider/config/cancel/transfer/artifact delete/replay 均 reason 非空、strip、≤500、入审计 payload、actor 服务端上下文、请求体 actor 422（extra=forbid）。空/空白/超长/伪造 actor 测试通过（sqlite）。
