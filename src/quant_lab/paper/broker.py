from __future__ import annotations

import json
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from quant_lab.config import data_path, ensure_dirs, load_yaml
from quant_lab.data.money import infer_market, to_decimal


class PaperBroker:
    def __init__(
        self,
        state: dict | None = None,
        cfg: dict | None = None,
        persist_path: Path | None = None,
    ) -> None:
        self.cfg = cfg or load_yaml()
        self.persist_path = persist_path
        initial = self.cfg.get("paper", {}).get("initial_cash") or {}
        self.cash = {
            "KRW": to_decimal(initial.get("KRW", "10000000")),
            "USD": to_decimal(initial.get("USD", "5000")),
        }
        self.positions: dict[str, dict] = {}
        self.fills: list[dict] = []
        self.submitted_order_keys: set[str] = set()
        self.initialized_usd_krw_rate: Decimal | None = None
        self.realized: dict[str, Decimal] = {"KRW": Decimal("0"), "USD": Decimal("0")}
        if state:
            self.cash = {key: to_decimal(value) for key, value in state.get("cash", self.cash).items()}
            self.positions = state.get("positions", {})
            self.fills = state.get("fills", [])
            self.submitted_order_keys = set(state.get("submitted_order_keys", []))
            rate = state.get("initialized_usd_krw_rate")
            self.initialized_usd_krw_rate = to_decimal(rate) if rate else None
            self.realized = {
                key: to_decimal(value) for key, value in state.get("realized", self.realized).items()
            }

    @classmethod
    def default_path(cls) -> Path:
        ensure_dirs()
        return data_path(load_yaml(), "runs_dir") / "paper_state.json"

    @classmethod
    def load(cls, persist_path: Path | None = None) -> PaperBroker:
        path = persist_path or cls.default_path()
        if not path.exists():
            return cls(persist_path=persist_path)
        return cls(json.loads(path.read_text(encoding="utf-8")), persist_path=persist_path)

    def save(self) -> Path:
        path = self.persist_path or self.default_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def to_dict(self) -> dict:
        return {
            "cash": {key: str(value) for key, value in self.cash.items()},
            "positions": self.positions,
            "fills": self.fills,
            "submitted_order_keys": sorted(self.submitted_order_keys),
            "initialized_usd_krw_rate": (
                str(self.initialized_usd_krw_rate) if self.initialized_usd_krw_rate is not None else None
            ),
            "realized": {key: str(value) for key, value in self.realized.items()},
        }

    def position_qty(self, symbol: str) -> Decimal:
        row = self.positions.get(symbol) or {}
        return to_decimal(row.get("quantity"))

    def holdings(self, prices: dict[str, Decimal] | None = None) -> dict:
        prices = prices or {}
        items = []
        for symbol, position in self.positions.items():
            quantity = to_decimal(position.get("quantity"))
            average = to_decimal(position.get("avg_price"))
            current = prices.get(symbol, average)
            items.append(
                {
                    "symbol": symbol,
                    "currency": position.get("currency", "KRW"),
                    "quantity": str(quantity),
                    "averagePrice": str(average),
                    "marketValue": str(quantity * current),
                    "openedAt": position.get("opened_at"),
                }
            )
        return {"items": items}

    def reserve_order_key(self, order_key: str) -> bool:
        if order_key in self.submitted_order_keys:
            return False
        self.submitted_order_keys.add(order_key)
        return True

    def initialize_usd_cash(self, usd_krw_rate: Decimal) -> None:
        if self.initialized_usd_krw_rate is not None:
            return
        if usd_krw_rate <= 0:
            raise ValueError("USD/KRW 환율은 0보다 커야 합니다.")
        if self.fills or self.positions:
            raise RuntimeError("거래가 시작된 Paper 계좌의 초기 달러 잔액은 변경할 수 없습니다.")
        krw_equivalent = to_decimal(
            self.cfg.get("paper", {}).get("initial_capital_krw_per_market") or "500000"
        )
        self.cash["USD"] = krw_equivalent / usd_krw_rate
        self.initialized_usd_krw_rate = usd_krw_rate

    def daily_pnl(self) -> dict[str, Decimal]:
        today = date.today().isoformat()
        pnl = {"KRW": Decimal("0"), "USD": Decimal("0")}
        for fill in self.fills:
            if str(fill.get("ts", "")).startswith(today):
                currency = fill.get("currency", "KRW")
                pnl[currency] = pnl.get(currency, Decimal("0")) + to_decimal(fill.get("realized_pnl"))
        return pnl

    def fill(self, symbol: str, side: str, quantity: Decimal, price: Decimal, currency: str) -> dict:
        costs = self.cfg.get("costs", {}).get(infer_market(symbol), {})
        bps = to_decimal(costs.get("commission_bps", 0))
        if side == "sell":
            bps += to_decimal(costs.get("sell_tax_bps", 0))
        slip = to_decimal(self.cfg.get("paper", {}).get("slippage_bps", 0))
        fill_price = price * (Decimal("1") + slip / Decimal("10000")) if side == "buy" else price * (
            Decimal("1") - slip / Decimal("10000")
        )
        notional = quantity * fill_price
        fee = notional * bps / Decimal("10000")
        realized = Decimal("0")
        pos = self.positions.get(symbol) or {"quantity": "0", "avg_price": "0", "currency": currency}
        pos_qty = to_decimal(pos["quantity"])
        avg = to_decimal(pos["avg_price"])

        if side == "buy":
            if self.cash[currency] < notional + fee:
                raise RuntimeError(f"Paper 현금 부족: {currency} {self.cash[currency]}")
            new_qty = pos_qty + quantity
            pos["avg_price"] = str((avg * pos_qty + notional) / new_qty if new_qty else Decimal("0"))
            pos["quantity"] = str(new_qty)
            pos["currency"] = currency
            pos.setdefault("opened_at", datetime.now(timezone.utc).isoformat())
            self.cash[currency] -= notional + fee
            self.positions[symbol] = pos
        else:
            sell_qty = min(quantity, pos_qty) if pos_qty > 0 else quantity
            if pos_qty > 0:
                realized = (fill_price - avg) * sell_qty - fee
                remain = pos_qty - sell_qty
                if remain <= 0:
                    self.positions.pop(symbol, None)
                else:
                    pos["quantity"] = str(remain)
                    self.positions[symbol] = pos
            self.cash[currency] += sell_qty * fill_price - fee
            self.realized[currency] = self.realized.get(currency, Decimal("0")) + realized

        record = {
            "order_id": f"paper-{uuid4().hex[:12]}",
            "symbol": symbol,
            "side": side,
            "quantity": str(quantity),
            "price": str(fill_price),
            "fee": str(fee),
            "currency": currency,
            "realized_pnl": str(realized),
            "ts": datetime.now(timezone.utc).isoformat(),
        }
        self.fills.append(record)
        return record
