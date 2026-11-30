from __future__ import annotations

from typing import Any, List, Set, Tuple

import numpy as np

from core.vision import ROI

from .base_plugin import EventPlugin


def plan_lucky_flip_next_cells(
    revealed_hits: List[Tuple[int, int]],
    flipped_cells: Set[Tuple[int, int]],
    rows: int = 4,
    cols: int = 5,
) -> List[Tuple[int, int]]:
    """
    Lucky Flip / Bingo horizontal-row algorithm:
    - Once any prize cell (r, c) is revealed, prioritize remaining cells in the same row `r`.
    - Before hitting any prize, probe column 0 top-to-bottom.
    """
    if revealed_hits:
        hit_rows: List[int] = []
        for r, _ in revealed_hits:
            if r not in hit_rows:
                hit_rows.append(r)
        row_targets = [
            (r, c)
            for r in hit_rows
            for c in range(cols)
            if (r, c) not in flipped_cells
        ]
        if row_targets:
            return row_targets
    return [(r, 0) for r in range(rows) if (r, 0) not in flipped_cells]


class PocketSearchPlugin(EventPlugin):
    """Tier 3 plugin for 'Tìm Kiếm Pocket' Bingo 4x5 (Wind #25, 0 KC; yields if Mining UI)."""

    name = "pocket_search"
    keywords: Tuple[str, ...] = ("tim kiem", "kho bau", "truy tim")

    def execute(self, scanner: Any, cur_img: np.ndarray) -> bool:
        bot_txt = scanner.ocr.normalize_vn(scanner.ocr.read_text(cur_img, roi=(720, 480, 1260, 700), upscale=1.5))
        if any(k in bot_txt for k in ("dao 1", "dao 4", "bo qua hieu ung", "tang ban dau")):
            return False

        row2 = scanner.ctx.bot_cfg.regions.get("events_coords", {}).get("row2", {})
        q_xy = tuple(row2.get("pocket_search_quests", [285, 560]))
        flips_roi: ROI = tuple(row2.get("pocket_search_flips_roi", [220, 505, 405, 545]))
        gxs = [int(x) for x in row2.get("pocket_search_grid_xs", [425, 535, 645, 755, 865])]
        gys = [int(y) for y in row2.get("pocket_search_grid_ys", [210, 325, 440, 555])]
        close_xy = tuple(row2.get("pocket_search_close", [1200, 100]))

        scanner.tap(int(q_xy[0]), int(q_xy[1]), label="Mở Số lần nhận Tìm Kiếm Pocket", delay=0.9)
        scanner.claim_safe_buttons(roi=(620, 180, 1150, 660), max_clicks=6, use_whitelist=True)
        scanner.tap(1118, 125, delay=0.6)

        flips_txt = scanner.ocr.read_text(scanner.cap(), roi=flips_roi, upscale=1.8)
        flips = int(scanner.ocr.parse_compact_number(flips_txt) or 0)
        if flips > 0:
            cells = [(cx, cy) for cy in gys for cx in gxs]
            for cx, cy in cells[: min(len(cells), flips)]:
                if scanner.guard.has_paid_marker(scanner.cap(), (320, 160, 960, 600), check_ocr=True):
                    scanner.navigator.dismiss_popups(max_steps=2)
                    break
                scanner.tap(cx, cy, label=f"Mở ô Tìm Kiếm Pocket 4x5 ({cx},{cy})", delay=0.85)
                after = scanner.cap()
                if scanner.guard.post_click_spend_prompt(after, scanner.navigator.is_reward_overlay):
                    scanner.navigator.dismiss_popups(max_steps=2)
                    break
                scanner.navigator.dismiss_popups(max_steps=2)

        scanner.tap(int(close_xy[0]), int(close_xy[1]), label="Đóng Tìm Kiếm Pocket", delay=0.65)
        scanner.log.info("[Plugin:pocket_search] Hoàn tất Tìm Kiếm Pocket (flips=%d).", flips)
        return True


def create_plugin(keywords: Tuple[str, ...] | None = None) -> EventPlugin:
    return PocketSearchPlugin(keywords=keywords)
