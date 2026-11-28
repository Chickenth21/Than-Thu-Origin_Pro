from __future__ import annotations

from typing import Any, Tuple

import numpy as np


class EventPlugin:
    """Base interface for hot-swappable Tier 3 weekly/7-day event plugins."""

    name: str = "base_plugin"
    keywords: Tuple[str, ...] = ()

    def __init__(self, keywords: Tuple[str, ...] | None = None) -> None:
        if keywords:
            self.keywords = tuple(keywords)

    def matches(self, label_compact: str, header_norm: str, banner_norm: str) -> bool:
        hay_space = f"{header_norm} {banner_norm}"
        hay_compact = f"{label_compact} {header_norm.replace(' ', '')} {banner_norm.replace(' ', '')}"
        return any(kw in hay_space or kw.replace(" ", "") in hay_compact for kw in self.keywords)

    def execute(self, scanner: Any, cur_img: np.ndarray) -> bool:
        raise NotImplementedError
