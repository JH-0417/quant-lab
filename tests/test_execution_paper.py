from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from quant_lab.agents.brief import AgentBrief, Decision
from quant_lab.agents.execution import execute
from quant_lab.agents.llm import attach_thesis, _assert_locked
from quant_lab.agents.orchestrator import run_symbol
from quant_lab.broker.fixtures import FixtureClient
from quant_lab.broker.toss import TossClient
from quant_lab.config import require_live_trading
from quant_lab.paper.broker import PaperBroker


class RecordingClient(FixtureClient):
    def __init__(self) -> None:
        self.orders: list[dict] = []

    def create_order(self, payload: dict) -> dict:
        self.orders.append(payload)
        return {"orderId": "live-1", "clientOrderId": payload.get("clientOrderId")}


def _buy_brief(symbol: str = "005930") -> AgentBrief:
    return AgentBrief(
        agent="risk",
        symbol=symbol,
        market="KR",
        as_of=datetime.now(timezone.utc),
        decision=Decision.BUY,
        score=0.8,
        size_hint=0.3,
        limit_hint="72100",
    )


def test_dry_run_does_not_call_live_order(tmp_path: Path) -> None:
    data = RecordingClient()
    paper = PaperBroker(persist_path=tmp_path / "paper.json")
    snapshot = data.snapshot("005930")
    brief = execute(snapshot, _buy_brief(), data=data, paper=paper)
    assert brief.evidence["mode"] == "dry_run"
    assert data.orders == []
    assert paper.fills
    assert all(isinstance(paper.fills[0][key], str) for key in ("quantity", "price"))


def test_order_payload_uses_decimal_strings(tmp_path: Path) -> None:
    data = RecordingClient()
    paper = PaperBroker(persist_path=tmp_path / "paper.json")
    snapshot = data.snapshot("005930")
    brief = execute(snapshot, _buy_brief(), data=data, paper=paper)
    payload = brief.evidence["payload"]
    assert payload["quantity"].isdigit()
    assert payload["price"].isdigit()
    assert payload["confirmHighValueOrder"] is False


def test_us_buy_uses_market_amount_order(tmp_path: Path) -> None:
    data = RecordingClient()
    paper = PaperBroker(persist_path=tmp_path / "paper.json")
    snapshot = data.snapshot("AAPL")
    brief = AgentBrief(
        agent="risk",
        symbol="AAPL",
        market="US",
        as_of=snapshot.as_of,
        decision=Decision.BUY,
        score=0.8,
        size_hint=0.15,
        limit_hint=str(snapshot.last_price),
    )
    result = execute(snapshot, brief, data=data, paper=paper)
    payload = result.evidence["payload"]
    assert payload["orderType"] == "MARKET"
    assert payload["orderAmount"] == "54.00"
    assert "quantity" not in payload
    assert "price" not in payload


def test_duplicate_order_is_blocked(tmp_path: Path) -> None:
    data = RecordingClient()
    paper = PaperBroker(persist_path=tmp_path / "paper.json")
    snapshot = data.snapshot("005930")
    first = execute(snapshot, _buy_brief(), data=data, paper=paper)
    second = execute(snapshot, _buy_brief(), data=data, paper=paper)
    assert first.decision is Decision.BUY
    assert second.decision is Decision.VETO
    assert len(paper.fills) == 1


def test_buy_is_blocked_when_opening_gap_is_too_large(tmp_path: Path) -> None:
    data = RecordingClient()
    paper = PaperBroker(persist_path=tmp_path / "paper.json")
    snapshot = data.snapshot("005930")
    snapshot.last_price = Decimal("80000")
    result = execute(snapshot, _buy_brief(), data=data, paper=paper)
    assert result.decision is Decision.VETO
    assert "가격 차이" in result.reasons[0]
    assert paper.fills == []


def test_buy_is_blocked_for_stale_snapshot(tmp_path: Path) -> None:
    data = RecordingClient()
    paper = PaperBroker(persist_path=tmp_path / "paper.json")
    snapshot = data.snapshot("005930")
    snapshot.as_of = datetime.now(timezone.utc) - timedelta(minutes=10)
    result = execute(snapshot, _buy_brief(), data=data, paper=paper)
    assert result.decision is Decision.VETO
    assert "오래되어" in result.reasons[0]


def test_paper_fill_reduces_cash(tmp_path: Path) -> None:
    paper = PaperBroker(persist_path=tmp_path / "paper.json")
    before = paper.cash["KRW"]
    paper.fill("005930", "buy", Decimal("2"), Decimal("72000"), "KRW")
    assert paper.cash["KRW"] < before
    assert paper.position_qty("005930") == Decimal("2")


def test_paper_usd_cash_is_initialized_from_exchange_rate(tmp_path: Path) -> None:
    paper = PaperBroker(persist_path=tmp_path / "paper.json")
    paper.initialize_usd_cash(Decimal("1400"))
    assert paper.cash["USD"] == Decimal("500000") / Decimal("1400")
    assert paper.initialized_usd_krw_rate == Decimal("1400")


def test_live_switch_blocks_toss_order(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("quant_lab.config.live_trading_enabled", lambda cfg=None: False)
    with pytest.raises(RuntimeError, match="실주문"):
        require_live_trading()
    client = TossClient(client_id="x", client_secret="y")
    with pytest.raises(RuntimeError, match="실주문"):
        client.create_order(
            {
                "symbol": "005930",
                "side": "BUY",
                "orderType": "LIMIT",
                "quantity": "1",
                "price": "70000",
            }
        )


def test_llm_cannot_change_locked_fields() -> None:
    brief = _buy_brief()
    before = brief.model_dump()
    updated = attach_thesis(brief)
    _assert_locked(before, updated)
    assert updated.decision is brief.decision
    assert updated.limit_hint == brief.limit_hint
    assert updated.thesis


def test_orchestrator_pads_kr_symbol(tmp_path: Path) -> None:
    paper = PaperBroker(persist_path=tmp_path / "paper.json")
    result = run_symbol("5930", data=FixtureClient(), paper=paper, record=False, place=False)
    assert result["symbol"] == "005930"


def test_orchestrator_dry_run_pipeline(tmp_path: Path) -> None:
    paper = PaperBroker(persist_path=tmp_path / "paper.json")
    result = run_symbol("005930", data=FixtureClient(), paper=paper, record=False)
    assert result["research"]["decision"] == "buy"
    assert result["risk"]["decision"] in {"buy", "hold", "veto"}
    assert result["execution"]["evidence"]["mode"] == "dry_run"


def test_orchestrator_vetoes_risk_name(tmp_path: Path) -> None:
    paper = PaperBroker(persist_path=tmp_path / "paper.json")
    result = run_symbol("RISK01", data=FixtureClient(), paper=paper, record=False)
    assert result["research"]["decision"] == "veto"
    assert result["execution"]["decision"] == "veto"
    assert paper.fills == []
