from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from quant_lab.config import data_path, ensure_dirs, load_yaml, settings


def build_candidate_report(results: list[dict[str, Any]], limit: int = 10) -> str:
    timestamp = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    ranked = sorted(
        results,
        key=lambda row: float((row.get("proposal") or {}).get("score") or 0),
        reverse=True,
    )[:limit]
    lines = [f"quant-lab 후보 보고서 ({timestamp})"]
    candidates = 0
    for index, row in enumerate(ranked, start=1):
        proposal = row.get("proposal") or {}
        timing = row.get("timing") or {}
        risk = row.get("risk") or {}
        evidence = timing.get("evidence") or {}
        decision = str(risk.get("decision") or proposal.get("decision") or "hold")
        if decision == "buy":
            candidates += 1
        lines.append(
            f"{index}. {row.get('symbol')} | {decision.upper()} | "
            f"규칙 {float(proposal.get('score') or 0):.1%} | "
            f"RSI {_number(evidence.get('rsi'), 2)} | "
            f"MACD {_number(evidence.get('macd'), 4)} | "
            f"비중 {float(risk.get('size_hint') or 0):.1%}"
        )
        reasons = list(risk.get("reasons") or proposal.get("reasons") or [])
        if reasons:
            lines.append(f"   이유: {reasons[0]}")
    if candidates == 0:
        lines.append("오늘 매수 후보 없음")
    lines.append("점수는 조건 적합도이며 상승 확률이나 수익 보장이 아닙니다.")
    return "\n".join(lines)


def save_report(message: str, kind: str = "candidates") -> Path:
    cfg = load_yaml()
    ensure_dirs(cfg)
    directory = data_path(cfg, "runs_dir") / "reports"
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = directory / f"{stamp}_{kind}.txt"
    path.write_text(message, encoding="utf-8")
    return path


def notify_discord(message: str) -> bool:
    webhook = settings().discord_webhook_url
    if not webhook:
        return False
    response = httpx.post(webhook, json={"content": message[:1900]}, timeout=10.0)
    response.raise_for_status()
    return True


def record_and_notify(results: list[dict[str, Any]], kind: str = "candidates") -> tuple[Path, bool]:
    message = build_candidate_report(results)
    path = save_report(message, kind=kind)
    try:
        sent = notify_discord(message)
    except httpx.HTTPError:
        sent = False
    return path, sent


def _number(value: object, places: int) -> str:
    if value is None:
        return "-"
    try:
        return f"{float(value):.{places}f}"
    except (TypeError, ValueError):
        return "-"
