"""CJdropshipping API 2.0 client — READ-ONLY.

Verified against the official docs (developers.cjdropshipping.com, read 2026-12-07):
  POST /authentication/getAccessToken  body {"apiKey"} -> data.accessToken (180-day life, cached 24h server-side)
  GET  /product/listV2                 keyWord, page, size<=100, countryCode, startWarehouseInventory, features...
  GET  /product/variant/query          pid, countryCode -> [{vid, variantSellPrice, variantWeight,...}]
  GET  /product/stock/getInventoryByPid pid -> data.inventories[{countryCode, totalInventoryNum,...}]
  GET  /product/productComments        pid, pageNum, pageSize -> data.total, data.list[{comment, commentDate, score}]
  POST /logistic/freightCalculate      {startCountryCode, endCountryCode, products:[{vid, quantity}]}
                                       -> [{logisticName, logisticPrice, logisticAging "2-5"}]
  Auth header on calls: CJ-Access-Token. Limits: 1 request/second; free accounts 1000 requests/day.

Safety:
* Only the endpoints above are reachable (allowlist). Order, payment, sourcing-accept, listing and
  "add to my products" endpoints are not implemented and are refused if requested.
* Credentials come only from environment variables: CJ_ACCESS_TOKEN (preferred) or CJ_API_KEY.
  They are never written to the database, audit log, exceptions or stdout.
"""
import time
from datetime import UTC, datetime

import httpx

BASE = "https://developers.cjdropshipping.com/api2.0/v1"

READ_ONLY = {
    ("POST", "/authentication/getAccessToken"),
    ("GET", "/product/listV2"),
    ("GET", "/product/variant/query"),
    ("GET", "/product/stock/getInventoryByPid"),
    ("GET", "/product/productComments"),
    ("POST", "/logistic/freightCalculate"),   # a price quote; creates nothing
}
DAILY_LIMIT = 900          # stay under the 1000/day free-account limit
MIN_INTERVAL_S = 1.1       # 1 request/second


class CJError(Exception):
    pass


class CJForbidden(CJError):
    pass


class _Secret:
    """Holds a credential without exposing it through repr/str/vars/json."""
    __slots__ = ("_v",)

    def __init__(self, v: str):
        self._v = v

    def get(self) -> str:
        return self._v

    def __bool__(self) -> bool:
        return bool(self._v)

    def __repr__(self) -> str:
        return "<hidden>"

    __str__ = __repr__


class CJClient:
    def __init__(self, *, access_token: str = "", api_key: str = "", transport: httpx.BaseTransport | None = None,
                 sleep=time.sleep, clock=time.monotonic):
        if not (access_token or api_key):
            raise CJError("no CJ credentials configured (put CJ_API_KEY or CJ_ACCESS_TOKEN in .env)")
        self._token_s = _Secret(access_token)
        self._key_s = _Secret(api_key)
        self._http = httpx.Client(base_url=BASE, transport=transport, timeout=30)
        self._sleep, self._clock = sleep, clock
        self._last = 0.0
        self.calls_today = 0
        self._day = datetime.now(UTC).date()

    def __repr__(self) -> str:          # never show credentials
        return "CJClient(<credentials hidden>)"

    def _throttle(self) -> None:
        today = datetime.now(UTC).date()
        if today != self._day:
            self._day, self.calls_today = today, 0
        if self.calls_today >= DAILY_LIMIT:
            raise CJError(f"daily CJ API budget reached ({DAILY_LIMIT}); continue tomorrow")
        wait = MIN_INTERVAL_S - (self._clock() - self._last)
        if wait > 0:
            self._sleep(wait)
        self._last = self._clock()
        self.calls_today += 1

    def _token(self) -> str:
        if not self._token_s:
            data = self._call("POST", "/authentication/getAccessToken", json={"apiKey": self._key_s.get()},
                              auth=False)
            self._token_s = _Secret(data["accessToken"])
        return self._token_s.get()

    def _call(self, method: str, path: str, *, params=None, json=None, auth: bool = True):
        if (method, path) not in READ_ONLY:
            raise CJForbidden(f"{method} {path} is not an allowed read-only endpoint")
        self._throttle()
        headers = {"CJ-Access-Token": self._token()} if auth else {}
        try:
            r = self._http.request(method, path, params=params, json=json, headers=headers)
        except httpx.HTTPError as e:
            raise CJError(f"network error calling {path}: {type(e).__name__}") from None
        if r.status_code in (402, 429):
            raise CJError(f"CJ rate limit on {path} (HTTP {r.status_code})")
        try:
            body = r.json()
        except ValueError:
            raise CJError(f"non-JSON response from {path} (HTTP {r.status_code})") from None
        if body.get("code") != 200 or not body.get("result", body.get("success", False)):
            raise CJError(f"CJ error on {path}: code {body.get('code')} {str(body.get('message'))[:120]}")
        return body.get("data")

    # ---- read-only API ----
    def search(self, keyword: str, *, page: int = 1, size: int = 50, country: str = "US",
               min_inventory: int = 20) -> list[dict]:
        data = self._call("GET", "/product/listV2", params={
            "keyWord": keyword, "page": page, "size": min(size, 100), "countryCode": country,
            "startWarehouseInventory": min_inventory, "features": "enable_category"})
        out = []
        for block in (data or {}).get("content", []) or []:
            out.extend(block.get("productList", []) or [])
        return out

    def variants(self, pid: str, country: str = "US") -> list[dict]:
        return self._call("GET", "/product/variant/query", params={"pid": pid, "countryCode": country}) or []

    def inventory(self, pid: str) -> dict:
        return self._call("GET", "/product/stock/getInventoryByPid", params={"pid": pid}) or {}

    def reviews(self, pid: str, page_size: int = 50) -> dict:
        return self._call("GET", "/product/productComments", params={"pid": pid, "pageNum": 1,
                                                                    "pageSize": page_size}) or {}

    def freight(self, vid: str, start: str = "US", end: str = "US") -> list[dict]:
        return self._call("POST", "/logistic/freightCalculate", json={
            "startCountryCode": start, "endCountryCode": end, "products": [{"vid": vid, "quantity": 1}]}) or []


def client_from_env(**kw) -> CJClient:
    """Credentials from the environment, else from .env (via settings). Never from arguments or the database."""
    import os

    from app.config import get_settings
    st = get_settings()
    return CJClient(access_token=os.environ.get("CJ_ACCESS_TOKEN") or st.cj_access_token,
                    api_key=os.environ.get("CJ_API_KEY") or st.cj_api_key, **kw)
