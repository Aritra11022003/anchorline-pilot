"""Cross-process mutual exclusion for anything that touches orders, built on the append-only Reports tab.

GitHub concurrency groups only queue workflow runs; they do not tell a running worker that another process is
active. This lock does. Protocol (no read-modify-write needed, only append and read):

  1. append a `lock_acquire` row carrying a unique holder id;
  2. read Reports back; the earliest unreleased, unexpired `lock_acquire` row owns the lock;
  3. if that row is not ours, append a `lock_release` for our holder (withdraw) and report `held`;
  4. release = append a `lock_release` row. A crashed holder is ignored once its TTL has passed.

Why this is mutual exclusion: Apps Script serialises appends with LockService (apps_script/Code.gs), so rows have one
total order, and a read returns a prefix-consistent snapshot. Of two simultaneous acquirers the later appender always
sees the earlier row ahead of its own and withdraws; the earlier appender either sees only itself (and owns it, correctly)
or sees both with itself first. A stale read can only hide *later* rows, never earlier ones, so it cannot produce two owners.

Anything we cannot establish is `unknown` and callers must treat `unknown` like `held` (fail closed): Sheets unreachable,
our own row not visible, or a recent lock row that cannot be parsed (it could be a live holder we cannot see).

Trust boundary (residual risk P13): the lock coordinates cooperating workers; it is NOT a security boundary. Anyone who
can append to the Reports tab (holders of the Apps Script token, and anyone with edit access to the spreadsheet) can forge
a `lock_release` row naming another holder and so cancel that holder's lock. See docs/paper-order-test.md.

Expiry: a holder is live until its TTL passes. There is no heartbeat, on purpose: a heartbeat would let a hung process keep
a lock for ever, and a lock that expires while an order is executing is the dangerous case. Instead, callers that place
orders must call `require_time(n)` before each submission, which refuses unless at least n seconds of lock life remain.
`n` must exceed the worst-case duration of one order step, so the lock can never lapse mid-order.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from .util import et_date, iso, with_retry

KIND_ACQUIRE = "lock_acquire"
KIND_RELEASE = "lock_release"
LOCK_TTL_S = 900  # production pass: capped at 840 s by the workflow
ACQUIRED, HELD, UNKNOWN = "acquired", "held", "unknown"
MALFORMED_TAIL_ROWS = 200  # an unparseable lock row blocks the lock only while it is this close to the end of Reports


class LockLost(Exception):
    """Not enough lock lifetime remains to safely start another order step."""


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


def lock_state(reports: List[Dict[str, Any]], now: datetime) -> Tuple[List[str], List[str]]:
    """Return (live holders in sheet order, descriptions of malformed lock rows that must fail closed).

    A release only cancels acquire rows that come before it in the sheet, so a holder that withdrew and later asks
    again is treated as a fresh request.
    """
    live: List[Tuple[str, datetime, float]] = []
    malformed: List[str] = []
    n = len(reports)
    for i, r in enumerate(reports):
        kind = r.get("kind")
        if kind not in (KIND_ACQUIRE, KIND_RELEASE):
            continue
        p = _payload(r)
        holder, t = p.get("holder"), _parse(r.get("ts"))
        recent = i >= n - MALFORMED_TAIL_ROWS or (t is not None and (now - t) < timedelta(hours=1))
        # a release with a bad timestamp is as dangerous as a bad acquire: it could be cancelling a live holder
        if not holder or t is None or not p:
            if recent:
                malformed.append("row %d (%s)" % (i, kind))
            continue
        if kind == KIND_RELEASE:
            live = [x for x in live if x[0] != holder]
            continue
        try:
            ttl = float(p.get("ttl", LOCK_TTL_S))
        except (TypeError, ValueError):
            if recent:
                malformed.append("row %d (bad ttl)" % i)
            continue
        live.append((holder, t, ttl))
    out: List[str] = []
    for holder, t, ttl in live:
        if t + timedelta(seconds=ttl) > now and holder not in out:
            out.append(holder)
    return out, malformed


def active_holders(reports: List[Dict[str, Any]], now: datetime) -> List[str]:
    return lock_state(reports, now)[0]


def chain_lock_evidence(reports: List[Dict[str, Any]], now: datetime, run_ids: set, within_s: float) -> bool:
    """True when a *production pass* (holder `trade-...`) of one of these GitHub run ids took the lock recently."""
    for r in reports:
        if r.get("kind") != KIND_ACQUIRE:
            continue
        p, t = _payload(r), _parse(r.get("ts"))
        if (p.get("holder") or "").startswith("trade-") and str(p.get("gh_run_id", "")) in run_ids \
                and t is not None and 0 <= (now - t).total_seconds() <= within_s:
            return True
    return False


def any_production_lock_activity(reports: List[Dict[str, Any]], now: datetime, within_s: float) -> bool:
    for r in reports:
        if r.get("kind") in (KIND_ACQUIRE, KIND_RELEASE):
            p, t = _payload(r), _parse(r.get("ts"))
            if (p.get("holder") or "").startswith("trade-") and t is not None and (now - t).total_seconds() <= within_s:
                return True
    return False


class WorkerLock:
    def __init__(self, sheets: Any, now: Callable[[], datetime], holder: str, ttl: int = LOCK_TTL_S,
                 sleep: Callable[[float], None] = time.sleep, meta: Optional[Dict[str, Any]] = None):
        self.sheets, self.now, self.holder, self.ttl, self.sleep = sheets, now, holder, ttl, sleep
        self.meta = dict(meta or {})
        self.owned = False
        self.acquired_at: Optional[datetime] = None

    def _row(self, kind: str, message: str) -> Dict[str, Any]:
        t = self.now()
        payload = dict(self.meta, holder=self.holder, ttl=self.ttl)
        return {"ts": iso(t), "date_et": str(et_date(t)), "run_id": self.holder, "kind": kind, "level": "info",
                "message": message, "payload": json.dumps(payload)}

    def _append(self, kind: str, message: str) -> None:
        with_retry(lambda: self.sheets.append("Reports", self._row(kind, message)), sleep=self.sleep)

    def acquire(self) -> Tuple[str, Optional[str]]:
        """Return (ACQUIRED|HELD|UNKNOWN, other_holder_or_reason)."""
        try:
            self._append(KIND_ACQUIRE, "worker lock requested by %s" % self.holder)
            appended_at = self.now()
            rows = with_retry(lambda: self.sheets.read("Reports"), sleep=self.sleep)
        except Exception as exc:  # Sheets unreachable: we cannot establish who holds the lock
            self._withdraw()
            return UNKNOWN, "%s: %s" % (type(exc).__name__, str(exc)[:80])
        holders, malformed = lock_state(rows, self.now())
        if malformed:
            self._withdraw()
            return UNKNOWN, "unparseable lock rows: " + ", ".join(malformed[:3])
        if holders and holders[0] == self.holder:
            self.owned, self.acquired_at = True, appended_at
            return ACQUIRED, None
        self._withdraw()
        if self.holder in holders:
            return HELD, holders[0]
        return UNKNOWN, "own lock row not visible after append"

    def remaining(self) -> float:
        """Seconds of lock life left (measured from our acquire row); 0 if we do not own it."""
        if not self.owned or self.acquired_at is None:
            return 0.0
        return max(0.0, self.ttl - (self.now() - self.acquired_at).total_seconds())

    def require_time(self, seconds: float) -> None:
        if self.remaining() < seconds:
            raise LockLost("only %.0f s of lock life left (need %.0f s); refusing to start another order step"
                           % (self.remaining(), seconds))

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
