"""Cross-process mutual exclusion for anything that touches orders, built on the append-only Reports tab.

GitHub concurrency groups only queue workflow runs; they do not tell a running worker that another process is
active. This lock does. Protocol (no read-modify-write needed, only append and read):

  1. append a `lock_acquire` row carrying a unique holder id;
  2. read Reports back; the earliest unreleased, unexpired `lock_acquire` row owns the lock;
  3. if that row is not ours, append a `lock_release` for our holder (withdraw) and report `held`;
  4. release = append a `lock_release` row. A crashed holder is ignored once its TTL has passed.

Two processes that start together both append, both read the same row order, and so agree on one winner.
Anything we cannot establish (Sheets unreachable, our own row missing) is reported as `unknown`, and callers
must treat `unknown` like `held`: fail closed.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from .util import et_date, iso, utcnow, with_retry

KIND_ACQUIRE = "lock_acquire"
KIND_RELEASE = "lock_release"
LOCK_TTL_S = 900  # a worker pass is capped at 840 s by the workflow
ACQUIRED, HELD, UNKNOWN = "acquired", "held", "unknown"


def _parse(ts: Any) -> Optional[datetime]:
    try:
        return datetime.strptime(str(ts), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _payload(row: Dict[str, Any]) -> Dict[str, Any]:
    try:
        data = json.loads(row.get("payload") or "{}")
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def active_holders(reports: List[Dict[str, Any]], now: datetime) -> List[str]:
    """Holders with an unreleased, unexpired acquire row, in sheet order.

    A release only cancels acquire rows that come before it in the sheet, so a holder that withdrew and later
    asks again is treated as a fresh request.
    """
    live: List[Tuple[str, datetime, float]] = []
    for r in reports:
        kind = r.get("kind")
        if kind not in (KIND_ACQUIRE, KIND_RELEASE):
            continue
        p = _payload(r)
        holder = p.get("holder")
        if not holder:
            continue
        if kind == KIND_RELEASE:
            live = [x for x in live if x[0] != holder]
            continue
        t = _parse(r.get("ts"))
        if t is None:
            continue
        try:
            ttl = float(p.get("ttl", LOCK_TTL_S))
        except (TypeError, ValueError):
            ttl = LOCK_TTL_S
        live.append((holder, t, ttl))
    out: List[str] = []
    for holder, t, ttl in live:
        if t + timedelta(seconds=ttl) > now and holder not in out:
            out.append(holder)
    return out


def recent_lock_activity(reports: List[Dict[str, Any]], now: datetime, within_s: float) -> bool:
    """True when some worker took the lock recently (evidence that running workers honour it)."""
    for r in reports:
        if r.get("kind") == KIND_ACQUIRE:
            t = _parse(r.get("ts"))
            if t is not None and (now - t).total_seconds() <= within_s:
                return True
    return False


class WorkerLock:
    def __init__(self, sheets: Any, now: Callable[[], datetime], holder: str, ttl: int = LOCK_TTL_S,
                 sleep: Callable[[float], None] = time.sleep):
        self.sheets, self.now, self.holder, self.ttl, self.sleep = sheets, now, holder, ttl, sleep
        self.owned = False

    def _row(self, kind: str, message: str) -> Dict[str, Any]:
        t = self.now()
        return {"ts": iso(t), "date_et": str(et_date(t)), "run_id": self.holder, "kind": kind, "level": "info",
                "message": message, "payload": json.dumps({"holder": self.holder, "ttl": self.ttl})}

    def _append(self, kind: str, message: str) -> None:
        with_retry(lambda: self.sheets.append("Reports", self._row(kind, message)), sleep=self.sleep)

    def acquire(self) -> Tuple[str, Optional[str]]:
        """Return (ACQUIRED|HELD|UNKNOWN, other_holder_or_reason)."""
        try:
            self._append(KIND_ACQUIRE, "worker lock requested by %s" % self.holder)
            rows = with_retry(lambda: self.sheets.read("Reports"), sleep=self.sleep)
        except Exception as exc:  # Sheets unreachable: we cannot establish who holds the lock
            self._withdraw()
            return UNKNOWN, "%s: %s" % (type(exc).__name__, str(exc)[:80])
        holders = active_holders(rows, self.now())
        if holders and holders[0] == self.holder:
            self.owned = True
            return ACQUIRED, None
        self._withdraw()
        if self.holder in holders:
            return HELD, holders[0]
        return UNKNOWN, "own lock row not visible after append"

    def _withdraw(self) -> None:
        try:
            self._append(KIND_RELEASE, "worker lock withdrawn by %s" % self.holder)
        except Exception:
            pass  # expires on its own after the TTL

    def release(self) -> bool:
        if not self.owned:
            return False
        self.owned = False
        try:
            self._append(KIND_RELEASE, "worker lock released by %s" % self.holder)
            return True
        except Exception:
            return False  # expires on its own after the TTL
