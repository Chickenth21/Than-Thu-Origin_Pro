from __future__ import annotations

from typing import Any, Tuple

import numpy as np

from .base_plugin import EventPlugin


class CarnivalPlugin(EventPlugin):
    """Tier 3 plugin for 5-Day Carnival & Mở Server Carnival (0 KC / 0 FXu)."""

    name = "carnival"
    keywords: Tuple[str, ...] = ("carnival", "le hoi", "mo server")

    def execute(self, scanner: Any, cur_img: np.ndarray) -> bool:
        row2 = scanner.ctx.bot_cfg.regions.get("events_coords", {}).get("row2", {})
        day_xs = [int(x) for x in row2.get("carnival_day_xs", [213, 375, 540, 705, 870])]
        day_y = int(row2.get("carnival_day_y", 218))
        sub_x = int(row2.get("carnival_sub_x", 208))
        sub_ys = [int(y) for y in row2.get("carnival_sub_ys", [284, 352])]
        box_xy = tuple(row2.get("carnival_box", [201, 580]))
        close_xy = tuple(row2.get("carnival_close", [1207, 79]))

        for d_idx, dx in enumerate(day_xs, 1):
            scanner.tap(dx, day_y, label=f"Carnival Ngày {d_idx}", delay=0.75)
            for sy in sub_ys:
                scanner.tap(sub_x, sy, delay=0.55)
                scanner.claim_safe_buttons(roi=(975, 300, 1155, 665), max_clicks=6, use_whitelist=True)
                scanner.swipe(760, 580, 760, 280, duration_ms=300, delay=0.45)
                scanner.claim_safe_buttons(roi=(975, 300, 1155, 665), max_clicks=4, use_whitelist=True)

        scanner.tap(int(box_xy[0]), int(box_xy[1]), label="Nhận Hộp quà lễ hội Carnival", delay=0.85)
        scanner.navigator.dismiss_popups(max_steps=2)
        scanner.tap(int(close_xy[0]), int(close_xy[1]), label="Đóng Lễ hội Carnival", delay=0.65)
        scanner.log.info("[Plugin:carnival] Hoàn tất %d ngày Carnival (0 KC).", len(day_xs))
        return True


def create_plugin(keywords: Tuple[str, ...] | None = None) -> EventPlugin:
    return CarnivalPlugin(keywords=keywords)
