"""News intake: SEC EDGAR 8-K Atom feeds first, allowlisted headlines only if a filing confirms them."""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlparse

import requests
from defusedxml import ElementTree as ET

MAX_AGE = timedelta(hours=48)
EDGAR_URL = ("https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={sym}"
             "&type=8-K&dateb=&owner=include&count=10&output=atom")
HEADLINE_FEEDS = [
    "https://www.cnbc.com/id/100003114/device/rss/rss.html",
    "https://feeds.content.dowjones.io/public/rss/mw_topstories",
    "https://finance.yahoo.com/news/rssindex",
]
OUTLET_ALLOWLIST = (
    "cnbc.com", "marketwatch.com", "finance.yahoo.com", "reuters.com",
    "apnews.com", "wsj.com", "bloomberg.com", "ft.com", "barrons.com",
)
ATOM = "{http://www.w3.org/2005/Atom}"


@dataclass
class NewsItem:
    symbol: str
    title: str
    url: str
    published: datetime
    source: str  # trust-score key: sec_edgar_8k, sec_edgar_earnings or an outlet domain
    kind: str  # filing | earnings | headline
    summary: str = ""
    headlines: List[Dict[str, str]] = field(default_factory=list)  # confirming headlines (filings only)


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text or "")).strip()


def _outlet(url: str) -> Optional[str]:
    host = (urlparse(url).hostname or "").lower()
    for dom in OUTLET_ALLOWLIST:
        if host == dom or host.endswith("." + dom):
            return dom
    return None


def parse_edgar_atom(xml_text: str, symbol: str) -> List[NewsItem]:
    items: List[NewsItem] = []
    root = ET.fromstring(xml_text)
    for e in root.findall(ATOM + "entry"):
        link = e.find(ATOM + "link")
        updated = e.findtext(ATOM + "updated") or ""
        url = link.get("href") if link is not None else ""
        if not url or not updated:
            continue
        summary = _clean(e.findtext(ATOM + "summary") or "")
        earnings = "Item 2.02" in summary
        items.append(NewsItem(
            symbol=symbol,
            title=_clean(e.findtext(ATOM + "title") or "8-K"),
            url=url,
            published=datetime.fromisoformat(updated).astimezone(timezone.utc),
            source="sec_edgar_earnings" if earnings else "sec_edgar_8k",
            kind="earnings" if earnings else "filing",
            summary=summary[:400],
        ))
    return items


def parse_rss(xml_text: str) -> List[Dict[str, Any]]:
    out = []
    root = ET.fromstring(xml_text)
    for it in root.iter("item"):
        title, link, pub = it.findtext("title"), it.findtext("link"), it.findtext("pubDate")
        if not (title and link and pub):
            continue
        try:
            when = parsedate_to_datetime(pub)
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            continue
        out.append({"title": _clean(title), "url": link.strip(), "published": when.astimezone(timezone.utc)})
    return out


def _norm_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def dedupe_and_filter(items: List[NewsItem], now: datetime) -> List[NewsItem]:
    """Dedupe by URL and by (symbol, title); drop anything older than 48 hours."""
    seen_urls, seen_titles, out = set(), set(), []
    for it in sorted(items, key=lambda i: i.published, reverse=True):
        key = (it.symbol, _norm_title(it.title))
        if now - it.published > MAX_AGE or it.url in seen_urls or key in seen_titles:
            continue
        seen_urls.add(it.url)
        seen_titles.add(key)
        out.append(it)
    return out


def match_headlines(headlines: List[Dict[str, Any]], filings: List[NewsItem], names: Dict[str, str]) -> None:
    """Attach allowlisted headlines to a filing for the same company. Unconfirmed headlines are dropped."""
    by_symbol: Dict[str, List[NewsItem]] = {}
    for f in filings:
        by_symbol.setdefault(f.symbol, []).append(f)
    for h in headlines:
        outlet = _outlet(h["url"])
        if not outlet:
            continue
        for sym, flist in by_symbol.items():
            name = re.escape(names.get(sym, sym))
            if re.search(r"\b%s\b" % name, h["title"], re.I) or re.search(r"\b%s\b" % re.escape(sym), h["title"]):
                flist[0].headlines.append({"title": h["title"], "url": h["url"], "outlet": outlet})


def collect(symbols: List[str], names: Dict[str, str], contact: str, now: datetime,
            on_error: Callable[[str, Exception], None], session: Any = None) -> List[NewsItem]:
    http = session or requests.Session()
    ua = {"User-Agent": "AnchorlinePilot/1.0 (paper-trading research; contact: %s)" % contact}
    filings: List[NewsItem] = []
    for sym in symbols:
        try:
            r = http.get(EDGAR_URL.format(sym=sym), headers=ua, timeout=20)
            r.raise_for_status()
            filings.extend(parse_edgar_atom(r.text, sym))
        except Exception as exc:
            on_error("edgar:%s" % sym, exc)
        time.sleep(0.15)  # stay under SEC's 10 requests/second
    filings = dedupe_and_filter(filings, now)
    if filings:
        headlines: List[Dict[str, Any]] = []
        for feed in HEADLINE_FEEDS:
            try:
                r = http.get(feed, headers=ua, timeout=20)
                r.raise_for_status()
                headlines.extend(x for x in parse_rss(r.text) if now - x["published"] <= MAX_AGE)
            except Exception as exc:
                on_error("rss:%s" % urlparse(feed).hostname, exc)
        match_headlines(headlines, filings, names)
    return filings
