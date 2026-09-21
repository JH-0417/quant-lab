from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from quant_lab.agents.brief import AgentBrief, Decision
from quant_lab.config import load_yaml
from quant_lab.data.money import infer_market, limit_price_str, to_decimal
from quant_lab.data.schemas import MarketSnapshot


def analyze(snapshot: MarketSnapshot, cfg: dict[str, Any] | None = None) -> AgentBrief:
    strategy = (cfg or load_yaml()).get("strategy", {})
    fast = int(strategy.get("macd_fast", 12))
    slow = int(strategy.get("macd_slow", 26))
    signal_period = int(strategy.get("macd_signal", 9))
    rsi_period = int(strategy.get("rsi_period", 14))
    rsi_buy_min = float(strategy.get("rsi_buy_min", 40))
    rsi_buy_max = float(strategy.get("rsi_buy_max", 60))
    market = snapshot.market or infer_market(snapshot.symbol)
    completed_candles = _completed_daily_candles(snapshot, market)

    indicators = calculate_indicators(
        completed_candles,
        macd_fast=fast,
        macd_slow=slow,
        macd_signal=signal_period,
        rsi_period=rsi_period,
    )
    decision = Decision.HOLD
    size_hint = 0.0
    score = 0.5
    reasons: list[str] = []

    if indicators is None:
        reasons.append(f"MACD 계산에 필요한 일봉이 부족합니다(최소 {slow + signal_period}개).")
    elif indicators["bearish_cross"]:
        decision = Decision.SELL
        score = 0.2
        size_hint = 1.0
        reasons.append("MACD선이 시그널선을 아래로 교차해 매도 후보입니다.")
    elif indicators["bullish_cross"] and rsi_buy_min <= indicators["rsi"] <= rsi_buy_max:
        decision = Decision.BUY
        score = 0.75
        size_hint = float(strategy.get("default_position_fraction", 1 / 6))
        reasons.append("MACD 상승 교차와 RSI 매수 범위를 함께 충족했습니다.")
    elif indicators["bullish_cross"]:
        reasons.append(
            f"MACD는 상승 교차했지만 RSI {indicators['rsi']:.2f}가 "
            f"허용 범위 {rsi_buy_min:.0f}~{rsi_buy_max:.0f} 밖입니다."
        )
    else:
        reasons.append("오늘 새 MACD 교차가 없어 관망합니다.")

    if indicators is not None:
        reasons.append(
            f"MACD {indicators['macd']:.4f}, 시그널 {indicators['signal']:.4f}, "
            f"RSI {indicators['rsi']:.2f}"
        )

    return AgentBrief(
        agent="timing",
        symbol=snapshot.symbol,
        market=market,
        as_of=snapshot.as_of or datetime.now(timezone.utc),
        decision=decision,
        score=round(score, 4),
        size_hint=size_hint,
        reasons=reasons,
        evidence={
            **(indicators or {}),
            "macd_settings": [fast, slow, signal_period],
            "rsi_period": rsi_period,
            "rsi_buy_range": [rsi_buy_min, rsi_buy_max],
            "completed_candle_count": len(completed_candles),
            "best_bid": _best(snapshot.orderbook, "bids"),
            "best_ask": _best(snapshot.orderbook, "asks"),
        },
        limit_hint=_limit_hint(snapshot, decision),
        urgency=1.0 if decision is Decision.SELL else 0.0,
    )


def calculate_indicators(
    candles: list[dict[str, Any]],
    *,
    macd_fast: int = 12,
    macd_slow: int = 26,
    macd_signal: int = 9,
    rsi_period: int = 14,
) -> dict[str, float | bool] | None:
    """완료된 일봉(최신순)을 MACD·RSI 값과 당일 교차 신호로 변환합니다."""
    closes = [
        float(to_decimal(row.get("closePrice") or row.get("close")))
        for row in reversed(candles)
        if to_decimal(row.get("closePrice") or row.get("close")) > 0
    ]
    minimum = max(macd_slow + macd_signal, rsi_period + 2)
    if len(closes) < minimum:
        return None

    fast_values = _ema(closes, macd_fast)
    slow_values = _ema(closes, macd_slow)
    macd_values = [fast_value - slow_value for fast_value, slow_value in zip(fast_values, slow_values)]
    signal_values = _ema(macd_values, macd_signal)
    rsi = _rsi(closes, rsi_period)
    previous_macd, current_macd = macd_values[-2:]
    previous_signal, current_signal = signal_values[-2:]
    return {
        "macd": current_macd,
        "signal": current_signal,
        "histogram": current_macd - current_signal,
        "rsi": rsi,
        "bullish_cross": previous_macd <= previous_signal and current_macd > current_signal,
        "bearish_cross": previous_macd >= previous_signal and current_macd < current_signal,
    }


def _ema(values: list[float], period: int) -> list[float]:
    alpha = 2.0 / (period + 1.0)
    result = [values[0]]
    for value in values[1:]:
        result.append(alpha * value + (1.0 - alpha) * result[-1])
    return result


def _rsi(values: list[float], period: int) -> float:
    changes = [current - previous for previous, current in zip(values, values[1:])]
    gains = [max(change, 0.0) for change in changes]
    losses = [max(-change, 0.0) for change in changes]
    average_gain = sum(gains[:period]) / period
    average_loss = sum(losses[:period]) / period
    for gain, loss in zip(gains[period:], losses[period:]):
        average_gain = (average_gain * (period - 1) + gain) / period
        average_loss = (average_loss * (period - 1) + loss) / period
    if average_loss == 0:
        return 100.0 if average_gain > 0 else 50.0
    relative_strength = average_gain / average_loss
    return 100.0 - 100.0 / (1.0 + relative_strength)


def _completed_daily_candles(snapshot: MarketSnapshot, market: str) -> list[dict[str, Any]]:
    timezone_name = "Asia/Seoul" if market == "KR" else "America/New_York"
    market_timezone = ZoneInfo(timezone_name)
    as_of = snapshot.as_of
    if as_of.tzinfo is None:
        as_of = as_of.replace(tzinfo=timezone.utc)
    current_date = as_of.astimezone(market_timezone).date()
    completed: list[dict[str, Any]] = []
    undated: list[dict[str, Any]] = []
    for row in snapshot.candles_1d:
        raw_timestamp = row.get("timestamp") or row.get("dateTime") or row.get("date")
        if not raw_timestamp:
            undated.append(row)
            continue
        try:
            parsed = datetime.fromisoformat(str(raw_timestamp).replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=market_timezone)
            candle_date = parsed.astimezone(market_timezone).date()
        except ValueError:
            undated.append(row)
            continue
        if candle_date < current_date:
            completed.append(row)
    return completed if completed else undated


def _best(orderbook: dict, side: str) -> str | None:
    levels = orderbook.get(side) or []
    if not levels:
        return None
    return str(levels[0].get("price"))


def _limit_hint(snapshot: MarketSnapshot, decision: Decision) -> str | None:
    if decision is Decision.BUY:
        ask = _best(snapshot.orderbook, "asks")
        if ask:
            return limit_price_str(snapshot.symbol, to_decimal(ask))
    if decision is Decision.SELL:
        bid = _best(snapshot.orderbook, "bids")
        if bid:
            return limit_price_str(snapshot.symbol, to_decimal(bid))
    if snapshot.last_price is not None:
        return limit_price_str(snapshot.symbol, snapshot.last_price)
    return None
