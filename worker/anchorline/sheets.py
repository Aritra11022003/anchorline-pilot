"""Client for the Apps Script web app that fronts the Google Sheet."""
from __future__ import annotations

from typing import Any, Dict, List

import requests


class SheetsError(Exception):
    pass


class SheetsClient:
    def __init__(self, url: str, token: str, session: Any = None):
        self.url = url
        self.token = token
        self.http = session or requests.Session()

    def _post(self, body: Dict[str, Any]) -> Dict[str, Any]:
        payload = dict(body, token=self.token)
        resp = self.http.post(self.url, json=payload, timeout=30)
        resp.raise_for_status()
        try:
            data = resp.json()
        except ValueError:
            raise SheetsError("Apps Script returned non-JSON (check the deployment access setting)")
        if not data.get("ok"):
            raise SheetsError("Apps Script error: %s" % data.get("error", "unknown"))
        return data

    def append(self, tab: str, row: Dict[str, Any]) -> None:
        self._post({"tab": tab, "row": row})

    def read(self, tab: str) -> List[Dict[str, Any]]:
        rows = self._post({"tab": tab, "action": "read"}).get("rows", [])
        if any(not isinstance(r, dict) for r in rows):
            raise SheetsError("Apps Script returned rows in the wrong shape; deploy apps_script/Code.gs")
        return rows
