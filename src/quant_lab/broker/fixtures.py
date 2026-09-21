from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from quant_lab.data.money import infer_currency, infer_market, to_decimal
from quant_lab.data.schemas import MarketSnapshot

KST = timezone(timedelta(hours=9))


STOCKS = {
    "005930": {
        "symbol": "005930",
        "name": "삼성전자",
        "englishName": "Samsung Electronics",
        "market": "KOSPI",
        "securityType": "STOCK",
        "isCommonShare": True,
        "status": "ACTIVE",
        "currency": "KRW",
    },
    "000660": {
        "symbol": "000660",
        "name": "SK하이닉스",
        "englishName": "SK hynix",
        "market": "KOSPI",
        "securityType": "STOCK",
        "isCommonShare": True,
        "status": "ACTIVE",
        "currency": "KRW",
    },
    "035420": {
        "symbol": "035420",
        "name": "NAVER",
        "englishName": "NAVER",
        "market": "KOSPI",
        "securityType": "STOCK",
        "isCommonShare": True,
        "status": "ACTIVE",
        "currency": "KRW",
    },
    "069500": {
        "symbol": "069500",
        "name": "KODEX 200",
        "englishName": "KODEX 200",
        "market": "KOSPI",
        "securityType": "ETF",
        "isCommonShare": True,
        "status": "ACTIVE",
        "currency": "KRW",
    },
    "RISK01": {
        "symbol": "RISK01",
        "name": "정리매매더미",
        "englishName": "Distressed Dummy",
        "market": "KOSDAQ",
        "securityType": "STOCK",
        "isCommonShare": True,
        "status": "ACTIVE",
        "currency": "KRW",
    },
    "AAPL": {
        "symbol": "AAPL",
        "name": "Apple",
        "englishName": "Apple Inc.",
        "market": "NASDAQ",
        "securityType": "FOREIGN_STOCK",
        "isCommonShare": True,
        "status": "ACTIVE",
        "currency": "USD",
    },
}

LAST_PRICE = {
    "005930": Decimal("72000"),
    "000660": Decimal("185000"),
    "035420": Decimal("210000"),
    "069500": Decimal("38000"),
    "RISK01": Decimal("2100"),
    "AAPL": Decimal("185.70"),
}

WARNINGS = {
    "RISK01": [
        {
            "warningType": "LIQUIDATION_TRADING",
            "exchange": "KRX",
            "startDate": "2026-08-01",
            "endDate": None,
        }
    ]
}


class FixtureClient:
    """API 키 없이 에이전트 파이프라인을 검증하기 위한 고정 시세."""

    def snapshot(self, symbol: str) -> MarketSnapshot:
        stock = STOCKS.get(symbol) or {
            "symbol": symbol,
            "name": symbol,
            "market": infer_market(symbol),
            "securityType": "STOCK",
            "isCommonShare": True,
            "status": "ACTIVE",
            "currency": infer_currency(symbol),
        }
        last = LAST_PRICE.get(symbol, Decimal("10000"))
        now = datetime.now(KST)
        candles_1d = _synthetic_candles(symbol, last, now, days=40)
        candles_1m = _synthetic_minutes(symbol, last, now)
        bid = last - (Decimal("100") if infer_market(symbol) == "KR" else Decimal("0.10"))
        ask = last + (Decimal("100") if infer_market(symbol) == "KR" else Decimal("0.10"))
        return MarketSnapshot(
            symbol=symbol,
            market=infer_market(symbol),
            as_of=now,
            stock=stock,
            warnings=list(WARNINGS.get(symbol, [])),
            last_price=last,
            currency=stock["currency"],
            candles_1d=candles_1d,
            candles_1m=candles_1m,
            orderbook={
                "timestamp": now.isoformat(),
                "currency": stock["currency"],
                "asks": [{"price": str(ask), "volume": "400"}, {"price": str(ask), "volume": "300"}],
                "bids": [{"price": str(bid), "volume": "2400"}, {"price": str(bid), "volume": "1800"}],
            },
            trades=[
                {
                    "price": str(last),
                    "volume": "300",
                    "timestamp": now.isoformat(),
                    "currency": stock["currency"],
                }
            ],
            investor_trading=_investor_flow(symbol),
            short_selling=[],
            program_trades=[],
        )

    def accounts(self) -> list[dict]:
        return [{"accountNo": "000-00-000000", "accountSeq": 1, "accountType": "BROKERAGE"}]

    def holdings(self) -> dict:
        return {
            "totalPurchaseAmount": {"krw": "0", "usd": None},
            "marketValue": {"krw": "0", "usd": None},
            "profitLoss": {"krw": "0", "usd": None},
            "dailyProfitLoss": {"krw": "0", "usd": None},
            "items": [],
        }

    def buying_power(self, currency: str = "KRW") -> dict:
        cash = "10000000" if currency == "KRW" else "5000"
        return {"currency": currency, "cashBuyingPower": cash}

    def sellable_quantity(self, symbol: str) -> dict:
        return {"symbol": symbol, "sellableQuantity": "0"}

    def commissions(self, market: str = "KR") -> dict:
        return {"market": market, "commissionRate": "0.0015"}

    def get_exchange_rate(self, base_currency: str = "USD", quote_currency: str = "KRW") -> dict:
        if (base_currency, quote_currency) != ("USD", "KRW"):
            raise ValueError("fixture 환율은 USD/KRW만 지원합니다.")
        return {"baseCurrency": "USD", "quoteCurrency": "KRW", "rate": "1400", "midRate": "1400"}

    def get_orders(self, status: str = "OPEN", symbol: str | None = None) -> dict:
        return {"items": []}

    def create_order(self, payload: dict) -> dict:
        raise RuntimeError("FixtureClient 는 실주문을 지원하지 않습니다.")


def _synthetic_candles(symbol: str, last: Decimal, now: datetime, days: int) -> list[dict]:
    rows = []
    price = last
    drift = Decimal("0.004") if symbol not in {"RISK01", "069500"} else Decimal("-0.002")
    for i in range(days):
        ts = now - timedelta(days=i)
        open_px = price * (Decimal("1") - drift / 2)
        close = price
        rows.append(
            {
                "timestamp": ts.replace(hour=9, minute=0, second=0, microsecond=0).isoformat(),
                "openPrice": str(open_px),
                "highPrice": str(max(open_px, close) * Decimal("1.01")),
                "lowPrice": str(min(open_px, close) * Decimal("0.99")),
                "closePrice": str(close),
                "volume": str(1_000_000 + i * 1000),
                "currency": infer_currency(symbol),
            }
        )
        price = (price / (Decimal("1") + drift)).quantize(Decimal("0.01"))
    return rows


def _synthetic_minutes(symbol: str, last: Decimal, now: datetime) -> list[dict]:
    rows = []
    for i in range(30):
        ts = now - timedelta(minutes=i)
        price = last * (Decimal("1") - Decimal("0.0004") * i)
        rows.append(
            {
                "timestamp": ts.replace(second=0, microsecond=0).isoformat(),
                "openPrice": str(price),
                "highPrice": str(price),
                "lowPrice": str(price),
                "closePrice": str(price),
                "volume": "1200",
                "currency": infer_currency(symbol),
            }
        )
    return rows


def _investor_flow(symbol: str) -> list[dict]:
    if symbol in {"005930", "000660", "AAPL"}:
        return [
            {
                "date": datetime.now(KST).date().isoformat(),
                "foreignNetVolume": "120000",
                "institutionNetVolume": "80000",
                "individualNetVolume": "-200000",
            }
        ]
    return [
        {
            "date": datetime.now(KST).date().isoformat(),
            "foreignNetVolume": "-5000",
            "institutionNetVolume": "-3000",
            "individualNetVolume": "8000",
        }
    ]


def book_imbalance(orderbook: dict) -> float:
    bids = sum(to_decimal(level.get("volume")) for level in orderbook.get("bids") or [])
    asks = sum(to_decimal(level.get("volume")) for level in orderbook.get("asks") or [])
    total = bids + asks
    if total == 0:
        return 0.0
    return float((bids - asks) / total)
