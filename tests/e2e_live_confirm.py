"""E2E LIVE — step 2 of 2: after you pressed Send in WhatsApp, mark it in the CRM."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from autobot.crm import CRM                      # noqa: E402
from autobot.dashboard import render             # noqa: E402

TEST_NAME = "E2E LIVE TEST"


def main() -> int:
    crm = CRM()
    r = crm.get(TEST_NAME)
    if not r:
        print("test lead not found — run e2e_live_open.py first")
        return 1
    crm.mark_contacted(TEST_NAME, r.get("first_message", ""), "whatsapp_desktop_assisted")
    crm.save()
    render(crm)
    r = crm.get(TEST_NAME)
    print(f"{TEST_NAME}: status={r['status']}  contacted_at={r['contacted_at']}")
    print("Now: reply from the test phone, then either")
    print("  - WhatsApp -> Export chat (without media) -> save .txt into inbox/  ->  python run.py inbox")
    print('  - or just: python run.py reply "E2E LIVE TEST" "<their reply text>"')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
