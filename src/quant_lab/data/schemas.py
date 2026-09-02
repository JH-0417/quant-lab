from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class Market(str, Enum):
    KR = "KR"
    US = "US"


class Instrument(BaseModel):
    symbol: str
    name: str
    market: str
    currency: str
    security_type: str = "STOCK"
    is_common_share: bool = True
    status: str = "ACTIVE"


class Bar(BaseModel):
    symbol: str
    timestamp: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    currency: str


class QuoteLevel(BaseModel):
    price: Decimal
    volume: Decimal


class Quote(BaseModel):
    symbol: str
    timestamp: datetime | None = None
    currency: str
    bids: list[QuoteLevel] = Field(default_factory=list)
    asks: list[QuoteLevel] = Field(default_factory=list)


class Trade(BaseModel):
    symbol: str
    timestamp: datetime
    price: Decimal
    volume: Decimal
    currency: str


class MarketSnapshot(BaseModel):
    symbol: str
    market: str
    as_of: datetime
    stock: dict[str, Any] = Field(default_factory=dict)
    warnings: list[dict[str, Any]] = Field(default_factory=list)
    last_price: Decimal | None = None
    currency: str = "KRW"
    candles_1d: list[dict[str, Any]] = Field(default_factory=list)
    candles_1m: list[dict[str, Any]] = Field(default_factory=list)
    orderbook: dict[str, Any] = Field(default_factory=dict)
    trades: list[dict[str, Any]] = Field(default_factory=list)
    investor_trading: list[dict[str, Any]] = Field(default_factory=list)
    short_selling: list[dict[str, Any]] = Field(default_factory=list)
    program_trades: list[dict[str, Any]] = Field(default_factory=list)
