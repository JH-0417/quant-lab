from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class Decision(str, Enum):
    BUY = "buy"
    SELL = "sell"
    HOLD = "hold"
    VETO = "veto"


class AgentBrief(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent: Literal["research", "timing", "risk", "execution", "orchestrator"]
    symbol: str
    market: str
    as_of: datetime
    decision: Decision
    score: float = Field(ge=0.0, le=1.0)
    size_hint: float = Field(ge=0.0, le=1.0, default=0.0)
    reasons: list[str] = Field(default_factory=list)
    evidence: dict[str, Any] = Field(default_factory=dict)
    thesis: str = ""
    limit_hint: str | None = None
    urgency: float = Field(ge=0.0, le=1.0, default=0.0)
    risk_flags: list[str] = Field(default_factory=list)


LOCKED_FIELDS = frozenset(
    {
        "decision",
        "score",
        "size_hint",
        "limit_hint",
        "urgency",
        "symbol",
        "market",
        "agent",
        "as_of",
    }
)
