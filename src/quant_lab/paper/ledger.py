from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from quant_lab.config import data_path, ensure_dirs, load_yaml


def record_run(result: dict) -> Path:
    ensure_dirs()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    symbol = result.get("symbol", "unknown")
    path = data_path(load_yaml(), "runs_dir") / f"{stamp}_{symbol}.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    _append_index(result, path)
    return path


def _append_index(result: dict, path: Path) -> None:
    index = data_path(load_yaml(), "runs_dir") / "index.jsonl"
    execution = result.get("execution") or {}
    row = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "symbol": result.get("symbol"),
        "decision": (result.get("risk") or {}).get("decision"),
        "mode": (execution.get("evidence") or {}).get("mode"),
        "path": str(path),
    }
    with index.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def recent_runs(limit: int = 10) -> list[dict]:
    index = data_path(load_yaml(), "runs_dir") / "index.jsonl"
    if not index.exists():
        return []
    lines = index.read_text(encoding="utf-8").strip().splitlines()
    return [json.loads(line) for line in lines[-limit:]]
