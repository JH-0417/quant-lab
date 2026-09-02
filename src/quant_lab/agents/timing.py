from __future__ import annotations

from datetime import datetime, timezone

from quant_lab.agents.brief import AgentBrief, Decision
from quant_lab.broker.fixtures import book_imbalance
from quant_lab.data.money import infer_market, limit_price_str, to_decimal
from quant_lab.data.schemas import MarketSnapshot


def analyze(snapshot: MarketSnapshot) -> AgentBrief:
    imbalance = book_imbalance(snapshot.orderbook)
    ret_1d = _latest_return(snapshot.candles_1d)
    minute_push = _minute_push(snapshot.candles_1m)
    score = min(max(0.5 + imbalance * 0.35 + ret_1d * 2 + minute_push, 0.0), 1.0)
    reasons = [
        f"호가 불균형 {imbalance:+.2f}",
        f"일간 수익률 {ret_1d:+.3f}",
        f"분봉 압력 {minute_push:+.2f}",
    ]
    decision = Decision.HOLD
    size_hint = 0.0
    urgency = min(max(abs(imbalance), 0.0), 1.0)
    if score >= 0.62 and imbalance > 0.05:
        decision = Decision.BUY
        size_hint = 0.35 if urgency < 0.4 else 0.5
        reasons.append("매수 호가와 단기 모멘텀이 함께 맞습니다.")
    elif score <= 0.38 and imbalance < -0.05:
        decision = Decision.SELL
        size_hint = 0.4
        reasons.append("매도 잔량이 우세하고 단기 탄력이 꺾였습니다.")

    return AgentBrief(
        agent="timing",
        symbol=snapshot.symbol,
        market=snapshot.market or infer_market(snapshot.symbol),
        as_of=snapshot.as_of or datetime.now(timezone.utc),
        decision=decision,
        score=round(score, 4),
        size_hint=size_hint,
        reasons=reasons,
        evidence={
            "imbalance": imbalance,
            "ret_1d": ret_1d,
            "best_bid": _best(snapshot.orderbook, "bids"),
            "best_ask": _best(snapshot.orderbook, "asks"),
        },
        limit_hint=_limit_hint(snapshot, decision),
        urgency=round(urgency, 4),
    )


def _latest_return(candles: list[dict]) -> float:
    if len(candles) < 2:
        return 0.0
    latest = to_decimal(candles[0].get("closePrice") or candles[0].get("close"))
    prev = to_decimal(candles[1].get("closePrice") or candles[1].get("close"))
    if prev == 0:
        return 0.0
    return float((latest - prev) / prev)


def _minute_push(candles: list[dict]) -> float:
    if len(candles) < 5:
        return 0.0
    first = to_decimal(candles[4].get("closePrice") or candles[4].get("close"))
    last = to_decimal(candles[0].get("closePrice") or candles[0].get("close"))
    if first == 0:
        return 0.0
    change = float((last - first) / first)
    if change > 0.002:
        return 0.08
    if change < -0.002:
        return -0.08
    return 0.0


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
