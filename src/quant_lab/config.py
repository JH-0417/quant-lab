from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = ROOT / "configs" / "default.yaml"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    toss_client_id: str = ""
    toss_client_secret: str = ""
    toss_account_seq: str = ""
    quant_lab_live: bool = False
    llm_provider: str = "none"
    llm_api_key: str = ""
    llm_model: str = ""


def load_yaml(path: Path = DEFAULT_CONFIG) -> dict[str, Any]:
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def data_path(cfg: dict[str, Any], key: str) -> Path:
    return ROOT / cfg["paths"][key]


def ensure_dirs(cfg: dict[str, Any] | None = None) -> None:
    cfg = cfg or load_yaml()
    for key in cfg["paths"]:
        data_path(cfg, key).mkdir(parents=True, exist_ok=True)


def settings() -> Settings:
    return Settings()


def live_trading_enabled(cfg: dict[str, Any] | None = None) -> bool:
    cfg = cfg or load_yaml()
    return bool(cfg.get("project", {}).get("live_trading_enabled")) and bool(settings().quant_lab_live)


def require_live_trading(cfg: dict[str, Any] | None = None) -> None:
    if not live_trading_enabled(cfg):
        raise RuntimeError(
            "실주문이 꺼져 있습니다. configs/default.yaml 의 live_trading_enabled 와 "
            "QUANT_LAB_LIVE=true 를 모두 켠 뒤에만 Toss 주문 API를 호출합니다."
        )
