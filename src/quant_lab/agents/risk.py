from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from quant_lab.agents.brief import AgentBrief, Decision
from quant_lab.config import load_yaml
from quant_lab.data.money import infer_currency, infer_market, to_decimal
from quant_lab.data.schemas import MarketSnapshot


def review(
    snapshot: MarketSnapshot,
    proposal: AgentBrief,
    holdings: dict | None = None,
    daily_pnl: dict[str, Decimal] | None = None,
    cfg: dict | None = None,
) -> AgentBrief:
    cfg = cfg or load_yaml()
    risk_cfg = cfg.get("risk", {})
    flags = list(proposal.risk_flags)
    reasons = []
    decision = proposal.decision
    size_hint = proposal.size_hint
    currency = snapshot.currency or infer_currency(snapshot.symbol)
    items = list((holdings or {}).get("items") or [])
    position = next((item for item in items if item.get("symbol") == snapshot.symbol), None)
    stop = float(risk_cfg.get("stop_loss_pct") or 0.03)
    take = float(risk_cfg.get("take_profit_pct") or 0.06)

    # 청산 규칙은 매수 차단이나 일손실 한도보다 먼저 검사해야 합니다.
    if position and snapshot.last_price is not None:
        avg = to_decimal(position.get("averagePrice") or position.get("avgPrice") or position.get("purchasePrice"))
        if avg > 0:
            change = float((snapshot.last_price - avg) / avg)
            if change <= -stop:
                reasons.append(f"손절 조건 ({change:.1%}) 으로 전량 매도합니다.")
                return _brief(snapshot, Decision.SELL, 0.15, 1.0, reasons, flags + ["stop_loss"], proposal)
            if change >= take:
                reasons.append(f"익절 조건 ({change:.1%}) 으로 전량 매도합니다.")
                return _brief(snapshot, Decision.SELL, 0.85, 1.0, reasons, flags + ["take_profit"], proposal)

        opened_at = position.get("openedAt") or position.get("opened_at")
        max_days = int((cfg.get("strategy") or {}).get("max_holding_days") or 10)
        if opened_at and _trading_days_held(str(opened_at), snapshot.as_of) >= max_days:
            reasons.append(f"최대 보유 기간 {max_days}거래일에 도달해 전량 매도합니다.")
            return _brief(snapshot, Decision.SELL, 0.5, 1.0, reasons, flags + ["max_holding_days"], proposal)

    if proposal.decision is Decision.VETO:
        reasons.append("선행 에이전트가 이미 차단했습니다.")
        return _brief(snapshot, Decision.VETO, 0.0, 0.0, reasons, flags, proposal)

    hard = set((cfg.get("universe") or {}).get("block_warning_types") or [])
    warning_types = {str(item.get("warningType")) for item in snapshot.warnings}
    if proposal.decision is Decision.BUY and warning_types & hard:
        flags.extend(sorted(warning_types & hard))
        reasons.append("위험 경고 종목은 신규 매수할 수 없습니다.")
        return _brief(snapshot, Decision.VETO, 0.0, 0.0, reasons, flags, proposal)

    max_names = int(risk_cfg.get("max_names") or 3)
    held_symbols = {
        str(item.get("symbol"))
        for item in items
        if _item_market(item) == (snapshot.market or infer_market(snapshot.symbol))
    }
    if proposal.decision is Decision.BUY and snapshot.symbol not in held_symbols and len(held_symbols) >= max_names:
        reasons.append(f"동시 보유 한도 {max_names}개를 초과합니다.")
        return _brief(snapshot, Decision.VETO, 0.0, 0.0, reasons, flags, proposal)

    max_weight = float(risk_cfg.get("max_name_weight") or 1 / 6)
    weight = _name_weight(snapshot.symbol, holdings or {}, snapshot.market or infer_market(snapshot.symbol))
    if proposal.decision is Decision.BUY and weight >= max_weight:
        reasons.append(f"종목 비중이 {weight:.0%} 로 한도를 넘습니다.")
        return _brief(snapshot, Decision.VETO, 0.0, 0.0, reasons, flags, proposal)

    loss_limit = to_decimal((risk_cfg.get("daily_loss_limit") or {}).get(currency, "0"))
    pnl = (daily_pnl or {}).get(currency, Decimal("0"))
    if proposal.decision is Decision.BUY and loss_limit > 0 and pnl <= -loss_limit:
        reasons.append(f"일일 손실 한도 {loss_limit} {currency} 에 도달했습니다.")
        return _brief(snapshot, Decision.VETO, 0.0, 0.0, reasons, flags, proposal)

    if proposal.decision is Decision.BUY and risk_cfg.get("confirm_high_value_order"):
        reasons.append("고액 주문 확인 플래그는 자동으로 켤 수 없습니다.")
        return _brief(snapshot, Decision.VETO, 0.0, 0.0, reasons, flags + ["high_value_blocked"], proposal)

    reasons.append("리스크 한도 안에서 제안을 통과시킵니다.")
    risk_fraction = float(risk_cfg.get("risk_per_trade_pct") or 0.005) / max(stop, 0.0001)
    size_hint = min(size_hint, risk_fraction, max_weight)
    if flags:
        size_hint = min(size_hint, 0.2)
    return _brief(snapshot, decision, proposal.score, size_hint, reasons, flags, proposal)


def _name_weight(symbol: str, holdings: dict, market: str) -> float:
    items = holdings.get("items") or []
    total = Decimal("0")
    target = Decimal("0")
    for item in items:
        if _item_market(item) != market:
            continue
        value = to_decimal(item.get("marketValue") or item.get("evalAmount") or 0)
        total += value
        if item.get("symbol") == symbol:
            target = value
    if total <= 0:
        return 0.0
    return float(target / total)


def _item_market(item: dict) -> str:
    market = str(item.get("market") or "")
    if market in {"KR", "US"}:
        return market
    return infer_market(str(item.get("symbol") or ""))


def _trading_days_held(opened_at: str, as_of: datetime) -> int:
    try:
        opened = datetime.fromisoformat(opened_at.replace("Z", "+00:00")).date()
    except ValueError:
        return 0
    current = as_of.date()
    days = 0
    cursor = opened
    while cursor < current:
        cursor += timedelta(days=1)
        if cursor.weekday() < 5:
            days += 1
    return days


def _brief(
    snapshot: MarketSnapshot,
    decision: Decision,
    score: float,
    size_hint: float,
    reasons: list[str],
    flags: list[str],
    proposal: AgentBrief,
) -> AgentBrief:
    return AgentBrief(
        agent="risk",
        symbol=snapshot.symbol,
        market=snapshot.market or infer_market(snapshot.symbol),
        as_of=snapshot.as_of or datetime.now(timezone.utc),
        decision=decision,
        score=round(score, 4),
        size_hint=size_hint,
        reasons=reasons,
        evidence={"proposal_agent": proposal.agent, "proposal_decision": proposal.decision.value},
        limit_hint=proposal.limit_hint,
        urgency=proposal.urgency,
        risk_flags=flags,
        thesis=proposal.thesis,
    )
