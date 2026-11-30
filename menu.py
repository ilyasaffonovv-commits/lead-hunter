"""Simple menu for Lead Hunter: pick a number, no commands to remember. Standard library only (calls run.py)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PY = sys.executable

M = {
    "ru": {
        "title": "Lead Hunter: что делаем?",
        "items": [
            "Найти клиентов бесплатно (поиск, проверка сайтов, черновики)",
            "Посмотреть черновики и одобрить нужные",
            "Писать одобренным (WhatsApp откроется, Send жмёшь ты)",
            "Забрать ответы из экспортированных чатов (папка inbox)",
            "Показать состояние и отчёт",
            "Выход",
        ],
        "pick": "Номер",
        "city": "Город (Enter = Алматы)",
        "how_many": "Сколько сайтов проверить? (Enter = 20)",
        "no_drafts": "Черновиков пока нет. Сначала пункт 1.",
        "ask": "Одобрить? [y = да, n = нет, q = закончить]",
        "approved": "Одобрено: {n}",
        "none": "Ничего не одобрено.",
        "wait": "Это займёт несколько минут...",
    },
    "en": {
        "title": "Lead Hunter: what now?",
        "items": [
            "Find clients for free (search, site checks, drafts)",
            "Review drafts and approve the good ones",
            "Write to approved leads (WhatsApp opens, you press Send)",
            "Import replies from exported chats (inbox folder)",
            "Show status and report",
            "Exit",
        ],
        "pick": "Number",
        "city": "City (Enter = Алматы; Kazakh cities only, see README)",
        "how_many": "How many sites to check? (Enter = 20)",
        "no_drafts": "No drafts yet. Do item 1 first.",
        "ask": "Approve? [y = yes, n = no, q = finish]",
        "approved": "Approved: {n}",
        "none": "Nothing approved.",
        "wait": "This takes a few minutes...",
    },
}
L = M["en"]


def run(*args: str) -> int:
    return subprocess.call([PY, str(ROOT / "run.py"), *args], cwd=ROOT)


def data_dir() -> Path:
    out = subprocess.run([PY, "-c", "from autobot.datadir import data_dir; print(data_dir())"],
                         cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    return Path(out.stdout.strip().splitlines()[-1])


def inp(prompt: str, default: str = "") -> str:
    try:
        return input(prompt + ": ").strip() or default
    except EOFError:
        sys.exit(0)


def find_clients() -> None:
    city = inp(L["city"], "Алматы")
    n = inp(L["how_many"], "20")
    print(L["wait"])
    run("harvest", "--cities", city)
    run("audit", "--limit", n)
    run("draft", "--limit", n)


def approve() -> None:
    ledger = data_dir() / "queue" / "drafted.jsonl"
    if not ledger.exists():
        print(L["no_drafts"])
        return
    drafts, seen = [], set()
    for line in ledger.read_text(encoding="utf-8").splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d["id"] not in seen:
            seen.add(d["id"])
            drafts.append(d)
    chosen = []
    for i, d in enumerate(drafts, 1):
        print(f"\n[{i}/{len(drafts)}] {d['company']} ({d.get('city', '')}) {d.get('website') or '-'}")
        for p in d.get("problems", [])[:3]:
            print("  - " + p)
        print("  > " + d["message"])
        a = inp(L["ask"], "n").lower()
        if a.startswith("q"):
            break
        if a.startswith("y") or a.startswith("д"):
            chosen.append(d["id"])
    if chosen:
        run("promote", *chosen)
        print(L["approved"].format(n=len(chosen)))
    else:
        print(L["none"])


def main() -> int:
    global L
    lang = "en"
    if "--lang" in sys.argv:
        i = sys.argv.index("--lang")
        if i + 1 < len(sys.argv) and sys.argv[i + 1] in M:
            lang = sys.argv[i + 1]
    L = M[lang]
    while True:
        print("\n=== " + L["title"] + " ===")
        for i, t in enumerate(L["items"], 1):
            print(f" {i}. {t}")
        c = inp(L["pick"])
        if c == "1":
            find_clients()
        elif c == "2":
            approve()
        elif c == "3":
            run("outreach")
        elif c == "4":
            run("inbox")
        elif c == "5":
            run("status")
            run("report")
        elif c in ("6", "q", "0"):
            return 0


if __name__ == "__main__":
    sys.exit(main())
