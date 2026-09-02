from __future__ import annotations

import json

import httpx

from quant_lab.agents.brief import LOCKED_FIELDS, AgentBrief
from quant_lab.config import settings


def attach_thesis(brief: AgentBrief) -> AgentBrief:
    """LLM은 thesis와 설명 문장만 추가한다. 수량·가격·결정은 잠근다."""
    snapshot_before = brief.model_dump()
    text = _generate(brief)
    updated = brief.model_copy(update={"thesis": text})
    _assert_locked(snapshot_before, updated)
    return updated


def _assert_locked(before: dict, after: AgentBrief) -> None:
    after_dump = after.model_dump()
    for field in LOCKED_FIELDS:
        if before.get(field) != after_dump.get(field):
            raise RuntimeError(f"LLM이 잠긴 필드 {field} 를 변경하려고 했습니다.")


def _generate(brief: AgentBrief) -> str:
    cfg = settings()
    provider = (cfg.llm_provider or "none").lower()
    if provider in {"", "none"} or not cfg.llm_api_key:
        return _fallback(brief)
    prompt = (
        "다음 주식 에이전트 brief를 한국어 2~3문장으로 요약하세요. "
        "매수/매도 수량이나 가격을 새로 제안하지 마세요. 이미 정해진 결정과 이유만 설명하세요.\n"
        + json.dumps(brief.model_dump(mode="json"), ensure_ascii=False)
    )
    try:
        if provider == "anthropic":
            return _anthropic(prompt, cfg.llm_api_key, cfg.llm_model or "claude-sonnet-4-20250514")
        if provider == "openai":
            return _openai(prompt, cfg.llm_api_key, cfg.llm_model or "gpt-4.1-mini")
    except Exception:
        return _fallback(brief)
    return _fallback(brief)


def _fallback(brief: AgentBrief) -> str:
    joined = " ".join(brief.reasons) or "추가 코멘트가 없습니다."
    return f"{brief.symbol} {brief.decision.value}: {joined}"


def _anthropic(prompt: str, api_key: str, model: str) -> str:
    response = httpx.post(
        "https://api.anthropic.com/v1/messages",
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        json={
            "model": model,
            "max_tokens": 240,
            "messages": [{"role": "user", "content": prompt}],
        },
        timeout=20,
    )
    response.raise_for_status()
    content = response.json()["content"][0]["text"]
    return str(content).strip()


def _openai(prompt: str, api_key: str, model: str) -> str:
    response = httpx.post(
        "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.2,
        },
        timeout=20,
    )
    response.raise_for_status()
    return str(response.json()["choices"][0]["message"]["content"]).strip()
