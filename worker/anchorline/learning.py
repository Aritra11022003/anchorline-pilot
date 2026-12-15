"""Source trust learning: trust = (wins + 1) / (closed + 2). A score is only a weight, never a block."""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

from .util import to_float


def trust_score(wins: int, closed: int) -> float:
    return (wins + 1) / (closed + 2)


def current_sources(rows: List[Dict[str, Any]]) -> Dict[str, Tuple[int, int]]:
    """Latest (wins, closed) per source from the append-only Sources tab."""
    state: Dict[str, Tuple[int, int]] = {}
    for r in rows:
        if r.get("source"):
            state[str(r["source"])] = (int(to_float(r.get("wins"))), int(to_float(r.get("closed"))))
    return state


def trust_map(rows: List[Dict[str, Any]]) -> Dict[str, float]:
    return {s: trust_score(w, c) for s, (w, c) in current_sources(rows).items()}


def after_close(state: Dict[str, Tuple[int, int]], source: str, win: bool) -> Dict[str, Any]:
    """Update the in-memory state and return the new Sources row."""
    wins, closed = state.get(source, (0, 0))
    wins, closed = wins + (1 if win else 0), closed + 1
    state[source] = (wins, closed)
    return {"source": source, "wins": wins, "closed": closed, "trust": round(trust_score(wins, closed), 4)}
