from __future__ import annotations

from typing import Any, Tuple

import numpy as np

from core.vision import ROI, find_orange_buttons

from .base_plugin import EventPlugin


class MysteryExplorePlugin(EventPlugin):
    """Tier 3 plugin for 'Thám hiểm kỳ thú' (Quests + Free Map Exploration at 0 KC)."""

    name = "mystery_explore"
    keywords: Tuple[str, ...] = ("tham hiem", "ky thu")

    def execute(self, scanner: Any, cur_img: np.ndarray) -> bool:
        row2 = scanner.ctx.bot_cfg.regions.get("events_coords", {}).get("row2", {})
        q_xy = tuple(row2.get("mystery_explore_quests", [196, 645]))
        qa_xy = tuple(row2.get("mystery_explore_claim_all", [1015, 622]))
        close_xy = tuple(row2.get("mystery_explore_close", [1118, 125]))
        nodes = row2.get(
            "mystery_explore_nodes",
            [
                [285, 490], [352, 360], [510, 245], [520, 430], [732, 372],
                [825, 490], [665, 550], [865, 270], [1025, 265], [1198, 315],
                [1095, 420], [945, 390], [1010, 505], [1195, 575],
            ],
        )

        scanner.tap(int(q_xy[0]), int(q_xy[1]), label="Thám hiểm kỳ thú -> Nhiệm vụ", delay=0.95)
        im_kq = scanner.cap()
        all_kq = scanner.ocr.normalize_vn(scanner.ocr.read_text(im_kq, roi=(920, 590, 1110, 655), upscale=1.6))
        if "nhan tat" in all_kq and not scanner.guard.has_paid_marker(im_kq, (920, 590, 1110, 655), check_ocr=True):
            scanner.tap(int(qa_xy[0]), int(qa_xy[1]), label="Nhận tất cả Nhiệm vụ Thám hiểm", delay=0.9)
            scanner.navigator.dismiss_popups(max_steps=2)

        scanner.claim_safe_buttons(roi=(920, 200, 1110, 665), max_clicks=6, use_whitelist=True)
        scanner.tap(int(close_xy[0]), int(close_xy[1]), label="Đóng Nhiệm vụ Thám hiểm", delay=0.7)
        scanner.navigator.dismiss_popups(max_steps=2)

        hdr_roi: ROI = (70, 5, 480, 75)
        for nx, ny in nodes:
            im_map = scanner.cap()
            if "tham hiem" not in scanner.ocr.normalize_vn(scanner.ocr.read_text(im_map, roi=hdr_roi, upscale=1.5)):
                break
            scanner.tap(int(nx), int(ny), label=f"Thám hiểm kỳ thú nút ({nx},{ny})", delay=0.85)
            im_nd = scanner.cap()
            if scanner.guard.has_paid_marker(im_nd, (280, 160, 1000, 600), check_ocr=True):
                scanner.tap(int(close_xy[0]), int(close_xy[1]), delay=0.5)
                scanner.navigator.dismiss_popups(max_steps=2)
                continue

            for b in find_orange_buttons(im_nd, roi=(260, 260, 1060, 660), min_area=450):
                if scanner.guard.is_paid_button(im_nd, b.bbox):
                    continue
                bt = scanner.ocr.normalize_vn(scanner.ocr.read_text(im_nd, roi=b.bbox, upscale=1.7))
                if any(k in bt for k in ("khieu chien", "thach dau", "bat dau", "chien", "mo", "nhan", "di", "xac nhan")):
                    scanner.tap(b.x, b.y, label=f"Thám hiểm kỳ thú ({bt})", delay=1.2)
                    if any(k in bt for k in ("khieu chien", "thach dau", "bat dau", "chien")):
                        scanner.wait_and_skip_battle(max_wait_rounds=15)
                    scanner.navigator.dismiss_popups(max_steps=2)
                    break
            scanner.tap(int(close_xy[0]), int(close_xy[1]), delay=0.45, fast=True)
        scanner.log.info("[Plugin:mystery_explore] Hoàn tất Thám hiểm kỳ thú (%d nút).", len(nodes))
        return True


def create_plugin(keywords: Tuple[str, ...] | None = None) -> EventPlugin:
    return MysteryExplorePlugin(keywords=keywords)
