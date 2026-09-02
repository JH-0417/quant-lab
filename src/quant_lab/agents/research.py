from __future__ import annotations

from datetime import datetime, timezone

from quant_lab.agents.brief import AgentBrief, Decision
from quant_lab.config import load_yaml
from quant_lab.data.money import infer_market, to_decimal
from quant_lab.data.schemas import MarketSnapshot


HARD_WARNING_DEFAULT = {"LIQUIDATION_TRADING", "INVESTMENT_RISK", "STOCK_WARRANTS"}
SOFT_WARNING_DEFAULT = {"OVERHEATED", "INVESTMENT_WARNING"}
EXCLUDE_TYPES_DEFAULT = {"ETF", "FOREIGN_ETF", "REIT", "STOCK_WARRANTS"}


def analyze(snapshot: MarketSnapshot, cfg: dict | None = None) -> AgentBrief:
    cfg = cfg or load_yaml()
    universe = cfg.get("universe", {})
    hard = set(universe.get("block_warning_types") or HARD_WARNING_DEFAULT)
    soft = set(universe.get("soft_warning_types") or SOFT_WARNING_DEFAULT)
    excluded = set(universe.get("exclude_security_types") or EXCLUDE_TYPES_DEFAULT)

    warning_types = {str(item.get("warningType")) for item in snapshot.warnings}
    security_type = str(snapshot.stock.get("securityType") or "STOCK")
    flags: list[str] = []
    reasons: list[str] = []
    decision = Decision.HOLD
    score = 0.45
    size_hint = 0.0

    if security_type in excluded:
        flags.append(f"excluded_type:{security_type}")
        reasons.append(f"{security_type} 는 유니버스에서 제외합니다.")
        decision = Decision.VETO
        score = 0.0
    elif warning_types & hard:
        blocked = sorted(warning_types & hard)
        flags.extend(blocked)
        reasons.append(f"매수 차단 경고: {', '.join(blocked)}")
        decision = Decision.VETO
        score = 0.0
    else:
        if warning_types & soft:
            flags.extend(sorted(warning_types & soft))
            reasons.append("소프트 경고가 있어 비중을 줄입니다.")
            score -= 0.15

        flow = _net_flow_score(snapshot.investor_trading)
        momentum = _momentum_score(snapshot.candles_1d)
        score = min(max(score + flow + momentum, 0.0), 1.0)
        reasons.append(f"수급 점수 {flow:+.2f}, 모멘텀 점수 {momentum:+.2f}")
        if score >= 0.6:
            decision = Decision.BUY
            size_hint = 0.4 if not flags else 0.2
        elif score <= 0.35:
            decision = Decision.SELL
            size_hint = 0.4

    return AgentBrief(
        agent="research",
        symbol=snapshot.symbol,
        market=snapshot.market or infer_market(snapshot.symbol),
        as_of=snapshot.as_of or datetime.now(timezone.utc),
        decision=decision,
        score=round(score, 4),
        size_hint=size_hint,
        reasons=reasons,
        evidence={
            "security_type": security_type,
            "warnings": list(warning_types),
            "last_price": str(snapshot.last_price) if snapshot.last_price is not None else None,
            "investor_trading": snapshot.investor_trading[:3],
        },
        risk_flags=flags,
    )


def _net_flow_score(rows: list[dict]) -> float:
    if not rows:
        return 0.0
    latest = rows[0]
    foreign = to_decimal(latest.get("foreignNetVolume") or latest.get("foreignerNetVolume"))
    institution = to_decimal(latest.get("institutionNetVolume"))
    net = foreign + institution
    if net > 0:
        return 0.18
    if net < 0:
        return -0.12
    return 0.0


def _momentum_score(candles: list[dict]) -> float:
    closes = [to_decimal(row.get("closePrice") or row.get("close")) for row in candles]
    closes = [value for value in closes if value > 0]
    if len(closes) < 21:
        return 0.0
    latest = closes[0]
    ago = closes[20]
    change = float((latest - ago) / ago)
    if change > 0.04:
        return 0.16
    if change > 0:
        return 0.08
    if change < -0.04:
        return -0.16
    return -0.06
