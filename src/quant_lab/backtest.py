from __future__ import annotations

from dataclasses import asdict, dataclass
from decimal import Decimal, ROUND_DOWN
from pathlib import Path
from typing import Any

import pandas as pd

from quant_lab.agents.timing import calculate_indicators
from quant_lab.data.money import to_decimal


@dataclass
class BacktestTrade:
    symbol: str
    entry_date: str
    exit_date: str
    entry_price: float
    exit_price: float
    quantity: float
    net_pnl: float
    exit_reason: str


@dataclass
class BacktestResult:
    symbol: str
    market: str
    initial_cash: float
    final_equity: float
    net_return: float
    max_drawdown: float
    profit_factor: float | None
    win_rate: float
    trade_count: int
    trades: list[BacktestTrade]

    def to_dict(self) -> dict[str, Any]:
        row = asdict(self)
        row["trades"] = [asdict(trade) for trade in self.trades]
        return row


def load_ohlcv(path: Path, symbol: str | None = None) -> list[dict[str, Any]]:
    frame = pd.read_parquet(path) if path.suffix.lower() in {".parquet", ".pq"} else pd.read_csv(path)
    required = {"timestamp", "open", "high", "low", "close", "volume"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"OHLCV 파일에 필요한 열이 없습니다: {', '.join(sorted(missing))}")
    if symbol is not None and "symbol" in frame.columns:
        frame = frame[frame["symbol"].astype(str) == symbol]
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
    frame = frame.sort_values("timestamp").drop_duplicates("timestamp", keep="last")
    return frame.to_dict(orient="records")


def backtest_symbol(
    symbol: str,
    market: str,
    bars: list[dict[str, Any]],
    *,
    initial_cash: Decimal,
    stop_loss_pct: Decimal = Decimal("0.03"),
    take_profit_pct: Decimal = Decimal("0.06"),
    risk_per_trade_pct: Decimal = Decimal("0.005"),
    max_holding_days: int = 10,
    gap_limit_pct: Decimal = Decimal("0.01"),
    commission_bps: Decimal = Decimal("0"),
    sell_tax_bps: Decimal = Decimal("0"),
    slippage_bps: Decimal = Decimal("5"),
) -> BacktestResult:
    ordered = sorted(bars, key=lambda row: str(row["timestamp"]))
    cash = initial_cash
    quantity = Decimal("0")
    entry_price = Decimal("0")
    entry_index = -1
    entry_date = ""
    entry_fee = Decimal("0")
    pending_buy = False
    pending_signal_exit = False
    trades: list[BacktestTrade] = []
    equity_curve: list[Decimal] = [initial_cash]

    for index, bar in enumerate(ordered):
        open_price = to_decimal(bar["open"])
        high = to_decimal(bar["high"])
        low = to_decimal(bar["low"])
        close = to_decimal(bar["close"])
        day = str(bar["timestamp"])

        if quantity > 0 and pending_signal_exit:
            cash, trade = _close_position(
                symbol,
                cash,
                quantity,
                entry_price,
                entry_fee,
                _sell_fill(open_price, slippage_bps),
                entry_date,
                day,
                "macd_cross",
                commission_bps,
                sell_tax_bps,
            )
            trades.append(trade)
            quantity = Decimal("0")
            pending_signal_exit = False

        if quantity == 0 and pending_buy and index > 0:
            previous_close = to_decimal(ordered[index - 1]["close"])
            gap = abs(open_price - previous_close) / previous_close if previous_close > 0 else Decimal("1")
            if gap <= gap_limit_pct:
                risk_budget = cash * risk_per_trade_pct
                notional = min(cash, risk_budget / stop_loss_pct)
                buy_price = _buy_fill(open_price, slippage_bps)
                quantity = notional / buy_price
                if market == "KR":
                    quantity = quantity.to_integral_value(rounding=ROUND_DOWN)
                if quantity > 0:
                    entry_price = buy_price
                    entry_fee = quantity * entry_price * commission_bps / Decimal("10000")
                    cash -= quantity * entry_price + entry_fee
                    entry_index = index
                    entry_date = day
            pending_buy = False

        if quantity > 0:
            stop_price = entry_price * (Decimal("1") - stop_loss_pct)
            take_price = entry_price * (Decimal("1") + take_profit_pct)
            exit_price: Decimal | None = None
            exit_reason = ""
            if open_price <= stop_price:
                exit_price, exit_reason = open_price, "stop_loss_gap"
            elif open_price >= take_price:
                exit_price, exit_reason = open_price, "take_profit_gap"
            elif low <= stop_price:
                exit_price, exit_reason = stop_price, "stop_loss"
            elif high >= take_price:
                exit_price, exit_reason = take_price, "take_profit"
            elif index - entry_index + 1 >= max_holding_days:
                exit_price, exit_reason = close, "max_holding_days"

            if exit_price is not None:
                cash, trade = _close_position(
                    symbol,
                    cash,
                    quantity,
                    entry_price,
                    entry_fee,
                    _sell_fill(exit_price, slippage_bps),
                    entry_date,
                    day,
                    exit_reason,
                    commission_bps,
                    sell_tax_bps,
                )
                trades.append(trade)
                quantity = Decimal("0")

        history = ordered[: index + 1]
        indicator_rows = [{"closePrice": str(row["close"])} for row in reversed(history)]
        indicators = calculate_indicators(indicator_rows)
        if indicators is not None:
            if quantity > 0 and indicators["bearish_cross"]:
                pending_signal_exit = True
            if quantity == 0 and indicators["bullish_cross"] and 40 <= float(indicators["rsi"]) <= 60:
                pending_buy = True

        equity_curve.append(cash + quantity * close)

    if quantity > 0 and ordered:
        final_bar = ordered[-1]
        cash, trade = _close_position(
            symbol,
            cash,
            quantity,
            entry_price,
            entry_fee,
            _sell_fill(to_decimal(final_bar["close"]), slippage_bps),
            entry_date,
            str(final_bar["timestamp"]),
            "end_of_data",
            commission_bps,
            sell_tax_bps,
        )
        trades.append(trade)
        equity_curve.append(cash)

    return _summarize(symbol, market, initial_cash, cash, equity_curve, trades)


def _buy_fill(price: Decimal, slippage_bps: Decimal) -> Decimal:
    return price * (Decimal("1") + slippage_bps / Decimal("10000"))


def _sell_fill(price: Decimal, slippage_bps: Decimal) -> Decimal:
    return price * (Decimal("1") - slippage_bps / Decimal("10000"))


def _close_position(
    symbol: str,
    cash: Decimal,
    quantity: Decimal,
    entry_price: Decimal,
    entry_fee: Decimal,
    exit_price: Decimal,
    entry_date: str,
    exit_date: str,
    reason: str,
    commission_bps: Decimal,
    sell_tax_bps: Decimal,
) -> tuple[Decimal, BacktestTrade]:
    proceeds = quantity * exit_price
    exit_fee = proceeds * (commission_bps + sell_tax_bps) / Decimal("10000")
    net_pnl = proceeds - exit_fee - quantity * entry_price - entry_fee
    return (
        cash + proceeds - exit_fee,
        BacktestTrade(
            symbol=symbol,
            entry_date=entry_date,
            exit_date=exit_date,
            entry_price=float(entry_price),
            exit_price=float(exit_price),
            quantity=float(quantity),
            net_pnl=float(net_pnl),
            exit_reason=reason,
        ),
    )


def _summarize(
    symbol: str,
    market: str,
    initial_cash: Decimal,
    final_equity: Decimal,
    equity_curve: list[Decimal],
    trades: list[BacktestTrade],
) -> BacktestResult:
    peak = equity_curve[0]
    max_drawdown = Decimal("0")
    for equity in equity_curve:
        peak = max(peak, equity)
        if peak > 0:
            max_drawdown = max(max_drawdown, (peak - equity) / peak)
    gross_profit = sum((Decimal(str(trade.net_pnl)) for trade in trades if trade.net_pnl > 0), Decimal("0"))
    gross_loss = -sum((Decimal(str(trade.net_pnl)) for trade in trades if trade.net_pnl < 0), Decimal("0"))
    wins = sum(1 for trade in trades if trade.net_pnl > 0)
    return BacktestResult(
        symbol=symbol,
        market=market,
        initial_cash=float(initial_cash),
        final_equity=float(final_equity),
        net_return=float((final_equity - initial_cash) / initial_cash) if initial_cash else 0.0,
        max_drawdown=float(max_drawdown),
        profit_factor=float(gross_profit / gross_loss) if gross_loss > 0 else None,
        win_rate=wins / len(trades) if trades else 0.0,
        trade_count=len(trades),
        trades=trades,
    )
