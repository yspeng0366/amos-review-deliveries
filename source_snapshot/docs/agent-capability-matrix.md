# Four-Agent Capability Matrix (2026-12-10)

Status vocabulary: **real-API verified** = an actual call against the
official API succeeded with the user's account; **implemented, unverified
in AMOS** = code exists and is Mock-tested, but no AMOS-internal live run
has happened; **blocked** = official product limits/terms prevent
automation; **manual** = Manual Handoff (T0) is the only route.

| Agent | Product / operator | Machine channel | submit | status | result | cancel | continue | confirm | Artifacts | AMOS state |
|---|---|---|---|---|---|---|---|---|---|---|
| Cue | Cue app by Butterfly Effect PTE. LTD. (Manus) | Manus API v2 (official) | yes | yes | yes | yes (task.stop) | yes (sendMessage) | yes (confirmAction) | discover only (no sha256 from API → discovered_unverified) | Adapter implemented + Mock-tested; comm **real-API verified at connector level** (2026-12-10: agent.list, sendMessage round-trip ~14 s, credits read). Registry: adapter_type=rest, secret_ref=env:MANUS_API_KEY, status=unverified until an AMOS-internal run with the key in the AMOS process env. M2-1D-C: the AMOS-internal chain is verified end-to-end against a local Mock Manus HTTP server (Registry -> Factory -> Adapter -> Coordinator/Worker/API, polling, persistence, rebuild recovery, at-most-once); that is Mock evidence, not a real internal run. |
| Today（国内版） | todayai.cn, 汇核智能科技（上海） | none found | — | — | — | — | — | — | — | **Blocked**: no official third-party API/MCP server/webhook; MCP client direction only. Manual handoff only. Coordinator refuses auto-selection and blocks plans that require it, with this reason. |
| Hark | Hark Pro, Hark Labs Inc. | none | — | — | — | — | — | — | — | **Blocked**: no public API/MCP/webhook/developer program; terms prohibit unauthorized bot/script automation. No bypass attempted or planned. Manual handoff only. |
| 小豆 | ByteDance (independent app, App Store id 6815582077) | none | — | — | — | — | — | — | — | **Blocked**: no official API; MCP client direction only. Registered as its own agent `xiaodou`, never merged into `doubao`. Manual handoff only. |

Notes:
- Ordinary model APIs (e.g. a vendor's LLM API) are NOT the Agent Apps'
  task interfaces and are never presented as such.
- Cue identity assets (its own phone number / wallet) have no API
  endpoints; nothing in AMOS claims access to them.
- Whether API dispatch draws on Manus credits or the Cue app's weekly
  usage percentage is undocumented by Manus; the one live test dispatch
  left the API credit balance unchanged (1300 → 1300). Unverified either
  way — do not assume.
- Evidence: AMOS_M2-1B_Report.md (official-source feasibility) and
  AMOS_M2-1D-A_CUE_ACCEPTANCE.md (acceptance audit) in the project
  deliverables; Manus API facts: https://open.manus.ai/docs/v2/agents-overview

## M2-FINAL-R1 addendum

- Cue: connector-level live verification stands (2026-12-10). AMOS now
  persists turn context (`adapter_turns`) and dispatch records, and the
  coordinator gate requires verified submit + configured/healthy status
  before ANY automatic dispatch — so Cue remains NOT auto-dispatchable
  until the AMOS-internal live run is authorized and evidenced.
- Today / Hark / 小豆： unchanged — official limits, Manual Handoff only.
