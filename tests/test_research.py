from quant_lab.agents.brief import Decision
from quant_lab.agents.research import analyze
from quant_lab.broker.fixtures import FixtureClient


def test_research_blocks_liquidation_name() -> None:
    snapshot = FixtureClient().snapshot("RISK01")
    brief = analyze(snapshot)
    assert brief.decision is Decision.VETO
    assert "LIQUIDATION_TRADING" in brief.risk_flags


def test_research_blocks_etf() -> None:
    snapshot = FixtureClient().snapshot("069500")
    brief = analyze(snapshot)
    assert brief.decision is Decision.VETO
    assert any("ETF" in flag for flag in brief.risk_flags)


def test_research_can_buy_common_share() -> None:
    snapshot = FixtureClient().snapshot("005930")
    brief = analyze(snapshot)
    assert brief.decision is Decision.BUY
    assert brief.score > 0.5
