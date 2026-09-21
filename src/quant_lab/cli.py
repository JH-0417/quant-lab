from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from typing import Optional

import typer

from quant_lab.agents.orchestrator import run_symbol
from quant_lab.backtest import backtest_symbol, load_ohlcv
from quant_lab.broker.factory import has_toss_credentials, market_data
from quant_lab.config import (
    data_path,
    ensure_dirs,
    halt_trading,
    live_trading_enabled,
    load_yaml,
    resume_trading,
    trading_halted,
)
from quant_lab.paper.broker import PaperBroker
from quant_lab.paper.ledger import recent_runs
from quant_lab.reporting import record_and_notify

app = typer.Typer(no_args_is_help=True, add_completion=False)


@app.command()
def scan(
    symbols: Optional[str] = typer.Option(None, help="콤마 구분 종목. 없으면 watchlist"),
) -> None:
    """기업분석·타이밍·리스크만 보고 주문은 넣지 않습니다."""
    results = []
    for symbol in _symbols(symbols):
        result = run_symbol(symbol, place=False)
        results.append(result)
        typer.echo(_short(result))
    _report(results, "candidates")


@app.command()
def run(
    symbols: Optional[str] = typer.Option(None, help="콤마 구분 종목. 없으면 watchlist"),
) -> None:
    """역할 에이전트를 돌리고 dry-run Paper 주문을 기록합니다. 실주문은 live 스위치가 켜져 있을 때만."""
    data = market_data()
    paper = PaperBroker.load()
    if paper.initialized_usd_krw_rate is None:
        exchange = data.get_exchange_rate("USD", "KRW")
        rate = exchange.get("rate") or exchange.get("midRate")
        if rate:
            paper.initialize_usd_cash(Decimal(str(rate)))
            paper.save()
    results = []
    for symbol in _symbols(symbols):
        result = run_symbol(symbol, data=data, paper=paper)
        results.append(result)
        typer.echo(_short(result))
    _report(results, "orders")
    if live_trading_enabled():
        typer.secho("실주문 스위치가 켜져 있습니다. 체결은 토스 계좌에 반영됩니다.", fg=typer.colors.RED)
    else:
        typer.secho("dry-run: 토스 실주문은 나가지 않았습니다.", fg=typer.colors.GREEN)


@app.command("status")
def status() -> None:
    paper = PaperBroker.load()
    typer.echo(f"emergency_halt: {trading_halted()}")
    typer.echo(json.dumps(paper.to_dict(), ensure_ascii=False, indent=2))
    typer.echo("최근 실행:")
    typer.echo(json.dumps(recent_runs(), ensure_ascii=False, indent=2))


@app.command("live-check")
def live_check() -> None:
    live = live_trading_enabled()
    typer.echo(f"toss_credentials: {has_toss_credentials()}")
    typer.echo(f"live_trading_enabled: {live}")
    typer.echo(f"emergency_halt: {trading_halted()}")
    if not live:
        typer.echo("실주문을 켜려면 configs/default.yaml 과 QUANT_LAB_LIVE=true 가 모두 필요합니다.")


@app.command()
def backtest(
    file: Path = typer.Option(..., exists=True, dir_okay=False, help="CSV 또는 Parquet OHLCV 파일"),
    symbol: str = typer.Option(..., help="시험할 종목 심볼"),
    market: str = typer.Option(..., help="KR 또는 US"),
) -> None:
    """완료된 일봉 파일로 MACD·RSI 전략을 백테스트합니다."""
    market = market.upper()
    if market not in {"KR", "US"}:
        raise typer.BadParameter("market 은 KR 또는 US 이어야 합니다.")
    cfg = load_yaml()
    currency = "KRW" if market == "KR" else "USD"
    bars = load_ohlcv(file, symbol)
    result = backtest_symbol(
        symbol=symbol,
        market=market,
        bars=bars,
        initial_cash=Decimal(str((cfg.get("paper", {}).get("initial_cash") or {})[currency])),
        stop_loss_pct=Decimal(str(cfg["risk"]["stop_loss_pct"])),
        take_profit_pct=Decimal(str(cfg["risk"]["take_profit_pct"])),
        risk_per_trade_pct=Decimal(str(cfg["risk"]["risk_per_trade_pct"])),
        max_holding_days=int(cfg["strategy"]["max_holding_days"]),
        gap_limit_pct=Decimal(str(cfg["strategy"]["open_gap_limit_pct"])),
        commission_bps=Decimal(str(cfg["costs"][market]["commission_bps"])),
        sell_tax_bps=Decimal(str(cfg["costs"][market]["sell_tax_bps"])),
        slippage_bps=Decimal(str(cfg["paper"]["slippage_bps"])),
    )
    payload = result.to_dict()
    ensure_dirs(cfg)
    directory = data_path(cfg, "runs_dir") / "backtests"
    directory.mkdir(parents=True, exist_ok=True)
    output = directory / f"{market}_{symbol}.json"
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    typer.echo(json.dumps({key: value for key, value in payload.items() if key != "trades"}, ensure_ascii=False, indent=2))
    typer.echo(f"result: {output}")


@app.command()
def halt(reason: str = typer.Option("사용자 긴급 정지", help="정지 이유")) -> None:
    """신규 매수를 즉시 차단하며 재시작 후에도 유지합니다."""
    halt_trading(reason)
    typer.secho("긴급 정지: 신규 매수가 차단되었습니다.", fg=typer.colors.RED)


@app.command("resume")
def resume_command(
    confirm: bool = typer.Option(False, "--confirm", help="긴급 정지를 명시적으로 해제"),
) -> None:
    """긴급 정지를 해제합니다. --confirm 이 반드시 필요합니다."""
    if not confirm:
        raise typer.BadParameter("긴급 정지를 해제하려면 --confirm 을 지정하세요.")
    resume_trading()
    typer.secho("긴급 정지를 해제했습니다.", fg=typer.colors.YELLOW)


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


def _report(results: list[dict], kind: str) -> None:
    if not results:
        return
    path, discord_sent = record_and_notify(results, kind=kind)
    typer.echo(f"report: {path}")
    typer.echo(f"discord_sent: {discord_sent}")


if __name__ == "__main__":
    app()
