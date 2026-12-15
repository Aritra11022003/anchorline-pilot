from __future__ import annotations

import json
import re
import sys
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def et_date(dt: datetime):
    return dt.astimezone(ET).date()


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_id() -> str:
    return uuid.uuid4().hex[:10]


def to_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def with_retry(fn: Callable[[], Any], attempts: int = 3, delays: Tuple[float, ...] = (2.0, 5.0),
               sleep: Callable[[float], None] = time.sleep) -> Any:
    """Call fn; on error retry twice with backoff, then re-raise."""
    for i in range(attempts):
        try:
            return fn()
        except Exception:
            if i == attempts - 1:
                raise
            sleep(delays[min(i, len(delays) - 1)])


def redact(text: str, secrets: Iterable[str]) -> str:
    for s in secrets:
        if s:
            text = text.replace(s, "***")
    return re.sub(r"https?://\S+", lambda m: m.group(0).split("?")[0], text)


class RunLog:
    """Best-effort logger that writes to the Reports tab. Never raises."""

    def __init__(self, sheets: Any, run_id: str, secrets: Iterable[str], now: Callable[[], datetime] = utcnow,
                 sleep: Callable[[float], None] = time.sleep):
        self.sheets = sheets
        self.run_id = run_id
        self.secrets = list(secrets)
        self.now = now
        self.sleep = sleep

    def write(self, tab: str, row: Dict[str, Any]) -> bool:
        t = self.now()
        full = {"ts": iso(t), "date_et": str(et_date(t)), "run_id": self.run_id}
        full.update(row)
        try:
            with_retry(lambda: self.sheets.append(tab, full), sleep=self.sleep)
            return True
        except Exception as exc:
            print("sheet write failed (%s): %s" % (tab, redact(str(exc), self.secrets)), file=sys.stderr)
            return False

    def report(self, kind: str, message: str = "", payload: Optional[Dict[str, Any]] = None, level: str = "info") -> bool:
        print("[%s] %s %s" % (kind, level, redact(message, self.secrets)))
        return self.write("Reports", {
            "kind": kind, "level": level, "message": redact(message, self.secrets),
            "payload": json.dumps(payload or {}, default=str),
        })

    def step(self, name: str, fn: Callable[[], Any]) -> Tuple[bool, Any]:
        """Run a step with two retries. On failure log and return (False, None)."""
        try:
            return True, with_retry(fn, sleep=self.sleep)
        except Exception as exc:
            self.report("error", "%s failed: %s" % (name, exc), {"step": name}, level="error")
            return False, None
