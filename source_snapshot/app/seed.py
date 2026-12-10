"""Seed the registry with the 9 initial agents + write their capability cards. Idempotent."""
import json
from pathlib import Path
from .db import SessionLocal, init_db
from .registry import register_agent, RegistryError
from .seed_data import SEED_AGENTS, card_for

CARDS_DIR = Path(__file__).resolve().parent / "cards"

def main():
    init_db()
    db = SessionLocal()
    created, skipped = [], []
    try:
        for a in SEED_AGENTS:
            try:
                register_agent(db, dict(a, capabilities=[dict(c) for c in a["capabilities"]]))
                created.append(a["agent_id"])
            except RegistryError as e:
                if "already exists" in str(e): skipped.append(a["agent_id"])
                else: raise
            (CARDS_DIR / f"{a['agent_id']}.json").write_text(json.dumps(card_for(a), ensure_ascii=False, indent=2))
        print(f"seeded created={created} skipped_existing={skipped} cards_written={len(SEED_AGENTS)}")
    finally:
        db.close()

if __name__ == "__main__":
    main()
