from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Mapping, Optional

from .guardrails import assert_paper_url

ROOT = Path(__file__).resolve().parents[2]
WATCHLIST_PATH = ROOT / "config" / "watchlist.json"

REQUIRED = [
    "APPS_SCRIPT_URL",
    "APPS_SCRIPT_TOKEN",
    "ALPACA_KEY_ID",
    "ALPACA_SECRET_KEY",
    "ALPACA_BASE_URL",
    "GEMINI_API_KEY",
    "GEMINI_MODEL",
    "MAIL_ADDRESS",
    "MAIL_APP_PASSWORD",
    "REPORT_TO",
    "COMMAND_FROM",
]
SECRET_VARS = [
    "APPS_SCRIPT_URL",
    "APPS_SCRIPT_TOKEN",
    "ALPACA_KEY_ID",
    "ALPACA_SECRET_KEY",
    "GEMINI_API_KEY",
    "MAIL_APP_PASSWORD",
]


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    apps_script_url: str
    apps_script_token: str
    alpaca_key_id: str
    alpaca_secret_key: str
    alpaca_base_url: str
    gemini_api_key: str
    gemini_model: str
    mail_address: str
    mail_app_password: str
    report_to: str
    command_from: str
    sec_contact: str
    dry_run: bool
    gemini_price_in_per_m: float
    gemini_price_out_per_m: float
    min_gap_s: int = 0  # scheduled runs set this so a slot the chain already covered is not run twice

    def secrets(self) -> List[str]:
        return [
            v
            for v in (
                self.apps_script_url,
                self.apps_script_token,
                self.alpaca_key_id,
                self.alpaca_secret_key,
                self.gemini_api_key,
                self.mail_app_password,
            )
            if v
        ]


def _float(env: Mapping[str, str], name: str) -> float:
    raw = (env.get(name) or "0").strip() or "0"
    try:
        return float(raw)
    except ValueError:
        raise ConfigError("%s must be a number" % name)


def load_config(env: Optional[Mapping[str, str]] = None) -> Config:
    env = os.environ if env is None else env
    missing = [k for k in REQUIRED if not (env.get(k) or "").strip()]
    if missing:
        raise ConfigError("Missing environment variables: " + ", ".join(missing))
    try:
        base = assert_paper_url(env["ALPACA_BASE_URL"])
    except Exception as exc:
        raise ConfigError(str(exc))
    g = lambda k: env[k].strip()  # noqa: E731
    return Config(
        apps_script_url=g("APPS_SCRIPT_URL"),
        apps_script_token=g("APPS_SCRIPT_TOKEN"),
        alpaca_key_id=g("ALPACA_KEY_ID"),
        alpaca_secret_key=g("ALPACA_SECRET_KEY"),
        alpaca_base_url=base,
        gemini_api_key=g("GEMINI_API_KEY"),
        gemini_model=g("GEMINI_MODEL"),
        mail_address=g("MAIL_ADDRESS"),
        mail_app_password=g("MAIL_APP_PASSWORD"),
        report_to=g("REPORT_TO"),
        command_from=g("COMMAND_FROM").lower(),
        sec_contact=(env.get("SEC_CONTACT_EMAIL") or "").strip() or g("MAIL_ADDRESS"),
        dry_run=(env.get("DRY_RUN") or "").strip() in ("1", "true", "TRUE", "yes"),
        gemini_price_in_per_m=_float(env, "GEMINI_PRICE_IN_PER_M"),
        gemini_price_out_per_m=_float(env, "GEMINI_PRICE_OUT_PER_M"),
        min_gap_s=max(0, int(_float(env, "TRADE_MIN_GAP_S"))),
    )


def load_watchlist(path: Path = WATCHLIST_PATH) -> Dict[str, str]:
    """Return {symbol: company name}."""
    data = json.loads(Path(path).read_text())
    return {row["symbol"].upper(): row["name"] for row in data["symbols"]}
