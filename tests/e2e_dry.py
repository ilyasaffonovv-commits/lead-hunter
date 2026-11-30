"""E2E dry proof of the chain, on an isolated synthetic test lead. Sends nothing.

FIND -> QUALIFY -> OPEN CHAT (link only) -> SEND (simulated) -> CRM CONTACTED
     -> RECEIVE/IMPORT REPLY (sample export) -> CLASSIFY -> CRM UPDATE
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from autobot.crm import CRM, _norm_name          # noqa: E402
from autobot.inbox import INBOX, PROCESSED, process_file  # noqa: E402
from autobot.messaging.whatsapp_desktop import wa_link     # noqa: E402
from autobot.message_gen import make_first_message         # noqa: E402

TEST_NAME = "E2E TEST (synthetic)"
TEST_PHONE = "70000000000"
SLUG = "e2e-test-synthetic"


def cleanup(crm: CRM):
    crm.rows = [r for r in crm.rows if r["company_name"] != TEST_NAME]
    crm.save()
    for p in [INBOX / f"WhatsApp Chat with {TEST_NAME}.txt",
              PROCESSED / f"WhatsApp Chat with {TEST_NAME}.txt",
              Path(__file__).resolve().parent.parent / "leads" / "conversations" / f"{SLUG}.md"]:
        if p.exists():
            p.unlink()


def main():
    crm = CRM()
    cleanup(crm)
    ok = True

    # 1) FIND + QUALIFY  (simulate finder+qualify output)
    msg = make_first_message(company_name=TEST_NAME, category="Барбершоп", website_status="none")
    row, res = crm.add_lead(
        company_name=TEST_NAME, category="Барбершоп", city="Almaty",
        website="", website_status="none",
        reason_for_outreach="E2E test lead — no site, rating 4.9/120",
        whatsapp=TEST_PHONE, phone=TEST_PHONE, contact_channel="whatsapp_desktop_assisted",
        contact_source="synthetic", source_urls="synthetic",
        rating="4.9", review_count="120", status="QUALIFIED", first_message=msg)
    assert row, f"add_lead failed: {res}"
    crm.set_status(TEST_NAME, "READY_TO_CONTACT")
    crm.save()
    print(f"1. FIND+QUALIFY  -> lead added, status={crm.get(TEST_NAME)['status']}, msg={msg!r}")

    # 2) OPEN CHAT  (build the click-to-chat link; do NOT launch)
    link = wa_link(TEST_PHONE, msg)
    assert link.startswith("https://wa.me/70000000000?text="), link
    print(f"2. OPEN CHAT     -> {link}")
    print("   (in live run this opens WhatsApp Desktop with the text pre-filled; machine does not press Send)")

    # 3) SEND  (human presses Send in WhatsApp; here we simulate that confirmation)
    crm.mark_contacted(TEST_NAME, msg, "whatsapp_desktop_assisted")
    crm.save()
    r = crm.get(TEST_NAME)
    assert r["status"] == "CONTACTED" and r["contacted_at"], r
    print(f"3. SEND (sim)    -> CRM status={r['status']} contacted_at={r['contacted_at']}")

    # 4) RECEIVE/IMPORT  (sample WhatsApp 'Export chat' file)
    INBOX.mkdir(exist_ok=True)
    export = (
        f"# lead: {TEST_NAME}\n"
        "[08.09.26, 12:00:00] Вы: " + msg + "\n"
        "[08.09.26, 12:41:10] E2E TEST (synthetic): Здравствуйте! Да, интересно, "
        "расскажите подробнее что вы предлагаете и сколько стоит\n"
    )
    f = INBOX / f"WhatsApp Chat with {TEST_NAME}.txt"
    f.write_text(export, encoding="utf-8")
    result = process_file(f, crm)
    print(f"4. IMPORT REPLY  -> {result}")
    assert result["status"] == "ok", result

    # 5) CLASSIFY + CRM UPDATE
    r = crm.get(TEST_NAME)
    print(f"5. CLASSIFY      -> response_type={r['response_type']} status={r['status']}")
    print(f"   response saved -> {r['response'][:80]!r}")
    conv = Path(__file__).resolve().parent.parent / "leads" / "conversations" / f"{SLUG}.md"
    assert conv.exists(), "transcript not written"
    print(f"   transcript     -> leads/conversations/{SLUG}.md ({len(conv.read_text(encoding='utf-8'))} bytes)")
    assert r["response_type"] in ("ASKING_PRICE", "ASKING_DETAILS", "INTERESTED"), r["response_type"]
    assert r["status"] in ("REPLIED", "INTERESTED"), r["status"]

    print("\nRESULT: chain proven end-to-end (dry).")
    cleanup(CRM())
    print("cleanup: synthetic test lead + files removed.")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
