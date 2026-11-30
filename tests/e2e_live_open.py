"""E2E LIVE — step 1 of 2: open the WhatsApp chat with the message pre-filled.

Sends NOTHING. Launches WhatsApp Desktop on the test chat; the human presses Send.
Run tests/e2e_live_confirm.py after Send to mark CONTACTED.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from autobot.crm import CRM                                  # noqa: E402
from autobot.messaging.whatsapp_desktop import open_chat, wa_link, wa_native  # noqa: E402

TEST_NAME = "E2E LIVE TEST"
TEST_PHONE = "70000000001"           # provided by owner, consented, test-only
TEST_MSG = ("Здравствуйте! Это тестовое сообщение — проверяю работу системы. "
            "Можно ответить любым словом, спасибо.")


def main() -> int:
    crm = CRM()
    r = crm.get(TEST_NAME)
    if not r:
        row, res = crm.add_lead(
            company_name=TEST_NAME, category="__test__", city="Almaty",
            website="", website_status="none",
            reason_for_outreach="E2E live test — WhatsApp send/receive chain",
            whatsapp=TEST_PHONE, phone=TEST_PHONE,
            contact_channel="whatsapp_desktop_assisted", contact_source="owner (test)",
            source_urls="e2e", rating="", review_count="",
            status="QUALIFIED", first_message=TEST_MSG,
            notes="TEST ONLY — father's number, one-off consent")
        if not row:
            print("could not add test lead:", res)
            return 1
        crm.set_status(TEST_NAME, "READY_TO_CONTACT")
    else:
        r["whatsapp"] = TEST_PHONE
        r["first_message"] = TEST_MSG
        if r["status"] not in ("READY_TO_CONTACT", "CONTACTED"):
            crm.set_status(TEST_NAME, "READY_TO_CONTACT")
    crm.save()

    print("lead        :", TEST_NAME, "->", crm.get(TEST_NAME)["status"])
    print("to          : +", TEST_PHONE)
    print("message     :", TEST_MSG)
    print("native link :", wa_native(TEST_PHONE, TEST_MSG))
    print("web link    :", wa_link(TEST_PHONE, TEST_MSG))
    print()

    ok, info = open_chat(TEST_PHONE, TEST_MSG)
    crm.log("e2e_live_chat_opened", company=TEST_NAME, to=TEST_PHONE, ok=ok, via=info)
    if ok:
        print("OPENED:", info)
        print("\n>>> WhatsApp Desktop should now show the chat with the text ready.")
        print(">>> Review it and press SEND. Nothing was sent by the script.")
        return 0
    print("FAILED to open chat:", info)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
