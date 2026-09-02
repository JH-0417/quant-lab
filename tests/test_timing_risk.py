from decimal import Decimal

from quant_lab.agents.brief import AgentBrief, Decision
from quant_lab.agents.risk import review
from quant_lab.agents.timing import analyze
from quant_lab.broker.fixtures import FixtureClient
from datetime import datetime, timezone


def test_timing_uses_orderbook_imbalance() -> None:
    snapshot = FixtureClient().snapshot("005930")
    brief = analyze(snapshot)
    assert brief.limit_hint is not None
    assert brief.evidence["imbalance"] > 0
    assert brief.decision in {Decision.BUY, Decision.HOLD}


def test_risk_vetoes_when_name_limit_reached() -> None:
    snapshot = FixtureClient().snapshot("035420")
    proposal = AgentBrief(
        agent="orchestrator",
        symbol="035420",
        market="KR",
        as_of=datetime.now(timezone.utc),
        decision=Decision.BUY,
        score=0.8,
        size_hint=0.3,
    )
    holdings = {
        "items": [
            {"symbol": "005930", "marketValue": "1000000"},
            {"symbol": "000660", "marketValue": "1000000"},
            {"symbol": "AAPL", "marketValue": "1000000"},
        ]
    }
    brief = review(snapshot, proposal, holdings=holdings)
    assert brief.decision is Decision.VETO


def test_risk_forces_stop_loss() -> None:
    snapshot = FixtureClient().snapshot("005930")
    snapshot.last_price = Decimal("50000")
    proposal = AgentBrief(
        agent="orchestrator",
        symbol="005930",
        market="KR",
        as_of=datetime.now(timezone.utc),
        decision=Decision.HOLD,
        score=0.4,
    )
    holdings = {"items": [{"symbol": "005930", "averagePrice": "72000", "marketValue": "50000"}]}
    brief = review(snapshot, proposal, holdings=holdings)
    assert brief.decision is Decision.SELL
    assert "stop_loss" in brief.risk_flags
