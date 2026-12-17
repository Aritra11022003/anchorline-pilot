"""Alpaca paper REST client."""
from __future__ import annotations

import time
from datetime import date
from typing import Any, Dict, List

import requests

from .guardrails import assert_paper_url

DATA_URL = "https://data.alpaca.markets"
DONE = ("filled", "canceled", "expired", "rejected")


class Alpaca:
    def __init__(self, key_id: str, secret: str, base_url: str, session: Any = None, sleep=time.sleep):
        self.base = assert_paper_url(base_url)
        self.headers = {"APCA-API-KEY-ID": key_id, "APCA-API-SECRET-KEY": secret}
        self.http = session or requests.Session()
        self.sleep = sleep

    def _req(self, method: str, url: str, **kw: Any) -> Any:
        resp = self.http.request(method, url, headers=self.headers, timeout=20, **kw)
        resp.raise_for_status()
        return resp.json()

    def clock(self) -> Dict[str, Any]:
        return self._req("GET", self.base + "/v2/clock")

    def account(self) -> Dict[str, Any]:
        return self._req("GET", self.base + "/v2/account")

    def positions(self) -> List[Dict[str, Any]]:
        return self._req("GET", self.base + "/v2/positions")

    def sessions(self, start: date, end: date) -> List[date]:
        rows = self._req("GET", self.base + "/v2/calendar", params={"start": str(start), "end": str(end)})
        return [date.fromisoformat(r["date"]) for r in rows]

    def latest_prices(self, symbols: List[str]) -> Dict[str, float]:
        if not symbols:
            return {}
        data = self._req("GET", DATA_URL + "/v2/stocks/trades/latest",
                         params={"symbols": ",".join(symbols), "feed": "iex"})
        return {s: float(t["p"]) for s, t in (data.get("trades") or {}).items() if t.get("p")}

    def submit_market_order(self, symbol: str, qty: int, side: str, client_order_id: str) -> Dict[str, Any]:
        body = {"symbol": symbol, "qty": str(qty), "side": side, "type": "market",
                "time_in_force": "day", "client_order_id": client_order_id}
        try:
            return self._req("POST", self.base + "/v2/orders", json=body)
        except requests.HTTPError as exc:
            # A retry after a timeout can hit a duplicate client_order_id: fetch the original order.
            if exc.response is not None and exc.response.status_code == 422:
                return self._req("GET", self.base + "/v2/orders:by_client_order_id",
                                 params={"client_order_id": client_order_id})
            raise

    def cancel_order(self, order_id: str) -> None:
        try:
            self._req("DELETE", self.base + "/v2/orders/" + order_id)
        except requests.HTTPError as exc:
            if exc.response is None or exc.response.status_code != 422:  # 422: already filled or closed
                raise

    def wait_fill(self, order: Dict[str, Any], tries: int = 6, delay: float = 2.0) -> Dict[str, Any]:
        for _ in range(tries):
            if order.get("status") in DONE:
                break
            self.sleep(delay)
            order = self._req("GET", self.base + "/v2/orders/" + order["id"])
        return order

    # ---- additions for the controlled paper-order test (read paths and a price-protected limit order)

    def get_order(self, order_id: str) -> Dict[str, Any]:
        return self._req("GET", self.base + "/v2/orders/" + order_id)

    def order_by_client_id(self, client_order_id: str) -> Any:
        """The order with this client id, or None if Alpaca has none (404)."""
        try:
            return self._req("GET", self.base + "/v2/orders:by_client_order_id",
                             params={"client_order_id": client_order_id})
        except requests.HTTPError as exc:
            if exc.response is not None and exc.response.status_code == 404:
                return None
            raise

    def submit_limit_order(self, symbol: str, qty: int, side: str, limit_price: float,
                           client_order_id: str) -> Dict[str, Any]:
        """One POST, no retry and no fallback: the caller recovers by client order id if the outcome is unknown."""
        body = {"symbol": symbol, "qty": str(qty), "side": side, "type": "limit", "limit_price": "%.2f" % limit_price,
                "time_in_force": "day", "client_order_id": client_order_id}
        return self._req("POST", self.base + "/v2/orders", json=body)

    def list_orders(self, status: str = "all", symbol: str = "", limit: int = 500) -> List[Dict[str, Any]]:
        params: Dict[str, Any] = {"status": status, "limit": limit, "direction": "desc", "nested": "false"}
        if symbol:
            params["symbols"] = symbol
        rows = self._req("GET", self.base + "/v2/orders", params=params)
        if len(rows) >= limit:
            raise RuntimeError("order list may be truncated at %d rows" % limit)
        return rows

    def fill_activities(self, page_size: int = 100) -> List[Dict[str, Any]]:
        rows = self._req("GET", self.base + "/v2/account/activities/FILL",
                         params={"page_size": page_size, "direction": "desc"})
        if len(rows) >= page_size:
            raise RuntimeError("fill activity list may be truncated at %d rows" % page_size)
        return rows

