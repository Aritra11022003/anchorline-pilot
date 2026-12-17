"""Email commands and soft-setting changes. Hard rules are not settings and cannot be changed here."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

from .guardrails import MAX_ENTRIES_PER_DAY, MIN_CONFIDENCE

DEFAULT_SETTINGS: Dict[str, Any] = {
    "paused": False,
    "max_entries_per_day": MAX_ENTRIES_PER_DAY,
    "confidence_threshold": 0.6,
    "report_hour_utc": 14,  # 19:30 IST
    "watchlist_subset": None,  # None = whole watchlist
}
HARD_WORDS = re.compile(
    r"\b(leverage|margin|shorting|short sell(?:ing)?|(?:call|put) options|options trading|"
    r"live (?:account|trading)|stop[- ]?loss|cash reserve|position size|holding period|exit rule)\b", re.I)


@dataclass
class Parsed:
    pause: Optional[bool] = None
    changes: Dict[str, Any] = field(default_factory=dict)  # raw values, validated in apply_changes
    hard_rule_hits: List[str] = field(default_factory=list)
    recognised: bool = False


# A whole line that is just the command: "PAUSE", "pause.", "Re: PAUSE", "Please resume trading". A sentence that merely
# contains the word ("do not pause yet") does not match and goes to the model's extraction instead.
_PAUSE_LINE = re.compile(
    r"^\s*(?:(?:re|fw|fwd)\s*:\s*)*(?:please\s+)?(pause|resume)(?:\s+(?:all\s+)?(?:new\s+)?(?:trading|entries|trades|the\s+pilot))?\s*[.!]*\s*$",
    re.I)


def _strip_quotes(body: str) -> str:
    lines = []
    for line in body.splitlines():
        if line.lstrip().startswith(">") or re.match(r"^On .+ wrote:\s*$", line.strip()):
            break
        lines.append(line)
    return "\n".join(lines)


def parse_text(subject: str, body: str) -> Parsed:
    text = _strip_quotes(body)
    p = Parsed()
    found = {m.group(1).upper() for line in [subject] + text.splitlines() if (m := _PAUSE_LINE.match(line))}
    if "PAUSE" in found:  # if one mail somehow says both, the safe direction (no new entries) wins
        p.pause, p.recognised = True, True
    elif "RESUME" in found:
        p.pause, p.recognised = False, True
    full = subject + "\n" + text
    m = re.search(r"max(?:imum)?[ _]entries(?:[ _]per[ _]day)?\s*(?:to|[:=])?\s*(\d+)", full, re.I)
    if m:
        p.changes["max_entries_per_day"] = int(m.group(1))
    m = re.search(r"confidence(?:[ _]threshold)?\s*(?:to|[:=])?\s*(\d*\.?\d+)\s*(%?)", full, re.I)
    if m:
        v = float(m.group(1))
        p.changes["confidence_threshold"] = v / 100 if (m.group(2) or v > 1) else v
    m = re.search(r"report[ _]time\s*(?:to|[:=])?\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*(IST|UTC)?", full, re.I)
    if m:
        p.changes["report_time"] = m.group(0)
    m = re.search(r"watchlist\s*(?:to|[:=])\s*([A-Za-z0-9,\s]+)", full, re.I)
    if m:
        syms = [s.upper() for s in re.split(r"[,\s]+", m.group(1).strip()) if s]
        p.changes["watchlist_subset"] = [] if syms in (["ALL"], ["RESET"]) else syms
    if p.changes:
        p.recognised = True
    p.hard_rule_hits = sorted({h.lower() for h in HARD_WORDS.findall(full)})
    return p


def from_extraction(data: Dict[str, Any]) -> Parsed:
    """Turn a Gemini extraction into a Parsed. Values are still validated in apply_changes."""
    p = Parsed(recognised=True)
    if isinstance(data.get("pause"), bool):
        p.pause = data["pause"]
    for k in ("max_entries_per_day", "confidence_threshold", "watchlist_subset", "report_time"):
        if data.get(k) is not None:
            p.changes[k] = data[k]
    others = data.get("other_requests")
    if isinstance(others, list):
        p.hard_rule_hits = [str(o)[:80] for o in others[:5]]
    return p


def _report_hour(value: str) -> int:
    m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*(IST|UTC)?", str(value), re.I)
    if not m:
        raise ValueError("could not read a time")
    h, mins = int(m.group(1)), int(m.group(2) or 0)
    ap = (m.group(3) or "").lower()
    if ap == "pm" and h < 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    if h > 23 or mins > 59:
        raise ValueError("invalid time")
    total = h * 60 + mins - (330 if (m.group(4) or "IST").upper() == "IST" else 0)
    hour = (total % 1440) // 60  # floor: the report goes out at or before the requested time
    if not 12 <= hour <= 20:
        raise ValueError("report time must fall between 12:00 and 20:59 UTC (17:30-02:29 IST)")
    return hour


def apply_changes(current: Dict[str, Any], parsed: Parsed, watchlist: Set[str]) -> Tuple[Dict[str, Any], List[str], List[str]]:
    new = dict(current)
    applied: List[str] = []
    rejected: List[str] = []
    if parsed.pause is not None:
        new["paused"] = parsed.pause
        applied.append("new entries PAUSED (exits still run)" if parsed.pause else "new entries RESUMED")
    for key, raw in parsed.changes.items():
        try:
            if key == "max_entries_per_day":
                v = int(raw)
                if not 0 <= v <= MAX_ENTRIES_PER_DAY:
                    raise ValueError("must be 0-%d (the hard limit is %d)" % (MAX_ENTRIES_PER_DAY, MAX_ENTRIES_PER_DAY))
                new[key] = v
            elif key == "confidence_threshold":
                v = float(raw)
                if not MIN_CONFIDENCE <= v <= 0.95:
                    raise ValueError("must be between 0.6 and 0.95 (0.6 is the hard floor)")
                new[key] = round(v, 3)
            elif key == "watchlist_subset":
                syms = [str(s).upper() for s in raw]
                unknown = [s for s in syms if s not in watchlist]
                if unknown:
                    raise ValueError("not on the watchlist: " + ", ".join(unknown))
                new[key] = syms or None
            elif key == "report_time":
                new["report_hour_utc"] = _report_hour(raw)
            else:
                raise ValueError("not a changeable setting")
            applied.append("%s -> %s" % (key, new.get("report_hour_utc") if key == "report_time" else new[key]))
        except (ValueError, TypeError) as exc:
            rejected.append("%s: %s" % (key, exc))
    for hit in parsed.hard_rule_hits:
        rejected.append("'%s' touches a hard rule or is not a setting; hard rules cannot be changed by email" % hit)
    return new, applied, rejected


def latest_settings(report_rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    settings = dict(DEFAULT_SETTINGS)
    for row in report_rows:
        if row.get("kind") == "setting":
            try:
                settings.update(json.loads(row.get("payload") or "{}"))
            except ValueError:
                continue
    return settings
