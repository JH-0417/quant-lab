from __future__ import annotations

from typing import Protocol

from quant_lab.broker.fixtures import FixtureClient
from quant_lab.broker.toss import TossClient
from quant_lab.config import settings
from quant_lab.data.schemas import MarketSnapshot


class MarketData(Protocol):
    def snapshot(self, symbol: str) -> MarketSnapshot: ...

    def holdings(self) -> dict: ...

    def buying_power(self, currency: str = "KRW") -> dict: ...

    def sellable_quantity(self, symbol: str) -> dict: ...

    def commissions(self, market: str = "KR") -> dict: ...

    def get_exchange_rate(self, base_currency: str = "USD", quote_currency: str = "KRW") -> dict: ...

    def get_orders(self, status: str = "OPEN", symbol: str | None = None) -> dict: ...


def market_data() -> MarketData:
    cfg = settings()
    if cfg.toss_client_id and cfg.toss_client_secret:
        return TossClient()
    return FixtureClient()


def has_toss_credentials() -> bool:
    cfg = settings()
    return bool(cfg.toss_client_id and cfg.toss_client_secret)
