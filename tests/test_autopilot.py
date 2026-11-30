"""Draft-autopilot tests. Run: python -m unittest tests.test_autopilot  (from the project root).

No test sends anything; network tests use a throw-away local HTTP server.
"""
import json
import os
import sys
import tempfile
import threading
import unittest
from collections import Counter
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

_TMP = tempfile.TemporaryDirectory()
os.environ["LEAD_DATA_DIR"] = _TMP.name          # never touch real data / D:

from autobot import audit, draftqueue, optout          # noqa: E402
from autobot.draftqueue import ALMATY, make_slots, norm_phone, pick_channel  # noqa: E402
from autobot.message_gen import lint                   # noqa: E402
from autobot.personal_msg import OPT_OUT, make_personal_message  # noqa: E402

GOOD = "<html><head><meta name='viewport' content='width=device-width'></head><body>" + "текст " * 200 + "</body></html>"


class AnalyzeTests(unittest.TestCase):
    def codes(self, html, year=2026):
        return {i.code for i in audit.analyze_html(html, now_year=year)[0]}

    def test_missing_viewport_is_flagged_only_for_real_pages(self):
        self.assertIn("no_mobile", self.codes("<html><body>" + "x" * 900 + "</body></html>"))
        self.assertNotIn("no_mobile", self.codes(GOOD))
        self.assertNotIn("no_mobile", self.codes("<html></html>"))      # tiny/empty page: no verdict

    def test_old_copyright_quotes_the_year(self):
        issues, _ = audit.analyze_html(GOOD.replace("</body>", "<footer>© 2019 Компания</footer></body>"), now_year=2026)
        old = [i for i in issues if i.code == "old_copyright"]
        self.assertEqual(len(old), 1)
        self.assertEqual(old[0].fact, "внизу страницы указан 2019 год")

    def test_recent_or_ranged_copyright_is_fine(self):
        for foot in ("© 2025", "© 2015–2026", "&copy; 2024 Foo"):
            self.assertNotIn("old_copyright", self.codes(GOOD.replace("</body>", f"<p>{foot}</p></body>")), foot)

    def test_internal_only_facts_are_not_quotable(self):
        html = GOOD.replace("<body>", "<body><center><font>x</font></center>")
        for i in audit.analyze_html(html)[0]:
            if i.code in ("deprecated_markup", "old_jquery", "no_contact"):
                self.assertFalse(i.message_ok)
                self.assertEqual(i.fact, "")

    def test_internal_links_filter(self):
        html = ("<a href='/uslugi'>Услуги</a><a href='#top'>up</a><a href='tel:+77001112233'>call</a>"
                "<a href='https://other.kz/x'>ext</a><a href='/price.pdf'>pdf</a><a href='/'>home</a>"
                "<a href='https://www.site.kz/o-nas#team'>О нас</a>")
        got = dict(audit.internal_links(html, "https://site.kz/"))
        self.assertEqual(set(got), {"https://site.kz/uslugi", "https://www.site.kz/o-nas"})

    def test_parked_detection(self):
        self.assertTrue(audit.looks_parked("<h1>Welcome to nginx!</h1>", 20))
        self.assertTrue(audit.looks_parked("<p>Сайт в разработке</p>", 30))
        self.assertEqual(audit.looks_parked("<p>Сайт в разработке</p>" + "слово " * 800, 5000), "")


class _H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if self.path == "/":
            body = ("<html><head><title>t</title></head><body>" + "текст " * 200 +
                    "<a class='btn' href='/zakaz'>Заказать</a><a href='/ok'>ok</a></body></html>").encode()
            code = 200
        elif self.path == "/ok":
            body, code = b"fine", 200
        else:
            body, code = b"nope", 404
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)


class NetworkAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(("127.0.0.1", 0), _H)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_port}/"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def test_finds_http_only_missing_viewport_and_dead_button(self):
        res = audit.audit_site(self.url)
        codes = {i.code for i in res.issues}
        self.assertEqual(res.status, "issues")
        self.assertTrue({"no_https", "no_mobile", "broken_links"} <= codes, codes)
        broken = next(i for i in res.issues if i.code == "broken_links")
        self.assertIn("кнопка «Заказать»", broken.fact)
        self.assertNotIn("ssl_error", codes)          # plain-http server is not a certificate problem

    def test_unresolvable_host_is_dead_after_recheck(self):
        res = audit.audit_site("https://no-such-host-for-leadhunter-tests.invalid")
        self.assertEqual(res.status, "dead")
        self.assertEqual(res.issues[0].code, "unreachable")


class MessageTests(unittest.TestCase):
    def issue(self, sev, fact):
        return {"severity": sev, "fact": fact}

    def test_all_templates_pass_lint_and_carry_opt_out(self):
        cases = [
            dict(status="issues", website="https://www.example-shop.kz/", issues=[
                self.issue(2, "на телефоне сайт открывается в компьютерной версии, без адаптации"),
                self.issue(2, "кнопка «Заказать» ведёт на несуществующую страницу")]),
            dict(status="dead", website="https://x.kz", issues=[self.issue(3, "сайт сейчас не открывается")]),
            dict(status="issues", website="https://x.kz", issues=[
                self.issue(2, "страница открывается долго, у меня около 7 секунд"),
                self.issue(2, "внизу страницы указан 2019 год"),
                self.issue(2, "сайт открывается без HTTPS, браузер пишет «Не защищено»")]),
            dict(status="social_only", website="https://instagram.com/x", issues=[]),
            dict(status="none", website="", issues=[]),
        ]
        for seed in range(3):
            for c in cases:
                msg = make_personal_message(company="Мастерская Ромашка", seed=seed, **c)
                self.assertIn(OPT_OUT, msg)
                self.assertLessEqual(len(msg), 320)
                lint(msg)

    def test_only_given_facts_are_quoted(self):
        msg = make_personal_message(company="X", website="https://a.kz", status="issues",
                                    issues=[self.issue(2, "внизу страницы указан 2019 год")])
        self.assertIn("a.kz", msg)
        self.assertIn("2019", msg)
        self.assertNotIn("адаптации", msg)


class OptOutTests(unittest.TestCase):
    def test_normalised_matching(self):
        optout.add("+7 (701) 111-22-33", "Info@Shop.kz", "https://www.bad-site.kz/page")
        self.assertTrue(optout.is_blocked(phone="87011112233"))
        self.assertTrue(optout.is_blocked(email="info@shop.kz"))
        self.assertTrue(optout.is_blocked(website="http://bad-site.kz"))
        self.assertFalse(optout.is_blocked(phone="87019998877"))

    def test_stop_words(self):
        for t in ("Не пишите нам больше", "СТОП", "отпишите пожалуйста", "stop"):
            self.assertTrue(optout.wants_stop(t), t)
        self.assertFalse(optout.wants_stop("озвучьте цену пожалуйста"))


class QueueTests(unittest.TestCase):
    def test_phone_and_channel(self):
        self.assertEqual(norm_phone("8 (777) 123-45-67"), "77771234567")
        self.assertEqual(norm_phone("+7 727 111 22 33"), "77271112233")
        self.assertEqual(pick_channel({"phone": "+7 777 123 45 67"}), ("whatsapp_assisted", "77771234567"))
        self.assertEqual(pick_channel({"phone": "+7 727 111 22 33"}), ("", ""))          # landline
        self.assertEqual(pick_channel({"email": "boss@gmail.com"}), ("", ""))            # personal mailbox
        self.assertEqual(pick_channel({"email": "info@firm.kz", "phone": "87771234567"}), ("email", "info@firm.kz"))

    def test_slots_respect_cap_window_and_sunday(self):
        auto = draftqueue.DEFAULTS | {"max_drafts_per_day": 5}
        now = datetime(2026, 11, 6, 16, 0, tzinfo=ALMATY)       # Friday 16:00
        slots = make_slots(12, auto, Counter(), now)
        per_day = Counter(s.date().isoformat() for s in slots)
        self.assertTrue(all(v <= 5 for v in per_day.values()), per_day)
        for s in slots:
            self.assertNotEqual(s.weekday(), 6)
            self.assertTrue(10 <= s.hour < 19, s)
        self.assertEqual(slots, sorted(slots))
        gaps = [(b - a).total_seconds() for a, b in zip(slots, slots[1:]) if a.date() == b.date()]
        self.assertTrue(all(90 <= g <= 240 for g in gaps), gaps)

    def test_build_queue_end_to_end_is_dry_and_guarded(self):
        d = Path(_TMP.name)
        (d / "harvest").mkdir(exist_ok=True)
        rows = [
            {"key": "k1", "name": "Тестовая Мастерская Икс", "city": "Алматы", "category": "shop=furniture",
             "website": "https://old-x.example", "phone": "+7 777 123 45 67", "email": "", "source": "t"},
            {"key": "k2", "name": "Заблокированная Фирма Игрек", "city": "Астана", "category": "craft=x",
             "website": "https://blocked-y.example", "phone": "+7 701 555 44 33", "email": "", "source": "t"},
            {"key": "k3", "name": "Рабочий Сайт Зет", "city": "Астана", "category": "shop=x",
             "website": "https://fine-z.example", "phone": "+7 701 222 33 44", "email": "", "source": "t"},
            {"key": "k4", "name": "Без Контакта Омега", "city": "Алматы", "category": "shop=x",
             "website": "https://nocontact.example", "phone": "", "email": "", "source": "t"},
            {"key": "k5", "name": "Не Проверенная Альфа", "city": "Алматы", "category": "shop=x",
             "website": "", "phone": "+7 777 000 11 22", "email": "", "source": "t"},
        ]
        (d / "harvest" / "t.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
        bad = {"status": "issues", "issues": [{"code": "no_mobile", "severity": 2, "message_ok": True,
                                               "fact": "на телефоне сайт открывается в компьютерной версии, без адаптации",
                                               "evidence": "нет viewport"}], "checked_at": "2026-11-02T00:00:00Z"}
        ok = {"status": "ok", "issues": [], "checked_at": "2026-11-02T00:00:00Z"}
        (d / "audits.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in [
            {"key": "k1", "audit": bad}, {"key": "k2", "audit": bad}, {"key": "k3", "audit": ok},
            {"key": "k4", "audit": bad}]), encoding="utf-8")
        optout.add("+7 701 555 44 33")

        class Cfg:
            raw = {}

            def channel_cfg(self, name):
                return {}

        res = draftqueue.build_queue(Cfg(), now=datetime(2026, 11, 5, 11, 0, tzinfo=ALMATY), log=lambda *_: None)
        self.assertEqual(res["drafted"], 1, res)
        self.assertEqual(res["skipped"].get("opted_out"), 1)
        self.assertEqual(res["skipped"].get("site_ok"), 1)
        self.assertEqual(res["skipped"].get("no_usable_contact"), 1)
        self.assertEqual(res["skipped"].get("no_site_unverified"), 1)
        draft = json.loads((d / "queue" / "drafted.jsonl").read_text(encoding="utf-8").splitlines()[0])
        self.assertTrue(draft["dry_run"])
        self.assertIn(OPT_OUT, draft["message"])
        self.assertTrue(draft["wa_link"].startswith("https://wa.me/77771234567?text="))
        # second run must not draft the same business again
        again = draftqueue.build_queue(Cfg(), now=datetime(2026, 11, 5, 11, 5, tzinfo=ALMATY), log=lambda *_: None)
        self.assertEqual(again["drafted"], 0)


class _NoCrm:
    rows: list = []

    def find_duplicate(self, keys):
        return None

    def contacted_today(self):
        return 0


def _fake_audit(status, facts):
    res = audit.AuditResult(url="http://x.kz", final_url="http://x.kz", status=status)
    res.issues = [audit.Issue("c", 2, f, "e", message_ok=True) for f in facts]
    return lambda url: res


class ReverifyTests(unittest.TestCase):
    DR = {"id": "k1", "company": "Тест Кафе", "website": "http://x.kz", "status": "issues", "source": "osm",
          "phone": "", "whatsapp": "77771234567", "email": "",
          "problems": ["страница открывается долго, у меня около 6 секунд", "внизу страницы указан 2019 год"]}

    def test_confirmed_facts_pass_even_if_load_time_wobbles(self):
        from autobot.reverify import reverify
        ok, why = reverify(self.DR, crm=_NoCrm(), audit=_fake_audit(
            "issues", ["страница открывается долго, у меня около 5 секунд", "внизу страницы указан 2019 год"]))
        self.assertTrue(ok, why)

    def test_fixed_site_or_changed_status_is_rejected(self):
        from autobot.reverify import reverify
        ok, why = reverify(self.DR, crm=_NoCrm(), audit=_fake_audit("ok", []))
        self.assertFalse(ok)
        ok, why = reverify(self.DR, crm=_NoCrm(), audit=_fake_audit("issues", ["внизу страницы указан 2019 год"]))
        self.assertFalse(ok)                                  # the slow-load claim is no longer confirmed
        self.assertTrue(any("не подтвердилось" in w for w in why))

    def test_no_site_claim_needs_a_human_source(self):
        from autobot.reverify import reverify
        dr = self.DR | {"status": "none", "website": "", "problems": [], "source": "osm"}
        self.assertFalse(reverify(dr, crm=_NoCrm(), audit=_fake_audit("ok", []))[0])
        self.assertTrue(reverify(dr | {"source": "csv:mine.csv"}, crm=_NoCrm(), audit=_fake_audit("ok", []))[0])

    def test_opted_out_is_rejected(self):
        from autobot.reverify import reverify
        optout.add("+7 777 123 45 67")
        ok, why = reverify(self.DR, crm=_NoCrm(), audit=_fake_audit(
            "issues", ["страница открывается долго, у меня около 6 секунд", "внизу страницы указан 2019 год"]))
        self.assertFalse(ok)
        self.assertIn("в списке отказов", why)


class ReportTests(unittest.TestCase):
    def test_only_price_interest_questions_reach_the_owner(self):
        from autobot import report

        class C(_NoCrm):
            rows = [
                {"company_name": "А", "status": "REPLIED", "response_type": "ASKING_PRICE", "response": "сколько?", "whatsapp": "7"},
                {"company_name": "Б", "status": "NOT_INTERESTED", "response_type": "NOT_INTERESTED", "do_not_contact": "TRUE"},
                {"company_name": "В", "status": "CONTACTED", "response_type": "BOT_REPLY"},
                {"company_name": "Г", "status": "INTERESTED", "response_type": "INTERESTED", "response": "да, давайте"},
            ]
        t = report.triage(C())
        self.assertEqual([r["company_name"] for r in t["needs_owner"]], ["А", "Г"])
        self.assertEqual([r["company_name"] for r in t["handled"]], ["Б"])
        self.assertEqual([r["company_name"] for r in t["ignored"]], ["В"])
        self.assertIn("ТРЕБУЕТ ИЛЬЮ", report.render(C()))


if __name__ == "__main__":
    unittest.main()
