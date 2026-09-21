from datetime import datetime, timedelta, timezone
from decimal import Decimal

from quant_lab.backtest import backtest_symbol


def _bars(values: list[float]) -> list[dict]:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return [
        {
            "timestamp": (start + timedelta(days=index)).isoformat(),
            "open": str(value),
            "high": str(value * 1.01),
            "low": str(value * 0.99),
            "close": str(value),
            "volume": "1000000",
        }
        for index, value in enumerate(values)
    ]


def test_backtest_enters_after_completed_signal_and_returns_metrics() -> None:
    values = [120 - index for index in range(35)] + [85, 84, 83, 82, 95] + [95] * 12
    result = backtest_symbol(
        "AAPL",
        "US",
        _bars(values),
        initial_cash=Decimal("360"),
        commission_bps=Decimal("5"),
    )
    assert result.trade_count >= 1
    assert result.trades[0].entry_date > _bars(values)[39]["timestamp"]
    assert -1 < result.net_return < 1
    assert 0 <= result.max_drawdown <= 1


def test_backtest_does_not_force_a_trade_without_signal() -> None:
    result = backtest_symbol(
        "AAPL",
        "US",
        _bars([100] * 60),
        initial_cash=Decimal("360"),
    )
    assert result.trade_count == 0
    assert result.final_equity == 360
