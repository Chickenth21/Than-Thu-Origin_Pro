from __future__ import annotations

from typing import Any, Tuple

import numpy as np

from core.vision import ROI, find_orange_buttons

from .base_plugin import EventPlugin


class MiningTreasurePlugin(EventPlugin):
    """
    Tier 3 plugin for 'Phiêu lưu tìm kho báu tầng ngầm' (Đào Mỏ — Celsius #127, 0 KC):
    - Distinguishes Mining from Pocket Search via UI markers (`Đào 1 lần` / `Đào 4 lần` / `Tầng ban đầu`).
    - Claims free dice quests (`Nhiệm vụ` -> `Nhận nhanh`), checks `Bỏ qua hiệu ứng`,
      and rolls free 4x/1x dice strictly without ever tapping '+' to buy dice.
    """

    name = "mining_treasure"
    keywords: Tuple[str, ...] = ("dao mo", "tang ngam", "tim kho bau tang ngam", "kho bau tang ngam")

    @staticmethod
    def _is_mining_screen(scanner: Any, img: np.ndarray) -> bool:
        txt = scanner.ocr.normalize_vn(scanner.ocr.read_text(img, roi=(720, 480, 1260, 700), upscale=1.5))
        return any(k in txt for k in ("dao 1", "dao 4", "bo qua hieu ung", "tang ban dau"))

    def execute(self, scanner: Any, cur_img: np.ndarray) -> bool:
        if not self._is_mining_screen(scanner, cur_img):
            return False

        mcfg = scanner.ctx.bot_cfg.regions.get("events_coords", {}).get("mining_treasure", {})
        q_xy = tuple(mcfg.get("quests_btn", [95, 615]))
        qa_roi: ROI = tuple(mcfg.get("quick_claim_roi", [880, 595, 1130, 675]))
        skip_xy = tuple(mcfg.get("skip_anim_checkbox", [975, 540]))
        dig1_xy = tuple(mcfg.get("dig_1x_btn", [965, 625]))
        dig4_xy = tuple(mcfg.get("dig_4x_btn", [1135, 625]))
        dice_roi: ROI = tuple(mcfg.get("dice_count_roi", [980, 10, 1140, 58]))

        # 1) Claim free dice quests via Nhiệm vụ -> Nhận nhanh (never paid/top-up rows)
        scanner.tap(int(q_xy[0]), int(q_xy[1]), label="Đào mỏ -> Nhiệm vụ thám hiểm", delay=1.0)
        im_q = scanner.cap()
        claimed_quick = False
        for b in find_orange_buttons(im_q, roi=qa_roi, min_area=550):
            if scanner.guard.is_paid_button(im_q, b.bbox):
                continue
            bt = scanner.ocr.normalize_vn(scanner.ocr.read_text(im_q, roi=b.bbox, upscale=1.8))
            if "nhan nhanh" in bt or "nhan tat" in bt:
                scanner.tap(b.x, b.y, label="Nhận nhanh Xúc xắc Đào mỏ", delay=0.95)
                scanner.navigator.dismiss_popups(max_steps=2)
                claimed_quick = True
                break
        if not claimed_quick:
            scanner.claim_safe_buttons(roi=(820, 180, 1120, 650), max_clicks=5, use_whitelist=True)
        scanner.tap(1118, 125, label="Đóng Nhiệm vụ Đào mỏ", delay=0.6)
        scanner.navigator.dismiss_popups(max_steps=2)

        # 2) Enable 'Bỏ qua hiệu ứng' for instant rolls & roll free dice at strictly 0 KC
        scanner.tap(int(skip_xy[0]), int(skip_xy[1]), label="Bật Bỏ qua hiệu ứng Đào mỏ", delay=0.45, fast=True)
        for _ in range(12):
            im_m = scanner.cap()
            if not self._is_mining_screen(scanner, im_m):
                break
            dice = scanner.ocr.parse_compact_number(scanner.ocr.read_text(im_m, roi=dice_roi, upscale=2.0))
            if dice is None or dice <= 0:
                scanner.log.info("[Mining] Hết xúc xắc miễn phí -> dừng an toàn 0 KC.")
                break
            if dice >= 4:
                if scanner.guard.is_paid_button(im_m, (int(dig4_xy[0]) - 80, int(dig4_xy[1]) - 35, int(dig4_xy[0]) + 80, int(dig4_xy[1]) + 35)):
                    break
                scanner.tap(int(dig4_xy[0]), int(dig4_xy[1]), label=f"Đào 4 lần (còn {int(dice)} xúc xắc)", delay=1.1)
            else:
                if scanner.guard.is_paid_button(im_m, (int(dig1_xy[0]) - 80, int(dig1_xy[1]) - 35, int(dig1_xy[0]) + 80, int(dig1_xy[1]) + 35)):
                    break
                scanner.tap(int(dig1_xy[0]), int(dig1_xy[1]), label=f"Đào 1 lần (còn {int(dice)} xúc xắc)", delay=1.1)

            after = scanner.cap()
            if scanner.guard.post_click_spend_prompt(after, scanner.navigator.is_reward_overlay):
                scanner.navigator.dismiss_popups(max_steps=2)
                break
            scanner.navigator.dismiss_popups(max_steps=2)
        scanner.log.info("[Plugin:mining_treasure] Hoàn tất Đào Mỏ (0 KC).")
        return True


def create_plugin(keywords: Tuple[str, ...] | None = None) -> EventPlugin:
    return MiningTreasurePlugin(keywords=keywords)
