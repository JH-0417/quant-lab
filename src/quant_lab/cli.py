from __future__ import annotations

import json
from typing import Optional

import typer

from quant_lab.agents.orchestrator import run_symbol
from quant_lab.broker.factory import has_toss_credentials, market_data
from quant_lab.config import live_trading_enabled, load_yaml
from quant_lab.paper.broker import PaperBroker
from quant_lab.paper.ledger import recent_runs

app = typer.Typer(no_args_is_help=True, add_completion=False)


@app.command()
def scan(
    symbols: Optional[str] = typer.Option(None, help="콤마 구분 종목. 없으면 watchlist"),
) -> None:
    """기업분석·타이밍·리스크만 보고 주문은 넣지 않습니다."""
    for symbol in _symbols(symbols):
        result = run_symbol(symbol, place=False)
        typer.echo(_short(result))


@app.command()
def run(
    symbols: Optional[str] = typer.Option(None, help="콤마 구분 종목. 없으면 watchlist"),
) -> None:
    """역할 에이전트를 돌리고 dry-run Paper 주문을 기록합니다. 실주문은 live 스위치가 켜져 있을 때만."""
    paper = PaperBroker.load()
    data = market_data()
    for symbol in _symbols(symbols):
        result = run_symbol(symbol, data=data, paper=paper)
        typer.echo(_short(result))
    if live_trading_enabled():
        typer.secho("실주문 스위치가 켜져 있습니다. 체결은 토스 계좌에 반영됩니다.", fg=typer.colors.RED)
    else:
        typer.secho("dry-run: 토스 실주문은 나가지 않았습니다.", fg=typer.colors.GREEN)


@app.command("status")
def status() -> None:
    paper = PaperBroker.load()
    typer.echo(json.dumps(paper.to_dict(), ensure_ascii=False, indent=2))
    typer.echo("최근 실행:")
    typer.echo(json.dumps(recent_runs(), ensure_ascii=False, indent=2))


@app.command("live-check")
def live_check() -> None:
    live = live_trading_enabled()
    typer.echo(f"toss_credentials: {has_toss_credentials()}")
    typer.echo(f"live_trading_enabled: {live}")
    if not live:
        typer.echo("실주문을 켜려면 configs/default.yaml 과 QUANT_LAB_LIVE=true 가 모두 필요합니다.")


def _symbols(raw: str | None) -> list[str]:
    items = [item.strip() for item in raw.split(",") if item.strip()] if raw else list(load_yaml().get("watchlist") or [])
    return [_normalize_symbol(item) for item in items]


def _normalize_symbol(symbol: str) -> str:
    if symbol.isdigit() and len(symbol) < 6:
        return symbol.zfill(6)
    return symbol


def _short(result: dict) -> str:
    risk = result.get("risk") or {}
    execution = result.get("execution") or {}
    mode = (execution.get("evidence") or {}).get("mode", "scan")
    return (
        f"{result['symbol']} research={result['research']['decision']} "
        f"timing={result['timing']['decision']} risk={risk.get('decision')} "
        f"exec={execution.get('decision', '-')} mode={mode}"
    )


if __name__ == "__main__":
    app()
