from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from quant_lab.config import data_path, ensure_dirs, load_yaml

_KIND = {
    "raw": "raw_dir",
    "processed": "processed_dir",
    "universe": "universe_dir",
    "features": "features_dir",
    "runs": "runs_dir",
}


def _table_path(kind: str, name: str) -> Path:
    cfg = load_yaml()
    ensure_dirs(cfg)
    return data_path(cfg, _KIND[kind]) / f"{name}.parquet"


def write_table(kind: str, name: str, frame: pd.DataFrame) -> Path:
    path = _table_path(kind, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(path, index=False)
    return path


def read_table(kind: str, name: str) -> pd.DataFrame:
    path = _table_path(kind, name)
    if not path.exists():
        return pd.DataFrame()
    return pd.read_parquet(path)


def write_json(kind: str, name: str, payload: dict) -> Path:
    cfg = load_yaml()
    ensure_dirs(cfg)
    path = data_path(cfg, _KIND[kind]) / f"{name}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return path
