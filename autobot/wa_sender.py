"""Outbound WhatsApp sender (WhatsApp Web in the owner's own Edge profile) with hard safety rails.

SAFETY MODEL (read this before changing anything):
  * dry-run is the default. A real send needs ALL of: wa_outbound.enabled, wa_outbound.live_sending == true in
    config.yaml AND `--live` on the command line. the owner's word «го» is what flips the flag.
  * only ledger rows with status `queued` are ever sent; the row is flipped to `sending` BEFORE the send and
    never auto-retried (a row stuck in `sending` halts everything: we cannot know if it went out).
  * any error / logged-out / ban text / unconfirmed send => status `failed`, global HALT (state `halted`) until
    a human runs `wa resume`. Invalid numbers are marked `no_whatsapp`; 3 in a row also halts.
  * daily limit, 10:00-19:00 Almaty, no Sundays, random 2-5 min pauses, nothing while dota2.exe runs.
  * a person who replied (or opted out) is never written to again: reply check runs before every session.
The browser part is isolated behind `Driver`, so all rules above are tested offline with a fake driver.
"""
from __future__ import annotations

import random
import re
import subprocess
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote

from . import optout
from .classify import classify
from .datadir import data_dir
from .wa_db import ALMATY, STATUS_RU, WaDB, norm_phone

DEFAULTS = {
    "enabled": False, "live_sending": False, "daily_limit": 15, "first_day_limit": 10,
    "pause_min_seconds": 120, "pause_max_seconds": 300,
    "window_start": "10:00", "window_end": "19:00", "skip_sundays": True,
    "skip_if_process": ["dota2.exe"], "browser_channel": "msedge", "profile_dir": "",
    "headless": False, "max_invalid_in_row": 3, "reply_check_days": 14, "reply_check_max": 25, "notify_telegram": True,
}


def settings(cfg_raw: dict) -> dict:
    return DEFAULTS | ((cfg_raw or {}).get("wa_outbound") or {})


@dataclass
class SendResult:
    code: str          # sent | invalid | logged_out | blocked | error
    detail: str = ""


class Driver(ABC):
    @abstractmethod
    def send(self, phone: str, text: str) -> SendResult: ...

    @abstractmethod
    def latest_incoming(self, phone: str) -> str | None:
        """Text of the newest incoming message in the chat, None if the person never wrote. Raises on trouble."""

    def close(self) -> None:
        pass


# ---------------------------------------------------------------- guards (pure functions, unit-tested)
def _hm(s: str) -> tuple[int, int]:
    h, m = s.split(":")
    return int(h), int(m)


def window_problem(st: dict, now: datetime) -> str:
    """'' when sending is allowed right now, else the reason in Russian."""
    now = now.astimezone(ALMATY)
    if st["skip_sundays"] and now.weekday() == 6:
        return "воскресенье: у бизнеса выходной"
    (h0, m0), (h1, m1) = _hm(st["window_start"]), _hm(st["window_end"])
    t = now.hour * 60 + now.minute
    if not (h0 * 60 + m0 <= t < h1 * 60 + m1):
        return f"вне окна {st['window_start']}-{st['window_end']} по Алматы (сейчас {now:%H:%M})"
    return ""


def process_running(names: list[str]) -> str:
    """Name of the first running process from `names`, '' if none (or if the check itself is impossible)."""
    if not names:
        return ""
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                             timeout=15, encoding="cp866", errors="replace").stdout.lower()
    except Exception:
        return ""
    for n in names:
        if f'"{n.lower()}"' in out:
            return n
    return ""


def day_limit(db: WaDB, st: dict, now: datetime) -> int:
    """First live day is capped lower (ramp-up), later days use daily_limit."""
    first = db.get_state("first_live_day")
    today = now.astimezone(ALMATY).date().isoformat()
    if not first or first == today:
        return min(int(st["daily_limit"]), int(st["first_day_limit"]))
    return int(st["daily_limit"])


def gate(db: WaDB, st: dict, now: datetime, running=process_running) -> str:
    """Everything that must be true before ANY live send. '' = go."""
    halted = db.get_state("halted")
    if halted:
        return f"остановлено: {halted}. Разберись и запусти `python run.py wa resume`"
    stuck = db.by_status("sending")
    if stuck:
        return f"«{stuck[0]['company']}» застряла в статусе «отправляется»: неизвестно, ушло ли. Проверь чат руками и поставь статус"
    why = window_problem(st, now)
    if why:
        return why
    p = running(st["skip_if_process"])
    if p:
        return f"запущен {p}: ты играешь, не мешаю"
    lim = day_limit(db, st, now)
    if db.sent_today(now) >= lim:
        return f"дневной лимит {lim} уже выбран"
    return ""


def pause_seconds(st: dict, rng: random.Random) -> int:
    return rng.randint(int(st["pause_min_seconds"]), int(st["pause_max_seconds"]))


# ---------------------------------------------------------------- notifications (optional Telegram ping, token read at run time)
def make_notifier(st: dict, root: Path):
    if not st["notify_telegram"]:
        return lambda text: False
    try:
        import yaml
        from orderbot.notify import Telegram
        cfg = yaml.safe_load((root / "orderbot" / "orderbot.yaml").read_text(encoding="utf-8"))
        tg = Telegram(cfg)
    except Exception:
        return lambda text: False
    return lambda text: tg.send(text) if tg.ready else False


# ---------------------------------------------------------------- replies
def check_replies(db: WaDB, st: dict, driver: Driver, notify, *, now: datetime, sleep=time.sleep, rng=None,
                  log=print) -> int:
    """Looks into chats of people we wrote to and who have not answered yet. A reply => status `replied`,
    autosend to them stops for good, the owner gets a Telegram ping. Returns the number of new replies."""
    rng = rng or random.Random()
    since = (now - timedelta(days=int(st["reply_check_days"]))).isoformat()
    rows = [r for r in db.by_status("sent") if r["phone"] and r["sent_at"] >= since]
    rows = rows[-int(st["reply_check_max"]):]
    found = 0
    for r in rows:
        text = driver.latest_incoming(r["phone"])
        sleep(rng.uniform(3, 8))
        if not text:
            continue
        rtype = classify(text)
        db.mark_replied(r["id"], text, rtype)
        if optout.wants_stop(text) or rtype == "NOT_INTERESTED":
            optout.add(r["phone"])
        found += 1
        log(f"ответил: {r['company']}: {text[:80]!r} [{rtype}]")
        if notify(f"💬 Ответ в WhatsApp: {r['company']} (+{r['phone']})\n"
                  f"«{text[:300]}»\nТип: {rtype}. Автоотправка этому человеку остановлена, пиши сам."):
            db.update(r["id"], notified=1)
    return found


# ---------------------------------------------------------------- session
def run_session(db: WaDB, st: dict, driver: Driver | None, *, live: bool, now_fn=lambda: datetime.now(ALMATY),
                sleep=time.sleep, running=process_running, notify=lambda t: False, rng=None, log=print) -> dict:
    """One sending session. With live=False NOTHING is touched: the plan is only printed (dry-run)."""
    rng = rng or random.Random()
    res = {"mode": "live" if live else "dry-run", "sent": 0, "no_whatsapp": 0, "replies": 0, "stopped": ""}
    queued = db.by_status("queued")
    if not live:
        left = max(0, day_limit(db, st, now_fn()) - db.sent_today(now_fn()))
        why = window_problem(st, now_fn())
        log(f"DRY-RUN: в очереди {len(queued)}, сегодня можно ещё {left}. "
            f"{'Сейчас отправка была бы запрещена: ' + why if why else 'Окно отправки открыто.'}")
        for r in queued[:left]:
            log(f"  [{r['variant']}] {r['company']} +{r['phone']}\n    {r['text']}")
        res["planned"] = min(left, len(queued))
        return res
    if not (st["enabled"] is True and st["live_sending"] is True):
        res["stopped"] = "в config.yaml wa_outbound.enabled/live_sending не true: боевая отправка выключена"
        return res
    why = gate(db, st, now_fn(), running)
    if why:
        res["stopped"] = why
        return res
    if driver is None:
        res["stopped"] = "нет драйвера браузера"
        return res

    def halt(reason: str, oid: int | None = None) -> None:
        db.set_state("halted", reason[:300])
        db.event(oid, "halt", reason)
        res["stopped"] = reason
        notify(f"⛔ Рассылка WhatsApp остановлена: {reason}\nПосле разбора: python run.py wa resume")

    try:
        res["replies"] = check_replies(db, st, driver, notify, now=now_fn(), sleep=sleep, rng=rng, log=log)
    except Exception as e:                                          # any error while looking into chats = stop
        halt(f"ошибка при проверке ответов: {type(e).__name__}: {e}")
        return res

    invalid_row = 0
    first = True
    while True:
        why = gate(db, st, now_fn(), running)
        if why:
            res["stopped"] = res["stopped"] or why
            break
        row = next(iter(db.by_status("queued")), None)
        if row is None:
            res["stopped"] = res["stopped"] or "очередь пуста"
            break
        # last-moment guards: ledger duplicate / opt-out / someone else already wrote this number
        if optout.is_blocked(phone=row["phone"]):
            db.update(row["id"], status="optout", error="в списке «не писать»")
            continue
        if not first or db.last_sent_at():
            wait = pause_seconds(st, rng)
            last = db.last_sent_at()
            if last and first:                                      # new session shortly after the previous one
                wait = max(0, wait - int((now_fn() - last).total_seconds()))
            if wait:
                log(f"пауза {wait} с…")
                sleep(wait)
            why = gate(db, st, now_fn(), running)                    # window/dota may have changed while we slept
            if why:
                res["stopped"] = why
                break
        first = False
        db.update(row["id"], status="sending", error="")
        try:
            r = driver.send(row["phone"], row["text"])
        except Exception as e:
            r = SendResult("error", f"{type(e).__name__}: {e}")
        if r.code == "sent":
            db.update(row["id"], status="sent", sent_at=now_fn().isoformat(timespec="seconds"), error="")
            db.event(row["id"], "sent", row["variant"])
            if not db.get_state("first_live_day"):
                db.set_state("first_live_day", now_fn().astimezone(ALMATY).date().isoformat())
            res["sent"] += 1
            invalid_row = 0
            log(f"отправлено: {row['company']} +{row['phone']} [{row['variant']}]")
        elif r.code == "invalid":
            db.update(row["id"], status="no_whatsapp", error=r.detail)
            res["no_whatsapp"] += 1
            invalid_row += 1
            log(f"нет WhatsApp: {row['company']} +{row['phone']}")
            if invalid_row >= int(st["max_invalid_in_row"]):
                halt(f"{invalid_row} номера подряд без WhatsApp: похоже на сбой или ограничение", row["id"])
                break
        else:
            db.update(row["id"], status="failed", error=f"{r.code}: {r.detail}"[:300])
            halt(f"{r.code}: {r.detail}", row["id"])
            break
    return res


# ---------------------------------------------------------------- Playwright driver (real WhatsApp Web)
BAN_RX = re.compile(r"(аккаунт.{0,40}заблок|номер.{0,40}заблок|account.{0,40}(banned|blocked)|temporarily banned)", re.I)
BAN_DIALOG_RX = re.compile(BAN_RX.pattern + r"|too many (messages|attempts)|слишком много|spam|спам", re.I)
INVALID_RX = re.compile(r"(недействител|не зарегистрирован|phone number shared via url is invalid|"
                        r"isn.t on whatsapp|not on whatsapp)", re.I)
PENDING_RX = re.compile(r"ожидан|pending|clock|отправляется", re.I)
DIALOG_SEL ='[role="dialog"], [data-animate-modal-popup="true"]'
COMPOSE = ['footer div[contenteditable="true"]', 'div[contenteditable="true"][data-tab="10"]',
           '[data-testid="conversation-compose-box-input"]']


class PlaywrightDriver(Driver):
    """WhatsApp Web in a persistent Edge profile (login by QR once, `wa login`). Not testable without a logged-in
    account: the first live run must be ONE supervised message."""

    def __init__(self, st: dict, headless: bool = False):
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        profile = Path(st["profile_dir"]) if st["profile_dir"] else data_dir() / "wa_profile"
        profile.mkdir(parents=True, exist_ok=True)
        self.ctx = self._pw.chromium.launch_persistent_context(
            str(profile), channel=st["browser_channel"], headless=bool(st.get("headless", headless)), viewport={"width": 1200, "height": 800},
            args=["--disable-blink-features=AutomationControlled"], locale="ru-RU")
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()

    def close(self) -> None:
        try:
            self.ctx.close()
        finally:
            self._pw.stop()

    # -- helpers
    def _state(self, timeout_ms: int = 300000) -> str:
        """compose | invalid | logged_out | blocked | timeout. WhatsApp Web redirects and re-syncs history after a cold
        start (up to a few minutes): navigation errors are not failures, we just keep looking until the deadline."""
        deadline = time.time() + timeout_ms / 1000
        while time.time() < deadline:
            try:
                for sel in COMPOSE:
                    if self.page.query_selector(sel):
                        return "compose"
                if self.page.query_selector('canvas[aria-label*="QR" i], div[data-ref]'):
                    return "logged_out"
                dialogs = " ".join(d.inner_text() for d in self.page.query_selector_all(DIALOG_SEL))
                body = self.page.inner_text("body") if self.page.query_selector("body") else ""
                if BAN_DIALOG_RX.search(dialogs) or BAN_RX.search(body):
                    return "blocked"
                if INVALID_RX.search(dialogs):
                    return "invalid"
            except Exception as e:                                  # page navigating / context destroyed: retry
                if "closed" in str(e).lower() and "target" in str(e).lower():
                    raise
            time.sleep(1.5)
        return "timeout"

    def login(self, wait_s: int = 300) -> bool:
        self.page.goto("https://web.whatsapp.com/", wait_until="domcontentloaded")
        deadline = time.time() + wait_s
        while time.time() < deadline:
            if self.page.query_selector('#pane-side, [data-testid="chat-list"]'):
                return True
            time.sleep(2)
        return False

    def _open(self, url: str, attempts: int = 2) -> str:
        """Open a chat and wait for the compose box (a cold WhatsApp Web start can sync for minutes). On a timeout the
        page is reloaded once; the load time is logged. Never raises just because the page is slow."""
        s = "timeout"
        for n in range(1, attempts + 1):
            t0 = time.time()
            try:
                self.page.goto(url, wait_until="domcontentloaded", timeout=120000)
            except Exception as e:
                print(f"[wa] goto attempt {n}: {type(e).__name__}")
            s = self._state(300000 if n == 1 else 180000)
            print(f"[wa] chat load attempt {n}: {s} in {time.time() - t0:.0f}s")
            if s != "timeout":
                break
        return s

    def send(self, phone: str, text: str) -> SendResult:
        s = self._open(f"https://web.whatsapp.com/send?phone={phone}&text={quote(text)}")
        if s != "compose":
            return SendResult({"invalid": "invalid", "logged_out": "logged_out", "blocked": "blocked"}.get(s, "error"),
                              f"состояние страницы: {s}")
        box = next(self.page.query_selector(sel) for sel in COMPOSE if self.page.query_selector(sel))
        typed = (box.inner_text() or "").strip()
        probe = text[:25]
        if probe not in typed:
            return SendResult("error", "текст не подставился в поле ввода")
        before = {m["id"] for m in self._messages(out_only=True)}
        time.sleep(random.uniform(1.5, 3.5))
        self.page.keyboard.press("Enter")
        deadline = time.time() + 40
        while time.time() < deadline:
            try:
                outs = self._messages(out_only=True)
            except Exception:                                      # transient DOM/navigation error: look again
                time.sleep(1)
                continue
            fresh = [m for m in outs if m["id"] not in before and probe in m["text"]]   # ids, not counts: old rows get virtualized away
            if fresh:
                status = fresh[-1]["status"].strip().lower()
                if status and not PENDING_RX.search(status):
                    return SendResult("sent", status)
            dialogs = " ".join(d.inner_text() for d in self.page.query_selector_all(DIALOG_SEL))
            if BAN_DIALOG_RX.search(dialogs) or BAN_RX.search(self.page.inner_text("body")):
                return SendResult("blocked", "после отправки появился текст про блокировку")
            time.sleep(1)
        return SendResult("error", "отправка не подтверждена (нет галочки)")

    def latest_incoming(self, phone: str) -> str | None:
        s = self._open(f"https://web.whatsapp.com/send?phone={phone}")
        if s == "invalid":
            return None
        if s != "compose":
            raise RuntimeError(f"не удалось открыть чат: {s}")
        ins = [m for m in self._messages() if not m["out"]]
        return (ins[-1]["text"] or "").strip() if ins else None

    def _messages(self, out_only: bool = False) -> list[dict]:
        """Chat bubbles in order: {out, text, status}. Current markup: ids are '3EB...' (no true_/false_ prefix),
        own messages carry aria-label 'Вы:'/'You:', and the tick state is an aria-label (Отправлено/Доставлено/Прочитано)."""
        rows = self.page.evaluate("""() => [...document.querySelectorAll('[data-id]')].map(r => {
            const t = r.querySelector('[data-testid="selectable-text"]');
            if (!t) return null;
            const who = r.querySelector('span[aria-label$=":"]');
            const lab = who ? who.getAttribute('aria-label').trim() : '';
            const out = /^(вы|you)\\s*:$/i.test(lab) || !!r.querySelector('[data-icon="tail-out"]');
            const st = [...r.querySelectorAll('[aria-label]')].map(e => e.getAttribute('aria-label')).filter(a => a && !/:\\s*$/.test(a));
            return {id: r.getAttribute('data-id'), out: out, text: t.innerText || '', status: st.length ? st[st.length - 1] : ''};
        }).filter(Boolean)""")
        return [m for m in rows if m["out"]] if out_only else rows
