# Lane G: /revoke client-bound (A-REV4-1)

- 实现 SHA: `1bcd2dfad6da47885440c9f296a244304460de00`
- 修复: `/revoke` 必须带 `client_id`（缺失 400 `invalid_client`，不撤销）；store 原子校验 token 记录 client_id 与请求方一致才 family revoke；错误 client 与未知 token 同为 200 no-op，不泄露存在性/归属；正确 client 仍整族撤销。Rev4 旧测试已更新带 client_id。
- 测试: `tests/test_gateway_lane_g_revoke.py` 3 测（缺失/错误无泄漏/跨 client 隔离+owner 撤销）+ Rev4 7 测 = **10 passed**，原始输出 `evidence/lane_g_revoke_tests.txt`。
- 清单: `evidence/MANIFEST_LANE_G.sha256`；源码+测试在 `impl-snapshot/` 与实现逐字节一致。
- 状态如实: 非生产，未改生产；CI/PG 状态不变；confidential client 认证、Streamable HTTP/Inspector、G0/Tunnel 仍开放。
