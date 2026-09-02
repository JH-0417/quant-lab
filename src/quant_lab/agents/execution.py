from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from quant_lab.agents.brief import AgentBrief, Decision
from quant_lab.broker.factory import MarketData
from quant_lab.config import live_trading_enabled, load_yaml
from quant_lab.data.money import dec_str, infer_currency, infer_market, limit_price_str, to_decimal
from quant_lab.data.schemas import MarketSnapshot
from quant_lab.paper.broker import PaperBroker


def execute(
    snapshot: MarketSnapshot,
    approved: AgentBrief,
    data: MarketData,
    paper: PaperBroker,
    cfg: dict | None = None,
) -> AgentBrief:
    cfg = cfg or load_yaml()
    if approved.decision in {Decision.HOLD, Decision.VETO}:
        return _result(
            snapshot,
            approved,
            approved.decision,
            "주문을 만들지 않습니다.",
            {"mode": "dry_run" if not live_trading_enabled(cfg) else "live_blocked"},
        )

    side = "BUY" if approved.decision is Decision.BUY else "SELL"
    currency = snapshot.currency or infer_currency(snapshot.symbol)
    price = to_decimal(approved.limit_hint or snapshot.last_price or "0")
    if price <= 0:
        return _result(snapshot, approved, Decision.VETO, "가격을 확인할 수 없어 주문을 중단합니다.", {})

    max_notional = to_decimal((cfg.get("risk", {}).get("max_order_notional") or {}).get(currency, "0"))
    power = to_decimal(data.buying_power(currency).get("cashBuyingPower"))
    notional = min(max_notional, power * Decimal(str(max(approved.size_hint, 0.05))))
    if side == "SELL":
        sellable = to_decimal(data.sellable_quantity(snapshot.symbol).get("sellableQuantity"))
        paper_qty = paper.position_qty(snapshot.symbol)
        qty = max(sellable, paper_qty)
        if qty <= 0:
            qty = Decimal("1") if paper_qty == 0 and not live_trading_enabled(cfg) else Decimal("0")
        notional = qty * price
    else:
        qty = (notional / price).to_integral_value() if infer_market(snapshot.symbol) == "KR" else (notional / price)

    if qty <= 0 or notional <= 0:
        return _result(snapshot, approved, Decision.VETO, "주문 수량/금액이 0 입니다.", {"buying_power": str(power)})

    if notional > max_notional > 0:
        return _result(snapshot, approved, Decision.VETO, "1회 주문 한도를 초과합니다.", {"notional": dec_str(notional)})

    quantity = dec_str(qty, places=0 if infer_market(snapshot.symbol) == "KR" else None)
    if "." in quantity and infer_market(snapshot.symbol) == "KR":
        quantity = dec_str(qty, places=0)
    price_str = limit_price_str(snapshot.symbol, price)
    client_order_id = f"ql-{uuid4().hex[:16]}"
    payload = {
        "clientOrderId": client_order_id,
        "symbol": snapshot.symbol,
        "side": side,
        "orderType": "LIMIT",
        "timeInForce": "DAY",
        "quantity": quantity,
        "price": price_str,
        "confirmHighValueOrder": False,
    }

    live = live_trading_enabled(cfg)
    if live:
        raw = data.create_order(payload)  # type: ignore[attr-defined]
        mode = "live"
        fill = {"orderId": raw.get("orderId"), "payload": payload}
    else:
        fill = paper.fill(
            symbol=snapshot.symbol,
            side=side.lower(),
            quantity=to_decimal(quantity),
            price=to_decimal(price_str),
            currency=currency,
        )
        mode = "dry_run"
        raw = {"orderId": fill["order_id"], "clientOrderId": client_order_id}

    return _result(
        snapshot,
        approved,
        approved.decision,
        f"{mode} 주문을 기록했습니다.",
        {"mode": mode, "payload": payload, "fill": fill, "response": raw},
        limit_hint=price_str,
    )


def _result(
    snapshot: MarketSnapshot,
    approved: AgentBrief,
    decision: Decision,
    reason: str,
    evidence: dict,
    limit_hint: str | None = None,
) -> AgentBrief:
    return AgentBrief(
        agent="execution",
        symbol=snapshot.symbol,
        market=snapshot.market or infer_market(snapshot.symbol),
        as_of=snapshot.as_of or datetime.now(timezone.utc),
        decision=decision,
        score=approved.score,
        size_hint=approved.size_hint,
        reasons=[reason, *approved.reasons[:2]],
        evidence=evidence,
        thesis=approved.thesis,
        limit_hint=limit_hint or approved.limit_hint,
        urgency=approved.urgency,
        risk_flags=approved.risk_flags,
    )
