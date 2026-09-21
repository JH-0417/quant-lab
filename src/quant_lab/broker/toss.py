from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

import httpx

from quant_lab.config import require_live_trading, settings
from quant_lab.data.money import infer_market, to_decimal
from quant_lab.data.schemas import MarketSnapshot

BASE_URL = "https://openapi.tossinvest.com"


class TossError(RuntimeError):
    def __init__(self, message: str, status_code: int = 0, payload: dict | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload or {}


class TossClient:
    def __init__(
        self,
        client_id: str | None = None,
        client_secret: str | None = None,
        account_seq: str | None = None,
        timeout: float = 20.0,
    ) -> None:
        cfg = settings()
        self.client_id = client_id if client_id is not None else cfg.toss_client_id
        self.client_secret = client_secret if client_secret is not None else cfg.toss_client_secret
        self.account_seq = account_seq if account_seq is not None else cfg.toss_account_seq
        self.timeout = timeout
        self._token: str | None = None
        self._token_exp: float = 0.0
        if not self.client_id or not self.client_secret:
            raise RuntimeError("TOSS_CLIENT_ID / TOSS_CLIENT_SECRET 가 필요합니다.")

    def token(self) -> str:
        if self._token and time.time() < self._token_exp:
            return self._token
        response = httpx.post(
            f"{BASE_URL}/oauth2/token",
            data={
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=self.timeout,
        )
        if response.status_code >= 400:
            raise TossError(f"토큰 발급 실패: {response.text}", response.status_code, _safe_json(response))
        body = response.json()
        self._token = body["access_token"]
        self._token_exp = time.time() + max(int(body.get("expires_in", 3600)) - 60, 30)
        return self._token

    def _headers(self, account: bool = False) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {self.token()}", "Accept": "application/json"}
        if account:
            seq = self.account_seq or self._first_account_seq()
            headers["X-Tossinvest-Account"] = str(seq)
        return headers

    def _first_account_seq(self) -> str:
        rows = self.accounts()
        if not rows:
            raise TossError("조회 가능한 증권 계좌가 없습니다.")
        self.account_seq = str(rows[0]["accountSeq"])
        return self.account_seq

    def _request(
        self,
        method: str,
        path: str,
        *,
        account: bool = False,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
        retries: int = 3,
    ) -> Any:
        url = f"{BASE_URL}{path}"
        last_error: Exception | None = None
        for attempt in range(retries):
            response = httpx.request(
                method,
                url,
                headers=self._headers(account=account),
                params=params,
                json=json,
                timeout=self.timeout,
            )
            if response.status_code == 429:
                wait = float(response.headers.get("Retry-After") or (2**attempt))
                time.sleep(wait)
                last_error = TossError("rate limited", 429, _safe_json(response))
                continue
            if response.status_code >= 400:
                payload = _safe_json(response)
                error = payload.get("error") if isinstance(payload, dict) else payload
                raise TossError(f"{method} {path} 실패: {error}", response.status_code, payload)
            body = response.json()
            if isinstance(body, dict) and "result" in body:
                return body["result"]
            return body
        raise last_error or TossError(f"{method} {path} 실패")

    def get_prices(self, symbols: list[str]) -> list[dict]:
        return self._request("GET", "/api/v1/prices", params={"symbols": ",".join(symbols)})

    def get_orderbook(self, symbol: str) -> dict:
        return self._request("GET", "/api/v1/orderbook", params={"symbol": symbol})

    def get_trades(self, symbol: str) -> list[dict]:
        return self._request("GET", "/api/v1/trades", params={"symbol": symbol}) or []

    def get_candles(self, symbol: str, interval: str = "1d", count: int = 100) -> dict:
        return self._request(
            "GET",
            "/api/v1/candles",
            params={"symbol": symbol, "interval": interval, "count": count, "adjusted": "true"},
        )

    def get_stocks(self, symbols: list[str]) -> list[dict]:
        return self._request("GET", "/api/v1/stocks", params={"symbols": ",".join(symbols)}) or []

    def get_warnings(self, symbol: str) -> list[dict]:
        return self._request("GET", f"/api/v1/stocks/{symbol}/warnings") or []

    def get_investor_trading(self, symbol: str) -> list[dict]:
        if infer_market(symbol) != "KR":
            return []
        try:
            return self._request("GET", f"/api/v1/stocks/{symbol}/investor-trading") or []
        except TossError:
            return []

    def get_short_selling(self, symbol: str) -> list[dict]:
        if infer_market(symbol) != "KR":
            return []
        try:
            return self._request("GET", f"/api/v1/stocks/{symbol}/short-selling") or []
        except TossError:
            return []

    def get_program_trades(self, symbol: str) -> list[dict]:
        if infer_market(symbol) != "KR":
            return []
        try:
            return self._request("GET", f"/api/v1/stocks/{symbol}/program-trades") or []
        except TossError:
            return []

    def get_rankings(self, **params: Any) -> Any:
        return self._request("GET", "/api/v1/rankings", params=params)

    def get_exchange_rate(self, base_currency: str = "USD", quote_currency: str = "KRW") -> dict:
        return self._request(
            "GET",
            "/api/v1/exchange-rate",
            params={"baseCurrency": base_currency, "quoteCurrency": quote_currency},
        )

    def get_calendar(self, market: str) -> dict:
        path = "/api/v1/market-calendar/KR" if market == "KR" else "/api/v1/market-calendar/US"
        return self._request("GET", path)

    def accounts(self) -> list[dict]:
        return self._request("GET", "/api/v1/accounts") or []

    def holdings(self) -> dict:
        return self._request("GET", "/api/v1/holdings", account=True) or {}

    def buying_power(self, currency: str = "KRW") -> dict:
        return self._request("GET", "/api/v1/buying-power", account=True, params={"currency": currency})

    def sellable_quantity(self, symbol: str) -> dict:
        return self._request("GET", "/api/v1/sellable-quantity", account=True, params={"symbol": symbol})

    def commissions(self, market: str = "KR") -> dict:
        return self._request("GET", "/api/v1/commissions", account=True, params={"market": market})

    def get_orders(self, status: str = "OPEN", symbol: str | None = None) -> dict:
        params: dict[str, Any] = {"status": status}
        if symbol:
            params["symbol"] = symbol
        return self._request("GET", "/api/v1/orders", account=True, params=params)

    def get_order(self, order_id: str) -> dict:
        return self._request("GET", f"/api/v1/orders/{order_id}", account=True)

    def create_order(self, payload: dict[str, Any]) -> dict:
        require_live_trading(allow_halted=str(payload.get("side")).upper() == "SELL")
        if payload.get("confirmHighValueOrder"):
            raise TossError("confirmHighValueOrder=true 자동 설정은 금지되어 있습니다.")
        payload = {**payload, "confirmHighValueOrder": False}
        _validate_order_payload(payload)
        _assert_decimal_strings(payload)
        # 주문 응답이 유실됐을 때 자동 재시도하면 중복 체결될 수 있으므로 한 번만 전송합니다.
        return self._request("POST", "/api/v1/orders", account=True, json=payload, retries=1)

    def cancel_order(self, order_id: str) -> dict:
        require_live_trading()
        return self._request("POST", f"/api/v1/orders/{order_id}/cancel", account=True)

    def snapshot(self, symbol: str) -> MarketSnapshot:
        stocks = self.get_stocks([symbol])
        stock = stocks[0] if stocks else {"symbol": symbol}
        prices = self.get_prices([symbol])
        price_row = prices[0] if prices else {}
        candles_1d = self.get_candles(symbol, "1d", 80)
        candles_1m = self.get_candles(symbol, "1m", 40)
        return MarketSnapshot(
            symbol=symbol,
            market=infer_market(symbol),
            as_of=datetime.now(timezone.utc),
            stock=stock,
            warnings=self.get_warnings(symbol),
            last_price=to_decimal(price_row.get("lastPrice")) if price_row.get("lastPrice") else None,
            currency=price_row.get("currency") or stock.get("currency") or "KRW",
            candles_1d=list(candles_1d.get("candles") or []),
            candles_1m=list(candles_1m.get("candles") or []),
            orderbook=self.get_orderbook(symbol),
            trades=self.get_trades(symbol),
            investor_trading=self.get_investor_trading(symbol),
            short_selling=self.get_short_selling(symbol),
            program_trades=self.get_program_trades(symbol),
        )


def _safe_json(response: httpx.Response) -> dict:
    try:
        data = response.json()
        return data if isinstance(data, dict) else {"raw": data}
    except ValueError:
        return {"raw": response.text}


def _assert_decimal_strings(payload: dict[str, Any]) -> None:
    for key in ("quantity", "price", "orderAmount"):
        if key in payload and payload[key] is not None and not isinstance(payload[key], str):
            raise TossError(f"{key} 는 문자열 decimal 이어야 합니다.")


def _validate_order_payload(payload: dict[str, Any]) -> None:
    has_quantity = payload.get("quantity") not in {None, ""}
    has_amount = payload.get("orderAmount") not in {None, ""}
    if has_quantity == has_amount:
        raise TossError("quantity 와 orderAmount 중 정확히 하나만 사용해야 합니다.")
    if has_amount and payload.get("orderType") != "MARKET":
        raise TossError("미국 금액 주문은 MARKET 주문만 허용합니다.")
