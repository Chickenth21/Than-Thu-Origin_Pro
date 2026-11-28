from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List

import yaml


@dataclass
class DeviceConfig:
    """Configuration for a single LDPlayer instance/account."""

    name: str
    device_id: str
    ld_index: int
    account_name: str
    enabled: bool = True
    notes: str = ""


@dataclass
class BotConfig:
    """Unified multi-file YAML configuration rooted at thanthu_bot/config."""

    root: Path
    global_cfg: Dict[str, Any]
    devices: List[DeviceConfig]
    telegram: Dict[str, Any]
    schedule: Dict[str, Any]
    spend_policy: Dict[str, Any]
    regions: Dict[str, Any]
    events_registry: Dict[str, Any]


def _read_yaml(path: Path) -> Dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"Missing required config file: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def load_bot_config(bot_root: Path) -> BotConfig:
    """Load all 5 modular YAML configs from bot_root/config."""
    cfg_dir = bot_root / "config"
    dev_doc = _read_yaml(cfg_dir / "devices.yaml")
    schedule = _read_yaml(cfg_dir / "schedule.yaml")
    spend_policy = _read_yaml(cfg_dir / "spend_policy.yaml")
    regions = _read_yaml(cfg_dir / "regions.yaml")
    events_registry = _read_yaml(cfg_dir / "events_registry.yaml")

    devices: List[DeviceConfig] = []
    for raw in dev_doc.get("devices", []):
        devices.append(
            DeviceConfig(
                name=str(raw["name"]),
                device_id=str(raw["device_id"]),
                ld_index=int(raw.get("ld_index", 0)),
                account_name=str(raw.get("account_name", raw["name"])),
                enabled=bool(raw.get("enabled", True)),
                notes=str(raw.get("notes", "")),
            )
        )

    return BotConfig(
        root=bot_root,
        global_cfg=dev_doc.get("global", {}),
        devices=devices,
        telegram=dev_doc.get("telegram", {}),
        schedule=schedule,
        spend_policy=spend_policy,
        regions=regions,
        events_registry=events_registry,
    )
