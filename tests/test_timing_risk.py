from decimal import Decimal

from quant_lab.agents.brief import AgentBrief, Decision
from quant_lab.agents.orchestrator import combine
from quant_lab.agents.risk import review
from quant_lab.agents.timing import analyze, calculate_indicators
from quant_lab.broker.fixtures import FixtureClient
from datetime import datetime, timezone


def _candles_oldest_first(values: list[float]) -> list[dict]:
    return [{"closePrice": str(value)} for value in reversed(values)]


def test_timing_records_macd_and_rsi() -> None:
    snapshot = FixtureClient().snapshot("005930")
    brief = analyze(snapshot)
    assert brief.limit_hint is not None
    assert brief.evidence["macd_settings"] == [12, 26, 9]
    assert brief.evidence["rsi_period"] == 14
    assert brief.decision in {Decision.BUY, Decision.HOLD}


def test_timing_buys_only_when_macd_cross_and_rsi_are_valid() -> None:
    values = [120 - index for index in range(35)] + [85, 84, 83, 82, 95]
    snapshot = FixtureClient().snapshot("005930")
    snapshot.candles_1d = _candles_oldest_first(values)
    brief = analyze(snapshot)
    assert brief.decision is Decision.BUY
    assert brief.evidence["bullish_cross"] is True
    assert 40 <= brief.evidence["rsi"] <= 60


def test_timing_rejects_bullish_cross_when_rsi_is_too_high() -> None:
    values = [100] * 35 + [99, 98, 99, 101, 103]
    indicators = calculate_indicators(_candles_oldest_first(values))
    assert indicators is not None
    assert indicators["bullish_cross"] is True
    assert indicators["rsi"] > 60

    snapshot = FixtureClient().snapshot("005930")
    snapshot.candles_1d = _candles_oldest_first(values)
    assert analyze(snapshot).decision is Decision.HOLD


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
            {"symbol": "035720", "marketValue": "1000000"},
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


def test_macd_sell_is_not_blocked_by_research_veto() -> None:
    snapshot = FixtureClient().snapshot("RISK01")
    research = AgentBrief(
        agent="research",
        symbol="RISK01",
        market="US",
        as_of=snapshot.as_of,
        decision=Decision.VETO,
        score=0,
    )
    timing = AgentBrief(
        agent="timing",
        symbol="RISK01",
        market="US",
        as_of=snapshot.as_of,
        decision=Decision.SELL,
        score=0.2,
        size_hint=1,
    )
    assert combine(research, timing, snapshot).decision is Decision.SELL
