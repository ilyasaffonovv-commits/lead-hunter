#!/usr/bin/env python3
"""WEBSITE LEAD HUNTER — CLI.

  python run.py status                 # readiness + CRM counts
  python run.py find [--query "..."]   # one discovery pass (needs 2GIS key)
  python run.py send                   # process the send queue once
  python run.py cycle                  # find + send + dashboard  (the autonomous unit)
  python run.py outreach [--dry] [--limit N] [--only "A,B,C"]   # PACED WhatsApp assist: open chat, you press Send
  python run.py inbox                  # import replies from exported-chat .txt in inbox/
  python run.py dashboard              # rebuild reports/dashboard.md
  python run.py reply "<company>" "<pasted client text>"   # classify + log one reply
  python run.py sent "<company>"       # quick-confirm a first message was sent
  python run.py migrate                # upgrade an old leads.csv to the current schema

DRAFT AUTOPILOT (free, no keys; never sends):
  python run.py harvest [--cities "Алматы,Астана"|all] [--csv resolved.csv]   # OSM -> <data_dir>/harvest
  python run.py audit [--limit N]      # check each site, list concrete problems -> audits.jsonl
  python run.py draft [--limit N]      # personal drafts + schedule (dry-run) -> <data_dir>/queue
  python run.py optout add <phone|email|domain>   # never contact again
  python run.py promote <draft_id> ... # owner's word only: drafts -> CRM READY_TO_CONTACT (then `outreach`)

OUTBOUND WHATSAPP (autosend; dry-run unless config + --live + the owner's «го»):
  python run.py wa import              # everyone written to before (CRM, opt-out) -> anti-duplicate ledger
  python run.py wa analyze             # who replied / stayed silent / which style worked
  python run.py wa queue               # build queue: analysis + personal text per company (nothing is sent)
  python run.py wa status              # counts, limits, halt state
  python run.py wa run [--live]        # dry-run plan; --live sends (needs wa_outbound.enabled+live_sending)
  python run.py wa check               # look for replies in chats of those we wrote to
  python run.py wa login               # open WhatsApp Web once and scan the QR (profile saved in the data dir)
  python run.py wa resume              # lift the HALT after you looked at what went wrong
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from autobot import config as configmod          # noqa: E402
from autobot.crm import CRM                        # noqa: E402
from autobot.dashboard import render               # noqa: E402
from autobot.messaging import build_channel        # noqa: E402
from autobot.sendqueue import run_queue            # noqa: E402


def cmd_status(args):
    cfg = configmod.load()
    fr, fm = cfg.finder_ready()
    er, em = cfg.email_ready()
    wr, wm = cfg.whatsapp_ready()
    crm = CRM()
    print("MODE:", cfg.mode, "| live authorized:", cfg.live_authorized, "| effective live:", cfg.is_live)
    print("FINDER  :", "READY" if fr else "NOT READY", "-", fm)
    print("EMAIL   :", "READY" if er else "NOT READY", "-", em)
    print("WHATSAPP:", "configured" if wr else "not configured", "-", wm,
          "(NOTE: cold first-contact always blocked by Meta policy)")
    print("FIRST-CONTACT CHANNEL:", cfg.first_contact_channel)
    from autobot.datadir import describe
    print("DATA DIR:", describe())
    print("\nCRM counts:")
    for k, v in sorted(crm.counts().items()):
        print(f"  {k:18} {v}")
    print("  contacted today   :", crm.contacted_today())


def cmd_find(args):
    from autobot.worker import discover
    cfg = configmod.load()
    crm = CRM()
    q = None
    if "--query" in args:
        q = args[args.index("--query") + 1]
    try:
        res = discover(cfg, crm, q)
    except Exception as e:  # noqa: BLE001
        print("FINDER NOT READY:", e)
        return
    print(res)
    render(crm)


def cmd_send(args):
    cfg = configmod.load()
    crm = CRM()
    ch = build_channel(cfg.first_contact_channel, cfg, live=cfg.is_live)
    ok, why = ch.validate_ready()
    print(f"channel={getattr(ch,'name','?')} ready={ok} ({why})")
    rep = run_queue(crm, ch, cfg)
    for ln in rep.lines:
        print(" ", ln)
    print(f"attempted={rep.attempted} sent={rep.sent} simulated={rep.simulated} "
          f"skipped={rep.skipped} blocked={rep.blocked} errors={rep.errors}")
    render(crm)


def cmd_cycle(args):
    from autobot.worker import cycle
    out = cycle()
    import json
    print(json.dumps(out, ensure_ascii=False, indent=2))


def cmd_dashboard(args):
    print(render(CRM())[:800])


def cmd_reply(args):
    if len(args) < 2:
        print('usage: python run.py reply "<company>" "<client text>"')
        return
    from autobot.classify import classify
    company, text = args[0], args[1]
    crm = CRM()
    r = crm.get(company)
    if not r:
        print("lead not found:", company)
        return
    rt = classify(text)
    crm.record_reply(company, text, rt)
    crm.save()
    render(crm)
    print(f"{company}: classified {rt}. research: {r.get('reason_for_outreach','')}")
    print("Next: assistant pulls this lead's research and drafts ONE short reply "
          "(config/settings.md 'Когда владелец присылает ответ клиента').")


def cmd_sent(args):
    if not args:
        print('usage: python run.py sent "<company>"')
        return
    crm = CRM()
    r = crm.get(args[0])
    if not r:
        print("lead not found:", args[0])
        return
    crm.mark_contacted(r["company_name"], r.get("first_message", ""), "whatsapp_desktop_assisted")
    crm.save()
    render(crm)
    print(f'{r["company_name"]} -> CONTACTED')


def cmd_outreach(args):
    from autobot.outreach_assist import run
    limit = None
    only = None
    if "--limit" in args:
        limit = int(args[args.index("--limit") + 1])
    if "--only" in args:
        only = [s for s in args[args.index("--only") + 1].split(",") if s.strip()]
    run(dry="--dry" in args, limit=limit, only=only)


def cmd_inbox(args):
    from autobot.inbox import run
    for res in run():
        print(res)


def cmd_migrate(args):
    from autobot.migrate import migrate
    migrate()


def _opt(args, name, default=None):
    return args[args.index(name) + 1] if name in args else default


def cmd_harvest(args):
    from autobot.datadir import data_dir, describe
    from autobot.draftqueue import import_csv
    from autobot.sources_osm import CITIES, harvest
    print("data dir:", describe())
    if "--csv" in args:
        print("imported rows:", import_csv(Path(_opt(args, "--csv"))))
        return
    cities = _opt(args, "--cities", "Алматы")
    cities = list(CITIES) if cities == "all" else [c.strip() for c in cities.split(",") if c.strip()]
    bad = [c for c in cities if c not in CITIES]
    if bad:
        print("unknown cities:", bad, "| known:", ", ".join(CITIES))
        return
    print(harvest(cities, data_dir() / "harvest"))


def cmd_audit(args):
    from autobot.audit import audit_many
    from autobot.datadir import data_dir
    from autobot.sources_osm import load_harvest
    d = data_dir()
    limit = int(_opt(args, "--limit", 0)) or None
    print(audit_many(load_harvest(d / "harvest"), d / "audits.jsonl", limit=limit))


def cmd_draft(args):
    from autobot.draftqueue import build_queue
    limit = int(_opt(args, "--limit", 0)) or None
    res = build_queue(configmod.load(), limit=limit)
    print(res)
    print("DRY-RUN: nothing was sent. Review the .md, then `promote` ONLY on the owner's word.")


def cmd_optout(args):
    from autobot import optout
    if args[:1] == ["add"] and len(args) > 1:
        print("added:", optout.add(*args[1:]))
    else:
        print(sorted(optout.load()) or "opt-out list is empty (usage: optout add <phone|email|domain>)")


def cmd_promote(args):
    from autobot.draftqueue import promote
    if not args:
        print("usage: python run.py promote <draft_id> [<draft_id> ...]   (owner's word required)")
        return
    out = promote(args)
    render(CRM())
    print(out)


def cmd_report(args):
    from autobot.report import render as render_report
    print(render_report(CRM()))


def cmd_phone(args):
    from autobot.datadir import data_dir
    from autobot.phone_pack import build
    out = data_dir() / "phone_batch.html"
    print(build(configmod.load(), out), "cards ->", out)


def cmd_wa(args):
    from autobot import wa_queue, wa_sender
    from autobot.wa_db import STATUS_RU, WaDB
    sub = args[0] if args else "status"
    cfg = configmod.load()
    st = wa_sender.settings(cfg.raw)
    db = WaDB()
    try:
        if sub == "import":
            print(db.import_history())
        elif sub == "analyze":
            print(wa_queue.render_analysis(wa_queue.analyse_history(db)))
        elif sub == "queue":
            print(wa_queue.build_queue(db))
        elif sub == "status":
            print("ledger:", db.path)
            print({STATUS_RU.get(k, k): v for k, v in db.counts().items()})
            print("sent today:", db.sent_today(), "/", st["daily_limit"], "| live flags:",
                  st["enabled"] is True and st["live_sending"] is True, "| halted:", db.get_state("halted") or "no")
        elif sub == "board":
            from datetime import datetime, timedelta, timezone
            rows = db.con.execute("SELECT * FROM outreach WHERE channel='whatsapp' ORDER BY company").fetchall()
            now = datetime.now(timezone.utc)

            def bucket(r):
                if r["status"] == "replied":
                    return "1. ОТВЕТИЛИ (нужен владелец)"
                if r["status"] == "sent":
                    try:
                        age = now - datetime.fromisoformat(r["sent_at"].replace("Z", "+00:00"))
                    except ValueError:
                        age = timedelta(0)
                    return "3. НАПИСАЛИ, ИГНОР (5+ дней)" if age > timedelta(days=5) else "2. НАПИСАЛИ, ЖДЁМ ОТВЕТА"
                return {"queued": "0. ЕЩЁ НЕ ПИСАЛИ (в очереди)", "optout": "5. НЕ ПИСАТЬ", "no_whatsapp": "5. НЕТ WHATSAPP",
                        "failed": "4. ОШИБКА", "sending": "4. ОШИБКА"}.get(r["status"], "6. ПРОЧЕЕ")
            groups = {}
            for r in rows:
                groups.setdefault(bucket(r), []).append(r)
            out = ["# Доска WhatsApp-рассылки", f"обновлено {datetime.now(wa_sender.ALMATY):%d.%m.%Y %H:%M} (Алматы)", ""]
            for g in sorted(groups):
                out.append(f"## {g} ({len(groups[g])})")
                for r in groups[g]:
                    line = f"- {r['company']} | +{r['phone']} | написали {r['sent_at'][:16] or '-'}"
                    if r["analysis"]:
                        line += f" | сайт: {r['analysis']}"
                    if r["reply_text"]:
                        line += f" | ОТВЕТ ({r['reply_at'][:16]}): {r['reply_text'][:120]!r}"
                    out.append(line)
                out.append("")
            target = Path(wa_sender.data_dir()) / "WA_BOARD.md"
            target.write_text(chr(10).join(out), encoding="utf-8")
            print(chr(10).join(out[:60]))
            print(chr(10) + "файл:", target)
        elif sub == "daily":
            # entry point of the scheduled task: cheap pre-checks BEFORE a browser is opened, never silent on failure
            import traceback
            notify = wa_sender.make_notifier(st, Path(__file__).resolve().parent)
            now = wa_sender.datetime.now(wa_sender.ALMATY)
            print(f"[{now:%Y-%m-%d %H:%M}] daily start")
            why = wa_sender.gate(db, st, now)
            if st["enabled"] is not True or st["live_sending"] is not True:
                why = "боевая отправка выключена в config.yaml"
            elif not why and not db.by_status("queued"):
                why = "очередь пуста"
            if why:
                print("nothing to do:", why)
                if why.startswith(("остановлено", "застряла")) and db.get_state("alerted") != why:
                    db.set_state("alerted", why)
                    notify("⛔ WhatsApp-рассылка не стартовала: " + why)
            else:
                driver = None
                try:
                    driver = wa_sender.PlaywrightDriver(st)
                    res = wa_sender.run_session(db, st, driver, live=True, notify=notify)
                    print(res)
                    if not res.get("sent") and res.get("stopped") and "лимит" not in res["stopped"] and "очередь пуста" not in res["stopped"]                             and not wa_sender.window_problem(st, wa_sender.datetime.now(wa_sender.ALMATY)):
                        notify("⚠️ WhatsApp-рассылка: ничего не отправлено. Причина: " + res["stopped"])
                    if db.get_state("checked_day") != f"{now:%Y-%m-%d}" and now.hour >= 12 and not db.get_state("halted"):
                        db.set_state("checked_day", f"{now:%Y-%m-%d}")
                        print("replies:", wa_sender.check_replies(db, st, driver, notify, now=now))
                except Exception as e:
                    print(traceback.format_exc())
                    notify(f"⛔ WhatsApp-рассылка упала при запуске: {type(e).__name__}: {str(e)[:200]}. Следующая попытка через час.")
                finally:
                    if driver:
                        try:
                            driver.close()
                        except Exception:
                            pass
        elif sub == "watchdog":
            now = wa_sender.datetime.now(wa_sender.ALMATY)
            notify = wa_sender.make_notifier(st, Path(__file__).resolve().parent)
            if wa_sender.window_problem(st, now) or not db.by_status("queued"):
                print("watchdog: nothing expected now")
            elif db.sent_today(now) == 0:
                msg = "⚠️ WhatsApp-рассылка: к " + f"{now:%H:%M}" + " ничего не отправлено, хотя очередь есть. " + (
                    "Причина: остановлено, " + db.get_state("halted") if db.get_state("halted") else "Смотри wa_daily.log в папке данных")
                print(msg)
                notify(msg)
            else:
                print("watchdog ok: sent today", db.sent_today(now))
        elif sub == "resume":
            db.set_state("halted", "")
            print("halt lifted")
        elif sub == "selftest":
            phone = wa_sender.norm_phone(args[1]) if len(args) > 1 else ""
            if not phone or "--live" not in args:
                print("usage: python run.py wa selftest <your phone, e.g. 77001234567> --live  (sends ONE message to that number)")
            else:
                driver = wa_sender.PlaywrightDriver(st | ({"headless": True} if "--headless" in args else {}))
                try:
                    r = driver.send(phone, "Тест: проверка отправки. Это сообщение самому себе, отвечать не нужно.")
                    print(r)
                finally:
                    driver.close()
        elif sub in ("run", "check", "login"):
            live = "--live" in args or sub != "run"
            driver = None
            if sub == "login" or (live and sub != "run") or (sub == "run" and "--live" in args):
                driver = wa_sender.PlaywrightDriver(st)
            try:
                if sub == "login":
                    print("logged in" if driver.login() else "login timed out")
                elif sub == "check":
                    if wa_sender.process_running(st["skip_if_process"]):
                        print("Dota is running, not touching the browser")
                    else:
                        n = wa_sender.check_replies(db, st, driver, wa_sender.make_notifier(st, Path(__file__).resolve().parent),
                                                    now=wa_sender.datetime.now(wa_sender.ALMATY))
                        print("new replies:", n)
                else:
                    notify = wa_sender.make_notifier(st, Path(__file__).resolve().parent) if "--live" in args else (lambda t: False)
                    print(wa_sender.run_session(db, st, driver, live="--live" in args, notify=notify))
            finally:
                if driver:
                    driver.close()
        else:
            print(__doc__)
    finally:
        db.close()


CMDS = {"phone": cmd_phone, "report": cmd_report, "status": cmd_status, "find": cmd_find, "send": cmd_send, "cycle": cmd_cycle,
        "dashboard": cmd_dashboard, "reply": cmd_reply, "migrate": cmd_migrate,
        "outreach": cmd_outreach, "inbox": cmd_inbox, "sent": cmd_sent,
        "harvest": cmd_harvest, "audit": cmd_audit, "draft": cmd_draft,
        "optout": cmd_optout, "promote": cmd_promote, "wa": cmd_wa}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in CMDS:
        print(__doc__)
        sys.exit(0)
    CMDS[sys.argv[1]](sys.argv[2:])
