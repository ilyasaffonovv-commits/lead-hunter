"""First-run setup for Lead Hunter. Standard library only. START.bat runs it, then opens the menu.

It creates the virtual environment, installs the packages, asks for your name and prices (they go into
the message texts), an optional 2GIS key, and writes config.yaml and .env.

Flags: --reset (ask again)  --no-install  --no-menu  --menu (text menu instead of window)  --lang ru|en
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENV = ROOT / ".env"
CONFIG = ROOT / "config.yaml"
EXAMPLE = ROOT / "config.example.yaml"
if os.name == "nt":
    VENV_PY = ROOT / "venv" / "Scripts" / "python.exe"
else:
    VENV_PY = ROOT / "venv" / "bin" / "python"

T = {
    "ru": {
        "title": "Lead Hunter: первая настройка",
        "py_old": "Нужен Python 3.10 или новее. Сейчас: {v}.",
        "venv": "Создаю окружение (один раз)...",
        "pip": "Ставлю пакеты (пара минут)...",
        "pip_fail": "Пакеты не поставились. Проверь интернет и запусти START.bat ещё раз.",
        "have": "Настройки уже есть. Чтобы задать заново: START.bat --reset",
        "name_q": "Как тебя зовут? Это имя попадёт в сообщения клиентам. Enter = оставить заглушку [ИМЯ]",
        "prices_q": "Твои цены одной строкой, например: лендинг от 150 000 ₸, сайт от 300 000 ₸. Enter = оставить XX/YY",
        "key_q": "Ключ 2GIS (по желанию). Без него поиск идёт бесплатно через OpenStreetMap. Enter = пропустить",
        "saved": "Готово: настройки сохранены (config.yaml, .env). Ничего не отправляется само: режим dry-run.",
    },
    "en": {
        "title": "Lead Hunter: first-time setup",
        "py_old": "Python 3.10 or newer is required. You have: {v}.",
        "venv": "Creating the environment (once)...",
        "pip": "Installing packages (a couple of minutes)...",
        "pip_fail": "Package install failed. Check your internet and run START.bat again.",
        "have": "Settings already exist. To redo them: START.bat --reset",
        "name_q": "Your name. It goes into the messages to clients. Enter = keep the placeholder [ИМЯ]",
        "prices_q": "Your prices in one line, e.g.: landing from 150 000 ₸, site from 300 000 ₸. Enter = keep XX/YY",
        "key_q": "2GIS API key (optional). Without it the search is free through OpenStreetMap. Enter = skip",
        "saved": "Done: settings saved (config.yaml, .env). Nothing is sent by itself: dry-run mode.",
    },
}
L = T["en"]


def ask(key: str) -> str:
    try:
        return input(L[key] + ": ").strip()
    except EOFError:
        sys.exit(1)


def pick_language(argv: list[str]) -> str:
    if "--lang" in argv:
        i = argv.index("--lang")
        if i + 1 < len(argv) and argv[i + 1] in T:
            return argv[i + 1]
    try:
        a = input("Language / Язык:  1 = English,  2 = Русский  [1/2]: ").strip()
    except EOFError:
        sys.exit(1)
    return "ru" if a == "2" else "en"


def ensure_venv() -> None:
    if not VENV_PY.exists():
        print(L["venv"])
        subprocess.check_call([sys.executable, "-m", "venv", str(ROOT / "venv")])
    marker = ROOT / "venv" / ".deps_ok"
    req = ROOT / "requirements.txt"
    stamp = str(req.stat().st_mtime_ns)
    if marker.exists() and marker.read_text() == stamp:
        return
    print(L["pip"])
    rc = subprocess.call([str(VENV_PY), "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", str(req)])
    if rc != 0:
        print(L["pip_fail"])
        sys.exit(1)
    marker.write_text(stamp)


def yaml_quote(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def write_config(name: str, prices: str) -> None:
    text = EXAMPLE.read_text(encoding="utf-8")
    text = re.sub(r"(?m)^(  name: ).*$", lambda m: m.group(1) + yaml_quote(name), text)
    text = re.sub(r"(?m)^(  prices: ).*$", lambda m: m.group(1) + yaml_quote(prices), text)
    CONFIG.write_text(text, encoding="utf-8")


def write_env(key: str) -> None:
    lines = ENV.read_text(encoding="utf-8").splitlines() if ENV.exists() else []
    lines = [x for x in lines if not x.startswith("TWOGIS_API_KEY=")]
    if key:
        lines.append("TWOGIS_API_KEY=" + key)
    ENV.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def main(argv: list[str]) -> int:
    global L
    os.chdir(ROOT)
    L = T[pick_language(argv)]
    print("\n=== " + L["title"] + " ===\n")
    if sys.version_info < (3, 10):
        print(L["py_old"].format(v=sys.version.split()[0]))
        return 1
    if "--no-install" not in argv:
        ensure_venv()
    if CONFIG.exists() and "--reset" not in argv:
        print(L["have"])
    else:
        name = ask("name_q")
        prices = ask("prices_q")
        key = ask("key_q")
        write_config(name, prices)
        write_env(key)
        print(L["saved"])
    if "--no-menu" in argv:
        return 0
    lang = "ru" if L is T["ru"] else "en"
    py = str(VENV_PY) if VENV_PY.exists() else sys.executable
    has_tk = subprocess.call([py, "-c", "import tkinter"], stderr=subprocess.DEVNULL) == 0
    ui = "gui.py" if has_tk and "--menu" not in argv else "menu.py"
    return subprocess.call([py, str(ROOT / ui), "--lang", lang])


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(1)
