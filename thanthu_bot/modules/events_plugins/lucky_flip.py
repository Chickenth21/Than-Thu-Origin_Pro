from __future__ import annotations

from typing import Any, List, Set, Tuple

import numpy as np

from core.vision import ROI, classify_lucky_flip_tile, find_orange_buttons

from .base_plugin import EventPlugin
from .pocket_search import plan_lucky_flip_next_cells


class LuckyFlipPlugin(EventPlugin):
    """
    Tier 3 plugin for 'Lật May Mắn' (4x4 = 16 tiles, Wind #34):
    - Claims only safe F2P right-panel quests (hard-blocks `Nạp 75 Kim cương` / FXu traps).
    - Visually detects covered (`unflipped`), dark empty (`empty`), and glowing hit (`prize_hit`) tiles
      and flips along prize rows via `plan_lucky_flip_next_cells`.
    """

    name = "lucky_flip"
    keywords: Tuple[str, ...] = ("lat may man", "lat the")

    def execute(self, scanner: Any, cur_img: np.ndarray) -> bool:
        lcfg = scanner.ctx.bot_cfg.regions.get("events_coords", {}).get("lucky_flip", {})
        gxs = [int(x) for x in lcfg.get("grid_xs", [430, 570, 710, 850])]
        gys = [int(y) for y in lcfg.get("grid_ys", [210, 325, 440, 555])]
        free_roi: ROI = tuple(lcfg.get("free_count_roi", [210, 485, 415, 560]))
        q_roi: ROI = tuple(lcfg.get("quests_roi", [910, 175, 1235, 665]))
        close_xy = tuple(lcfg.get("close", [1200, 100]))

        # Claim only F2P quests on right panel (block Nạp / FXu / Đi tới)
        im_q = scanner.cap()
        for b in find_orange_buttons(im_q, roi=q_roi, min_area=420):
            if scanner.guard.is_paid_button(im_q, b.bbox):
                continue
            row_desc = scanner.ocr.normalize_vn(
                scanner.ocr.read_text(im_q, roi=(max(0, b.x - 260), max(0, b.y - 45), min(1280, b.x + 80), min(720, b.y + 45)), upscale=1.6)
            )
            if any(pk in row_desc for pk in ("nap", "fxu", "di toi")):
                continue
            bt = scanner.ocr.normalize_vn(scanner.ocr.read_text(im_q, roi=b.bbox, upscale=1.7))
            if scanner.guard.is_safe_generic_claim(bt):
                scanner.tap(b.x, b.y, label=f"Nhận nhiệm vụ Lật May Mắn ({bt})", delay=0.8)
                scanner.navigator.dismiss_popups(max_steps=2)

        for _ in range(16):
            im = scanner.cap()
            cnt_txt = scanner.ocr.read_text(im, roi=free_roi, upscale=1.8)
            flips = int(scanner.ocr.parse_compact_number(cnt_txt) or 0)
            if flips <= 0:
                break

            hits: List[Tuple[int, int]] = []
            flipped: Set[Tuple[int, int]] = set()
            for r, cy in enumerate(gys):
                for c, cx in enumerate(gxs):
                    state = classify_lucky_flip_tile(im, cx, cy)
                    if state == "prize_hit":
                        hits.append((r, c))
                        flipped.add((r, c))
                    elif state == "empty":
                        flipped.add((r, c))

            targets = plan_lucky_flip_next_cells(hits, flipped, rows=len(gys), cols=len(gxs))
            if not targets:
                targets = [(r, c) for r in range(len(gys)) for c in range(len(gxs)) if (r, c) not in flipped]
            if not targets:
                break

            tr, tc = targets[0]
            tx, ty = gxs[tc], gys[tr]
            if scanner.guard.has_paid_marker(im, (320, 160, 960, 600), check_ocr=True):
                scanner.navigator.dismiss_popups(max_steps=2)
                break
            scanner.tap(tx, ty, label=f"Lật May Mắn ({tr},{tc})", delay=0.9)
            after = scanner.cap()
            if scanner.guard.post_click_spend_prompt(after, scanner.navigator.is_reward_overlay):
                scanner.navigator.dismiss_popups(max_steps=2)
                break
            scanner.navigator.dismiss_popups(max_steps=2)

        scanner.tap(int(close_xy[0]), int(close_xy[1]), label="Đóng Lật May Mắn", delay=0.65)
        scanner.log.info("[Plugin:lucky_flip] Hoàn tất Lật May Mắn 4x4 (0 KC).")
        return True


def create_plugin(keywords: Tuple[str, ...] | None = None) -> EventPlugin:
    return LuckyFlipPlugin(keywords=keywords)
