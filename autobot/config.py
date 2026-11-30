"""Config + secret loading and readiness reporting."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent


def _load_env(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            env[k.strip()] = v.strip()
    # real environment overrides file
    for k in ("TWOGIS_API_KEY", "SMTP_USER", "SMTP_PASS", "WHATSAPP_ACCESS_TOKEN"):
        if os.environ.get(k):
            env[k] = os.environ[k]
    return env


@dataclass
class Config:
    raw: dict[str, Any]
    env: dict[str, str] = field(default_factory=dict)

    # --- convenience accessors ---
    @property
    def mode(self) -> str:
        return str(self.raw.get("mode", "dry_run")).lower()

    @property
    def live_authorized(self) -> bool:
        return self.raw.get("i_authorize_live_sending", False) is True

    @property
    def is_live(self) -> bool:
        return self.mode == "live" and self.live_authorized

    @property
    def geo(self) -> dict[str, Any]:
        return self.raw.get("geo", {})

    @property
    def queries(self) -> list[str]:
        return list(self.raw.get("search_queries", []))

    @property
    def qualify(self) -> dict[str, Any]:
        return self.raw.get("qualify", {})

    @property
    def limits(self) -> dict[str, Any]:
        return self.raw.get("limits", {})

    @property
    def first_contact_channel(self) -> str:
        return str(self.raw.get("first_contact", {}).get("channel", "none")).lower()

    def channel_cfg(self, name: str) -> dict[str, Any]:
        return self.raw.get("channels", {}).get(name, {})

    # --- readiness ---
    def finder_ready(self) -> tuple[bool, str]:
        if self.env.get("TWOGIS_API_KEY"):
            return True, "2GIS API key present"
        return False, "missing TWOGIS_API_KEY in .env (free demo key at platform.2gis.com)"

    def email_ready(self) -> tuple[bool, str]:
        c = self.channel_cfg("email_smtp")
        missing = [k for k in ("host", "from_email", "from_name", "physical_address") if not c.get(k)]
        if not self.env.get("SMTP_USER") or not self.env.get("SMTP_PASS"):
            missing.append("SMTP_USER/SMTP_PASS (.env)")
        if missing:
            return False, "email channel not configured: " + ", ".join(missing)
        return True, "email channel configured"

    def whatsapp_ready(self) -> tuple[bool, str]:
        c = self.channel_cfg("whatsapp_cloud")
        missing = [k for k in ("phone_number_id", "template_name") if not c.get(k)]
        if not self.env.get("WHATSAPP_ACCESS_TOKEN"):
            missing.append("WHATSAPP_ACCESS_TOKEN (.env)")
        if missing:
            return False, "whatsapp channel not configured: " + ", ".join(missing)
        return True, "whatsapp channel configured (post-opt-in use only)"


def load(config_path: str | Path | None = None) -> Config:
    p = Path(config_path) if config_path else ROOT / "config.yaml"
    if not p.exists():
        example = ROOT / "config.example.yaml"
        raw = yaml.safe_load(example.read_text(encoding="utf-8")) if example.exists() else {}
        cfg = Config(raw=raw or {}, env=_load_env(ROOT / ".env"))
        cfg._using_example = True  # type: ignore[attr-defined]
        return cfg
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    return Config(raw=raw, env=_load_env(ROOT / ".env"))
