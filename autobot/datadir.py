"""Where bulk data lives (harvest, audits, draft queues, opt-out list).

Owner's rule: data goes to D:. If D: is not mounted (external drive unplugged) we fall back to
leads/auto inside the project instead of silently creating a fake D: folder.
Override with env LEAD_DATA_DIR.
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
D_DIR = Path("D:/LEAD_HUNTER_DATA")
FALLBACK = ROOT / "leads" / "auto"


def on_d_drive() -> bool:
    return not os.environ.get("LEAD_DATA_DIR") and Path("D:/").exists()


def data_dir() -> Path:
    override = os.environ.get("LEAD_DATA_DIR")
    d = Path(override) if override else (D_DIR if Path("D:/").exists() else FALLBACK)
    d.mkdir(parents=True, exist_ok=True)
    return d


def describe() -> str:
    d = data_dir()
    if os.environ.get("LEAD_DATA_DIR"):
        return f"{d} (LEAD_DATA_DIR)"
    if d == D_DIR:
        return f"{d} (диск D:)"
    return f"{d} (ВНИМАНИЕ: диск D: не подключён, данные временно в проекте)"
