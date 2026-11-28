from __future__ import annotations

import importlib
import logging
from typing import Any, Dict, List

from .base_plugin import EventPlugin

logger = logging.getLogger(__name__)


def load_enabled_plugins(events_registry: Dict[str, Any]) -> List[EventPlugin]:
    """Dynamically load enabled Tier 3 plugins declared in `config/events_registry.yaml`."""
    plugins: List[EventPlugin] = []
    entries = events_registry.get("plugins", {})
    if not isinstance(entries, dict):
        return plugins

    for plugin_id, spec in entries.items():
        if not isinstance(spec, dict) or not bool(spec.get("enabled", True)):
            continue
        mod_path = str(spec.get("module", "")).strip()
        if not mod_path:
            continue
        raw_kws = spec.get("keywords", [])
        kws = tuple(str(k).strip().lower() for k in raw_kws if str(k).strip()) if isinstance(raw_kws, list) else None
        try:
            mod = importlib.import_module(mod_path)
            factory = getattr(mod, "create_plugin", None)
            if callable(factory):
                inst = factory(keywords=kws)
                if isinstance(inst, EventPlugin):
                    plugins.append(inst)
        except Exception as exc:
            logger.warning("Không thể nạp event plugin '%s' (%s): %s", plugin_id, mod_path, exc)
    return plugins


__all__ = ["EventPlugin", "load_enabled_plugins"]
