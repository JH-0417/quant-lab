from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from quant_lab.agents import execution, research, risk, timing
from quant_lab.agents.brief import AgentBrief, Decision
from quant_lab.agents.llm import attach_thesis
from quant_lab.broker.factory import MarketData, market_data
from quant_lab.config import live_trading_enabled, load_yaml
from quant_lab.data.money import infer_market
from quant_lab.data.schemas import MarketSnapshot
from quant_lab.paper.broker import PaperBroker
from quant_lab.paper.ledger import record_run


def run_symbol(
    symbol: str,
    data: MarketData | None = None,
    paper: PaperBroker | None = None,
    cfg: dict | None = None,
    snapshot: MarketSnapshot | None = None,
    place: bool = True,
    record: bool = True,
) -> dict[str, Any]:
    cfg = cfg or load_yaml()
    data = data or market_data()
    paper = paper or PaperBroker.load()
    if symbol.isdigit() and len(symbol) < 6:
        symbol = symbol.zfill(6)
    snapshot = snapshot or data.snapshot(symbol)
    holdings = (
        data.holdings()
        if live_trading_enabled(cfg)
        else paper.holdings({snapshot.symbol: snapshot.last_price} if snapshot.last_price is not None else None)
    )

    research_brief = attach_thesis(research.analyze(snapshot, cfg))
    timing_brief = attach_thesis(timing.analyze(snapshot, cfg))
    proposal = combine(research_brief, timing_brief, snapshot, cfg)
    risk_brief = risk.review(snapshot, proposal, holdings=holdings, daily_pnl=paper.daily_pnl(), cfg=cfg)
    exec_brief = None
    if place:
        exec_brief = execution.execute(snapshot, risk_brief, data=data, paper=paper, cfg=cfg)
        paper.save()

    result = {
        "symbol": symbol,
        "market": snapshot.market,
        "research": research_brief.model_dump(mode="json"),
        "timing": timing_brief.model_dump(mode="json"),
        "proposal": proposal.model_dump(mode="json"),
        "risk": risk_brief.model_dump(mode="json"),
        "execution": exec_brief.model_dump(mode="json") if exec_brief else None,
    }
    if record:
        record_run(result)
    return result


def combine(
    research_brief: AgentBrief,
    timing_brief: AgentBrief,
    snapshot: MarketSnapshot,
    cfg: dict | None = None,
) -> AgentBrief:
    cfg = (cfg or load_yaml()).get("agents", {})
    if timing_brief.decision is Decision.SELL:
        return _proposal(
            snapshot,
            Decision.SELL,
            timing_brief.score,
            1.0,
            ["MACD 하락 교차가 확인되어 매도합니다."],
            research_brief,
            timing_brief,
            thesis=timing_brief.thesis,
        )
    if research_brief.decision is Decision.VETO:
        return _proposal(snapshot, Decision.VETO, 0.0, 0.0, ["기업분석이 차단했습니다."], research_brief, timing_brief)

    research_w = float(cfg.get("research_weight") or 0.45)
    timing_w = float(cfg.get("timing_weight") or 0.55)
    score = research_brief.score * research_w + timing_brief.score * timing_w
    buy_min = float(cfg.get("buy_score_min") or 0.58)
    sell_min = float(cfg.get("sell_score_min") or 0.58)

    decisions = {research_brief.decision, timing_brief.decision}
    if Decision.BUY in decisions and Decision.SELL in decisions:
        decision = Decision.HOLD
        reasons = ["기업분석과 타이밍이 반대 방향이라 관망합니다."]
        size = 0.0
    elif research_brief.decision is Decision.BUY and timing_brief.decision is Decision.BUY and score >= buy_min:
        decision = Decision.BUY
        reasons = ["기업분석과 매수 타이밍이 동의했습니다."]
        size = min(research_brief.size_hint, timing_brief.size_hint) or 0.25
    elif research_brief.decision is Decision.SELL and timing_brief.decision is Decision.SELL and (1 - score) >= sell_min * 0.5:
        decision = Decision.SELL
        reasons = ["기업분석과 매도 타이밍이 동의했습니다."]
        size = max(research_brief.size_hint, timing_brief.size_hint, 0.3)
    else:
        decision = Decision.HOLD
        reasons = ["합의 점수가 기준에 못 미쳐 관망합니다."]
        size = 0.0

    thesis = " ".join(part for part in (research_brief.thesis, timing_brief.thesis) if part)
    return _proposal(
        snapshot,
        decision,
        score,
        size,
        reasons,
        research_brief,
        timing_brief,
        thesis=thesis,
    )


def _proposal(
    snapshot: MarketSnapshot,
    decision: Decision,
    score: float,
    size_hint: float,
    reasons: list[str],
    research_brief: AgentBrief,
    timing_brief: AgentBrief,
    thesis: str = "",
) -> AgentBrief:
    return AgentBrief(
        agent="orchestrator",
        symbol=snapshot.symbol,
        market=snapshot.market or infer_market(snapshot.symbol),
        as_of=snapshot.as_of or datetime.now(timezone.utc),
        decision=decision,
        score=round(min(max(score, 0.0), 1.0), 4),
        size_hint=size_hint,
        reasons=reasons,
        evidence={
            "research_decision": research_brief.decision.value,
            "timing_decision": timing_brief.decision.value,
            "research_score": research_brief.score,
            "timing_score": timing_brief.score,
        },
        thesis=thesis,
        limit_hint=timing_brief.limit_hint,
        urgency=timing_brief.urgency,
        risk_flags=list(dict.fromkeys(research_brief.risk_flags + timing_brief.risk_flags)),
    )
