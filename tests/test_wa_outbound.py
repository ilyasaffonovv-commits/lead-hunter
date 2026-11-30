"""Outbound WhatsApp tests. Run: python -m unittest tests.test_wa_outbound  (from the project root).

Nothing here touches a browser, the network or the real ledger: a fake Driver and a temp data dir.
"""
import csv
import os
import random
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

_TMP = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
_PREV_ENV = os.environ.get("LEAD_DATA_DIR")


def setUpModule():                       # set per module run, so a combined `discover` does not leak into other tests
    os.environ["LEAD_DATA_DIR"] = _TMP.name


def tearDownModule():
    if _PREV_ENV is None:
        os.environ.pop("LEAD_DATA_DIR", None)
    else:
        os.environ["LEAD_DATA_DIR"] = _PREV_ENV

from autobot import wa_sender                                   # noqa: E402
from autobot.crm import FIELDS                                  # noqa: E402
from autobot.wa_db import ALMATY, WaDB                          # noqa: E402
from autobot.wa_sender import DEFAULTS, Driver, SendResult, run_session  # noqa: E402
from autobot.wa_texts import make_text                          # noqa: E402

LIVE = DEFAULTS | {"first_day_limit": 15, "enabled": True, "live_sending": True, "pause_min_seconds": 1, "pause_max_seconds": 2}
MON_NOON = datetime(2026, 11, 9, 12, 0, tzinfo=ALMATY)          # Monday
SUNDAY = datetime(2026, 11, 8, 12, 0, tzinfo=ALMATY)
NIGHT = datetime(2026, 11, 9, 23, 0, tzinfo=ALMATY)


class Fake(Driver):
    def __init__(self, results=None, incoming=None):
        self.sent, self.results, self.incoming = [], list(results or []), incoming or {}

    def send(self, phone, text):
        self.sent.append((phone, text))
        return self.results.pop(0) if self.results else SendResult("sent")

    def latest_incoming(self, phone):
        return self.incoming.get(phone)


_N = [0]


def fresh(n=3, **cfg):
    _N[0] += 1                                               # unique numbers per test: the opt-out file is shared
    db = WaDB(Path(tempfile.mkdtemp(dir=_TMP.name)) / "t.db")
    for i in range(n):
        text = make_text(seed=i, company=f"Фирма {i}", site_status="none")[1]
        db.claim(company=f"Фирма {i}", phone=f"77710{_N[0]:02d}{i:04d}", status="queued", source="test", text=text, variant="none/A")
    return db, LIVE | cfg


def go(db, st, drv, now=MON_NOON, **kw):
    sleeps = []
    kw.setdefault("running", lambda names: "")
    res = run_session(db, st, drv, live=kw.pop("live", True), now_fn=lambda: now, sleep=sleeps.append,
                      rng=random.Random(1), log=lambda *_: None, **kw)
    return res, sleeps


class Ledger(unittest.TestCase):
    def test_never_twice(self):
        db, _ = fresh(1)
        ph = db.by_status("queued")[0]["phone"]
        oid, why = db.claim(company="Другое имя", phone=f"+{ph[0]} ({ph[1:4]}) {ph[4:7]}-{ph[7:9]}-{ph[9:]}", status="queued")
        self.assertIsNone(oid)                                   # same phone in another format
        self.assertIn("дубль", why)
        self.assertIsNone(db.claim(company="ФИРМА 0!", phone="", status="queued")[0])   # same name
        self.assertIsNotNone(db.claim(company="Telegram Ivan", tg="@Ivan", status="queued")[0])
        self.assertIsNone(db.claim(company="Someone", tg="ivan", status="queued")[0])   # future Telegram source

    def test_import_is_idempotent(self):
        p = Path(_TMP.name) / "leads.csv"
        with p.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, FIELDS)
            w.writeheader()
            base = {k: "" for k in FIELDS}
            w.writerow(base | {"company_name": "A", "whatsapp": "77011112233", "status": "CONTACTED", "contacted_at": "2026-10-01T10:00:00Z"})
            w.writerow(base | {"company_name": "B", "whatsapp": "77011112244", "status": "REPLIED", "contacted_at": "2026-10-01T10:00:00Z",
                               "response": "Сколько стоит?", "response_type": "ASKING_PRICE"})
            w.writerow(base | {"company_name": "C", "whatsapp": "77011112255", "status": "RESEARCHED"})
        db = WaDB(Path(_TMP.name) / "imp.db")
        r1 = db.import_history(leads_csv=p)
        r2 = db.import_history(leads_csv=p)
        self.assertEqual(r1["crm_contacted"], 2)
        self.assertEqual(r1["crm_replied"], 1)
        self.assertEqual(r2["crm_contacted"], 0)
        self.assertIsNone(db.claim(company="C2", phone="77011112233", status="queued")[0])   # A is known
        self.assertIsNotNone(db.claim(company="C", phone="77011112255", status="queued")[0])  # C was never written


class Rails(unittest.TestCase):
    def test_dry_run_changes_nothing(self):
        db, st = fresh()
        drv = Fake()
        res, _ = go(db, st, drv, live=False)
        self.assertEqual(drv.sent, [])
        self.assertEqual(db.counts(), {"queued": 3})
        self.assertEqual(res["mode"], "dry-run")

    def test_live_refused_without_flags(self):
        for flag in ({"enabled": False}, {"live_sending": False}):
            db, st = fresh(**flag)
            drv = Fake()
            res, _ = go(db, st, drv)
            self.assertEqual(drv.sent, [])
            self.assertIn("выключена", res["stopped"])

    def test_sends_all_with_pauses(self):
        db, st = fresh(3)
        drv = Fake()
        res, sleeps = go(db, st, drv)
        self.assertEqual(res["sent"], 3)
        self.assertEqual(db.counts(), {"sent": 3})
        self.assertEqual(len([s for s in sleeps if s >= 1]), 2)      # pause between messages, not before the first

    def test_daily_limit(self):
        db, st = fresh(4, daily_limit=2)
        drv = Fake()
        res, _ = go(db, st, drv)
        self.assertEqual(res["sent"], 2)
        self.assertEqual(db.counts(), {"sent": 2, "queued": 2})
        res2, _ = go(db, st, Fake())
        self.assertEqual(res2["sent"], 0)

    def test_window_and_sunday(self):
        for when in (NIGHT, SUNDAY):
            db, st = fresh()
            drv = Fake()
            res, _ = go(db, st, drv, now=when)
            self.assertEqual(drv.sent, [])
            self.assertTrue(res["stopped"])

    def test_dota_blocks(self):
        db, st = fresh()
        drv = Fake()
        res, _ = go(db, st, drv, running=lambda names: "dota2.exe")
        self.assertEqual(drv.sent, [])
        self.assertIn("dota2.exe", res["stopped"])

    def test_error_halts_and_stays_halted(self):
        db, st = fresh(3)
        drv = Fake([SendResult("sent"), SendResult("error", "нет галочки")])
        res, _ = go(db, st, drv)
        self.assertEqual(res["sent"], 1)
        self.assertEqual(db.counts(), {"sent": 1, "failed": 1, "queued": 1})
        drv2 = Fake()
        res2, _ = go(db, st, drv2)
        self.assertEqual(drv2.sent, [])                               # halted until a human resumes
        self.assertIn("остановлено", res2["stopped"])
        db.set_state("halted", "")
        res3, _ = go(db, st, Fake())
        self.assertEqual(res3["sent"], 1)                             # the failed one is NOT retried, only the queued one

    def test_ban_text_halts(self):
        db, st = fresh(2)
        res, _ = go(db, st, Fake([SendResult("blocked", "ban")]))
        self.assertEqual(res["sent"], 0)
        self.assertTrue(db.get_state("halted"))

    def test_exception_in_driver_halts(self):
        class Boom(Fake):
            def send(self, phone, text):
                raise RuntimeError("браузер упал")
        db, st = fresh(2)
        res, _ = go(db, st, Boom())
        self.assertEqual(db.counts().get("failed"), 1)
        self.assertTrue(db.get_state("halted"))

    def test_invalid_numbers(self):
        db, st = fresh(5)
        drv = Fake([SendResult("invalid"), SendResult("sent"), SendResult("invalid"), SendResult("invalid"), SendResult("invalid")])
        res, _ = go(db, st, drv)
        self.assertEqual(res["no_whatsapp"], 4)       # 1 + 3 in a row after a sent one
        self.assertTrue(db.get_state("halted"))                        # 3 invalid in a row
        self.assertEqual(db.counts().get("sent"), 1)

    def test_stuck_sending_blocks(self):
        db, st = fresh(2)
        db.update(db.by_status("queued")[0]["id"], status="sending")
        drv = Fake()
        res, _ = go(db, st, drv)
        self.assertEqual(drv.sent, [])
        self.assertIn("застряла", res["stopped"])

    def test_optout_never_sent(self):
        db, st = fresh(1)
        from autobot import optout
        optout.add(db.by_status("queued")[0]["phone"])
        res, _ = go(db, st, Fake())
        self.assertEqual(res["sent"], 0)
        self.assertEqual(db.counts(), {"optout": 1})


class Ramp(unittest.TestCase):
    def test_first_day_cap_then_normal(self):
        db, st = fresh(12, daily_limit=15, first_day_limit=10)
        res, _ = go(db, st, Fake())
        self.assertEqual(res["sent"], 10)
        later = datetime(2026, 11, 10, 12, 0, tzinfo=ALMATY)
        res2, _ = go(db, st, Fake(), now=later)
        self.assertEqual(res2["sent"], 2)


class Replies(unittest.TestCase):
    def test_plain_no_goes_to_optout(self):
        for word in ("нет", "Не надо, спасибо"):
            db, st = fresh(1)
            go(db, st, Fake())
            row = db.by_status("sent")[0]
            go(db, st, Fake(incoming={row["phone"]: word}))
            from autobot import optout
            self.assertTrue(optout.is_blocked(phone=row["phone"]), word)

    def test_reply_stops_person_and_notifies(self):
        db, st = fresh(2)
        go(db, st | {"daily_limit": 1}, Fake())                        # first one sent
        sent = db.by_status("sent")[0]
        pings = []
        drv = Fake(incoming={sent["phone"]: "Сколько стоит сайт?"})
        res, _ = go(db, st, drv, notify=lambda t: pings.append(t) or True)
        self.assertEqual(res["replies"], 1)
        row = db.get(sent["id"])
        self.assertEqual(row["status"], "replied")
        self.assertEqual(row["reply_type"], "ASKING_PRICE")
        self.assertEqual(len(pings), 1)
        self.assertNotIn(sent["phone"], [p for p, _ in drv.sent])      # not written again

    def test_stop_word_goes_to_optout(self):
        db, st = fresh(1)
        go(db, st, Fake())
        row = db.by_status("sent")[0]
        go(db, st, Fake(incoming={row["phone"]: "не пишите мне больше"}))
        from autobot import optout
        self.assertTrue(optout.is_blocked(phone=row["phone"]))


class Texts(unittest.TestCase):
    def test_all_variants_valid_and_human(self):
        for site, ws, pr in (("none", "", []), ("marketplace_only", "https://instagram.com/x", []),
                             ("dead_link", "http://a.kz", ["сайт сейчас не открывается"]),
                             ("outdated", "http://b.kz", ["внизу страницы указан 2022 год"])):
            seen = set()
            for seed in range(4):
                v, t = make_text(seed=seed, company="Тест Ателье", site_status=site, website=ws, problems=pr)
                seen.add(v)
                self.assertLessEqual(len(t), 320)
                self.assertIn("не буду беспокоить", t)
                self.assertLessEqual(t.count("?"), 1)
                for lie in ("осталось", "только сегодня", "наши клиенты", "бесплатно"):
                    self.assertNotIn(lie, t.lower())
                low = t.lower()
                for bad in ("искусственн", " ии ", "нейросет", "chatgpt", "бот"):
                    self.assertNotIn(bad, low)
            self.assertEqual(len(seen), 4)                             # round-robin gives all four phrasings


if __name__ == "__main__":
    unittest.main()
