"""Initial registry entries — ALL unverified, manual_handoff fallback only.

No real account is connected. No API key is required or stored.
A capability is marked verified ONLY for manual_handoff (our own human
process), never for a product's machine API.
"""
MANUAL_CAP = {"name": "manual_handoff", "direction": "human_handoff", "verified": True,
              "supports_status": True, "supports_result": True, "supports_cancel": True,
              "notes": "Fallback for every agent: human carries the task card and returns the result."}
UNVERIFIED_API_CAP = {"name": "submit", "direction": "inbound_to_agent", "verified": False,
                      "notes": "Machine interface NOT verified for this product/account yet. Do not claim auto-connected."}

def _agent(agent_id, display_name, provider, known_limits, notes=""):
    return {
        "agent_id": agent_id, "display_name": display_name, "provider": provider,
        "product_version": None, "adapter_type": "manual_handoff",
        "auth_method": "manual", "secret_ref": None, "scopes": [],
        "limits": {"rate_limit": None, "max_concurrency": None, "data_regions": []},
        "known_limits": known_limits,
        "capabilities": [dict(MANUAL_CAP), dict(UNVERIFIED_API_CAP)],
    }

def _cue_agent():
    a = _agent("cue", "Cue", "Butterfly Effect PTE. LTD. (Manus)",
               ["Reached through the Manus API v2: Agents are created in the Cue/Manus app first; the API cannot create Agents.",
                "Dispatch consumes Manus credits; whether API dispatch also draws on the Cue app's weekly usage quota is undocumented.",
                "AMOS-internal live run still pending: the API key must be present in the AMOS process environment (env:MANUS_API_KEY) before the registry status can move beyond unverified."])
    a["adapter_type"] = "rest"
    a["auth_method"] = "api_key"
    a["secret_ref"] = "env:MANUS_API_KEY"
    a["limits"] = {"rate_limit": None, "max_concurrency": None, "data_regions": [],
                   "adapter_config": {"agent_task_id": "dTxmctzOmfzDs4dmjLqQ1N"}}
    a["capabilities"] = [dict(MANUAL_CAP),
                         {"name": "submit", "direction": "inbound_to_agent", "verified": False,
                          "supports_status": True, "supports_result": True, "supports_cancel": True,
                          "evidence_url": "https://open.manus.ai/docs/v2/agents-overview",
                          "notes": "Manus API v2 verified LIVE at connector level on 2026-12-10 (agent.list, sendMessage round-trip, credits read). AMOS registry verification pending an AMOS-internal run; do not treat as verified here yet."}]
    return a

SEED_AGENTS = [
    _agent("muse", "Muse", "Meta", ["No verified machine API for automated delegation verified in this project yet.", "Manual handoff only until an official interface is verified per-account."]),
    _agent("doubao", "豆包", "ByteDance", ["Separate app from 小豆 (xiaodou); the two must not be merged.", "No official third-party task API verified for this app; MCP client direction only. Manual handoff only."]),
    _agent("xiaodou", "小豆", "ByteDance", ["Independent ByteDance app (App Store id 6815582077), distinct from 豆包; same operator account system.", "BLOCKED for automation: no official API; MCP client direction only. Manual handoff only."]),
    _agent("chatgpt", "ChatGPT", "OpenAI", ["Official OpenAI API exists in general, but no account/key is connected to AMOS and no capability has been verified in this project."]),
    _agent("claude", "Claude", "Anthropic", ["Official Anthropic API exists in general, but no account/key is connected to AMOS and no capability has been verified in this project."]),
    _agent("gemini", "Gemini", "Google", ["Official Gemini API exists in general, but no account/key is connected to AMOS and no capability has been verified in this project."]),
    _agent("manus", "Manus", "Manus / Butterfly Effect", ["Manus API v2 exists and is the channel used for Cue Agents (see the cue entry).", "This generic Manus entry itself is not bound to an agent; use the cue entry for dispatch."]),
    _cue_agent(),
    _agent("today", "Today（国内版）", "汇核智能科技（上海）有限公司", ["BLOCKED for automation: no official third-party API/MCP server/webhook (todayai.cn); MCP client direction only.", "Manual handoff only. Community protocol reuse is not an approved integration route."]),
    _agent("hark", "Hark Pro", "Hark Labs Inc.", ["BLOCKED for automation: no public API/MCP/webhook or developer program.", "Hark terms prohibit unauthorized bot/script automation; do not bypass. Manual handoff only."]),
]

# Connector capability cards (brief phase-4 fields). test_status is unverified for all.
def card_for(a: dict) -> dict:
    return {
        "verified_at": None,
        "product_name": a["display_name"],
        "product_version": None,
        "protocol": "unknown",
        "direction": "human_handoff",
        "capabilities": {"submit": "unknown", "status": "unknown", "result": "unknown",
                          "cancel": "unknown", "continue": "unknown", "stream": "unsupported", "webhook": "unknown",
                          "manual_handoff": "supported"},
        "auth_method": "manual",
        "scopes": [],
        "rate_limits": "unknown",
        "known_limits": a["known_limits"],
        "evidence_url": None,
        "test_status": "unverified",
    }
