from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_DOWN
from zoneinfo import ZoneInfo

from quant_lab.agents.brief import AgentBrief, Decision
from quant_lab.broker.factory import MarketData
from quant_lab.config import live_trading_enabled, load_yaml, trading_halted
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
    if side == "BUY" and trading_halted():
        return _result(
            snapshot,
            approved,
            Decision.VETO,
            "긴급 정지 상태라 신규 매수를 차단합니다.",
            {"halted": True},
        )
    market = snapshot.market or infer_market(snapshot.symbol)
    currency = snapshot.currency or infer_currency(snapshot.symbol)
    price = to_decimal(approved.limit_hint or snapshot.last_price or "0")
    if price <= 0:
        return _result(snapshot, approved, Decision.VETO, "가격을 확인할 수 없어 주문을 중단합니다.", {})
    if side == "BUY":
        strategy = cfg.get("strategy") or {}
        max_age = int(strategy.get("max_snapshot_age_seconds") or 120)
        as_of = snapshot.as_of
        if as_of.tzinfo is None:
            as_of = as_of.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) - as_of.astimezone(timezone.utc) > timedelta(seconds=max_age):
            return _result(
                snapshot,
                approved,
                Decision.VETO,
                "시세 데이터가 오래되어 신규 매수를 차단합니다.",
                {"snapshot_as_of": snapshot.as_of.isoformat(), "max_age_seconds": max_age},
            )
        previous_close = _completed_previous_close(snapshot, market)
        current_price = to_decimal(snapshot.last_price)
        gap_limit = Decimal(str(strategy.get("open_gap_limit_pct") or 0.01))
        if previous_close is None or current_price <= 0:
            return _result(
                snapshot,
                approved,
                Decision.VETO,
                "전일 종가 또는 현재 가격을 확인할 수 없어 신규 매수를 차단합니다.",
                {},
            )
        gap = abs(current_price - previous_close) / previous_close
        if gap > gap_limit:
            return _result(
                snapshot,
                approved,
                Decision.VETO,
                f"개장 가격 차이 {gap:.2%}가 허용 범위 {gap_limit:.2%}를 넘어 매수를 취소합니다.",
                {"previous_close": str(previous_close), "current_price": str(current_price), "gap": str(gap)},
            )

    live = live_trading_enabled(cfg)
    if live:
        open_orders = data.get_orders(status="OPEN", symbol=snapshot.symbol)
        if _order_items(open_orders):
            return _result(
                snapshot,
                approved,
                Decision.VETO,
                "같은 종목의 미체결 주문이 있어 새 주문을 차단합니다.",
                {"open_order_count": len(_order_items(open_orders))},
            )

    max_notional = to_decimal((cfg.get("risk", {}).get("max_order_notional") or {}).get(currency, "0"))
    power = (
        to_decimal(data.buying_power(currency).get("cashBuyingPower"))
        if live
        else paper.cash.get(currency, Decimal("0"))
    )
    requested_notional = power * Decimal(str(approved.size_hint))
    notional = min(max_notional, requested_notional) if max_notional > 0 else requested_notional

    if side == "SELL":
        qty = (
            to_decimal(data.sellable_quantity(snapshot.symbol).get("sellableQuantity"))
            if live
            else paper.position_qty(snapshot.symbol)
        )
        notional = qty * price
    else:
        qty = (
            (notional / price).to_integral_value(rounding=ROUND_DOWN)
            if market == "KR"
            else notional / price
        )
        if market == "KR":
            notional = qty * price

    if qty <= 0 or notional <= 0:
        return _result(snapshot, approved, Decision.VETO, "주문 수량/금액이 0 입니다.", {"buying_power": str(power)})

    if side == "BUY" and notional > max_notional > 0:
        return _result(snapshot, approved, Decision.VETO, "1회 주문 한도를 초과합니다.", {"notional": dec_str(notional)})

    quantity = dec_str(qty, places=0 if market == "KR" else None)
    price_str = limit_price_str(snapshot.symbol, price)
    order_day = snapshot.as_of.date().strftime("%Y%m%d")
    client_order_id = f"ql-{order_day}-{market}-{snapshot.symbol}-{side}"
    if not paper.reserve_order_key(client_order_id):
        return _result(
            snapshot,
            approved,
            Decision.VETO,
            "같은 거래일의 동일 주문이 이미 기록되어 중복 주문을 차단합니다.",
            {"order_key": client_order_id},
        )
    # 주문을 보내기 전에 키를 디스크에 기록해 응답 유실·프로세스 종료 후 재주문을 막습니다.
    paper.save()

    payload = _order_payload(
        symbol=snapshot.symbol,
        market=market,
        side=side,
        quantity=quantity,
        notional=notional,
        price=price_str,
        client_order_id=client_order_id,
    )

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


def _order_payload(
    *,
    symbol: str,
    market: str,
    side: str,
    quantity: str,
    notional: Decimal,
    price: str,
    client_order_id: str,
) -> dict:
    payload = {
        "clientOrderId": client_order_id,
        "symbol": symbol,
        "side": side,
        "confirmHighValueOrder": False,
    }
    if market == "US":
        payload["orderType"] = "MARKET"
        if side == "BUY":
            payload["orderAmount"] = dec_str(notional, places=2)
        else:
            payload["quantity"] = quantity
        return payload

    payload.update(
        {
            "orderType": "LIMIT",
            "timeInForce": "DAY",
            "quantity": quantity,
            "price": price,
        }
    )
    return payload


def _order_items(response: object) -> list[dict]:
    if isinstance(response, list):
        return [item for item in response if isinstance(item, dict)]
    if isinstance(response, dict):
        for key in ("items", "orders", "content"):
            rows = response.get(key)
            if isinstance(rows, list):
                return [item for item in rows if isinstance(item, dict)]
    return []


def _completed_previous_close(snapshot: MarketSnapshot, market: str) -> Decimal | None:
    timezone_name = "Asia/Seoul" if market == "KR" else "America/New_York"
    as_of = snapshot.as_of
    if as_of.tzinfo is None:
        as_of = as_of.replace(tzinfo=timezone.utc)
    market_now = as_of.astimezone(ZoneInfo(timezone_name))
    dated: list[tuple[datetime, Decimal]] = []
    fallback: list[Decimal] = []
    for row in snapshot.candles_1d:
        close = to_decimal(row.get("closePrice") or row.get("close"))
        if close <= 0:
            continue
        fallback.append(close)
        raw_timestamp = row.get("timestamp") or row.get("dateTime") or row.get("date")
        if not raw_timestamp:
            continue
        try:
            parsed = datetime.fromisoformat(str(raw_timestamp).replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=ZoneInfo(timezone_name))
            local = parsed.astimezone(ZoneInfo(timezone_name))
        except ValueError:
            continue
        if local.date() < market_now.date():
            dated.append((local, close))
    if dated:
        return max(dated, key=lambda item: item[0])[1]
    return fallback[0] if fallback else None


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
