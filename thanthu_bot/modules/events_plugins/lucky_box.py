from __future__ import annotations

from typing import Any, Tuple

import numpy as np

from core.vision import ROI, find_red_dots, is_orange_btn

from .base_plugin import EventPlugin


class LuckyBoxPlugin(EventPlugin):
    """Tier 3 plugin for Row 1 'Bất ngờ ập đến' (Lucky Box Spin) & 'Nhận Điều Bất Ngờ'."""

    name = "lucky_box"
    keywords: Tuple[str, ...] = ("bat ngo", "ap den", "lucky box", "nhan dieu", "san tim")

    def execute(self, scanner: Any, cur_img: np.ndarray) -> bool:
        ecfg = scanner.ctx.bot_cfg.regions.get("events_coords", {})
        lb = ecfg.get("lucky_box", {})
        sn = ecfg.get("surprise_net", {})

        top_t = scanner.ocr.normalize_vn(scanner.ocr.read_text(cur_img, roi=(80, 10, 480, 75), upscale=1.6))

        # Variant A: Bất ngờ ập đến (Lucky Box Spin 4x4 + Vòng quay miễn phí)
        if "ap den" in top_t or "lucky box" in top_t or find_red_dots(cur_img, roi=(35, 550, 140, 675)):
            qx, qy = tuple(lb.get("quests_btn", [85, 625]))
            qcx, qcy = tuple(lb.get("quests_close", [955, 128]))
            scanner.tap(qx, qy, label="Bất ngờ ập đến -> Nhiệm vụ", delay=1.0)
            # Guard tightly inside quest modal x<940 (avoid right-side Psyduck pack NPC and paid Nạp rows)
            scanner.claim_safe_buttons(roi=(740, 180, 935, 670), max_clicks=8, use_whitelist=True, extra_blacklist=("750", "di toi", "nap"))
            scanner.swipe(760, 560, 760, 260, duration_ms=300, delay=0.5)
            scanner.claim_safe_buttons(roi=(740, 180, 935, 670), max_clicks=6, use_whitelist=True, extra_blacklist=("750", "di toi", "nap"))
            scanner.tap(qcx, qcy, delay=0.7)
            scanner.navigator.dismiss_popups(max_steps=2)

            s_roi: ROI = tuple(lb.get("scissors_roi", [1140, 10, 1255, 55]))
            scissors_txt = scanner.ocr.read_text(scanner.cap(), roi=s_roi, upscale=2.0)
            scissors = int(scanner.ocr.parse_compact_number(scissors_txt) or 0)
            if scissors > 0:
                plus_patch = scanner.ocr.normalize_vn(scanner.ocr.read_text(scanner.cap(), roi=(100, 440, 240, 515), upscale=1.5))
                if "chon truoc" in plus_patch:
                    gx, gy = tuple(lb.get("grand_prize_slot", [165, 345]))
                    px, py = tuple(lb.get("grand_prize_pick1", [420, 295]))
                    scanner.tap(gx, gy, label="Chọn giải lớn hộp quà", delay=0.9)
                    scanner.tap(px, py, label="Chọn phần thưởng hộp #1", delay=0.6)
                    scanner.claim_safe_buttons(roi=(400, 450, 880, 660), max_clicks=1, extra_blacklist=("mua", "kc", "nap"))
                    scanner.navigator.dismiss_popups(max_steps=2)

                gxs = [int(x) for x in lb.get("grid_xs", [425, 535, 645, 755])]
                gys = [int(y) for y in lb.get("grid_ys", [200, 300, 400, 505])]
                box_coords = [(bx, by) for by in gys for bx in gxs]
                for bx, by in box_coords[: min(len(box_coords), scissors)]:
                    sc_now = scanner.ocr.parse_compact_number(scanner.ocr.read_text(scanner.cap(), roi=s_roi, upscale=2.0))
                    if sc_now is not None and sc_now <= 0:
                        break
                    scanner.tap(bx, by, label=f"Mở hộp quà Bất ngờ ({bx},{by})", delay=0.95)
                    after_b = scanner.cap()
                    if scanner.guard.post_click_spend_prompt(after_b, scanner.navigator.is_reward_overlay):
                        scanner.navigator.dismiss_popups(max_steps=2)
                        break
                    scanner.navigator.dismiss_popups(max_steps=2)

            rcx, rcy = tuple(lb.get("round_chest", [165, 625]))
            scanner.tap(rcx, rcy, label="Kiểm tra Thưởng vòng Bất ngờ", delay=0.9)
            scanner.claim_safe_buttons(roi=(350, 180, 1060, 670), max_clicks=4, use_whitelist=True)
            scanner.log.info("[Plugin:lucky_box] Hoàn tất Bất ngờ ập đến (scissors=%d).", scissors)
            return True

        # Variant B: Nhận Điều Bất Ngờ (Net hunting)
        if "dieu" not in top_t and "san tim" not in top_t and "bat ng" not in top_t:
            return False

        tx = int(sn.get("tab_x", 95))
        scanner.tap(tx, int(sn.get("tab_login_y", 230)), label="Tab Bất ngờ khi đăng nhập", delay=0.85)
        scanner.claim_safe_buttons(roi=(880, 160, 1215, 670), max_clicks=6, use_whitelist=True)

        scanner.tap(tx, int(sn.get("tab_quests_y", 380)), label="Tab Nhiệm vụ Nhận Điều Bất Ngờ", delay=0.9)
        qax, qay = tuple(sn.get("quests_claim_all", [1100, 665]))
        if is_orange_btn(scanner.cap(), qax, qay) and not scanner.guard.is_paid_button(scanner.cap(), (qax - 80, qay - 30, qax + 80, qay + 30)):
            scanner.tap(qax, qay, label="Nhận tất cả nhiệm vụ Vợt", delay=0.9)
            scanner.navigator.dismiss_popups(max_steps=2)
        else:
            scanner.claim_safe_buttons(roi=(940, 180, 1215, 650), max_clicks=6, use_whitelist=True)

        scanner.tap(tx, int(sn.get("tab_hunt_y", 160)), label="Tab Săn tìm bất ngờ", delay=0.9)
        dx, dy = tuple(sn.get("draw_1x", [360, 630]))
        for _ in range(10):
            img = scanner.cap()
            if scanner.guard.has_paid_marker(img, (220, 560, 520, 690), check_ocr=True):
                break
            nets_txt = scanner.ocr.read_text(img, roi=(1140, 10, 1255, 55), upscale=2.0)
            nets = scanner.ocr.parse_compact_number(nets_txt)
            if nets is not None and nets <= 0:
                break
            scanner.tap(dx, dy, label="Rút Vợt 1 lần miễn phí", delay=1.5)
            after_draw = scanner.cap()
            if scanner.guard.post_click_spend_prompt(after_draw, scanner.navigator.is_reward_overlay):
                scanner.tap(808, 190, delay=0.6)
                break
            scanner.tap(865, 650, delay=0.8, fast=True)

        cbx, cby = tuple(sn.get("cumulative_btn", [1120, 490]))
        cax, cay = tuple(sn.get("cumulative_claim_all", [955, 610]))
        scanner.tap(cbx, cby, label="Phần thưởng tích lũy Vợt", delay=0.9)
        im_acc = scanner.cap()
        if is_orange_btn(im_acc, cax, cay) and not scanner.guard.has_paid_marker(im_acc, (820, 560, 1060, 650), check_ocr=True):
            scanner.tap(cax, cay, label="Nhận tất cả tích lũy Vợt", delay=0.9)
            scanner.navigator.dismiss_popups(max_steps=2)
        scanner.log.info("[Plugin:lucky_box] Hoàn tất Nhận Điều Bất Ngờ / Vợt.")
        return True


def create_plugin(keywords: Tuple[str, ...] | None = None) -> EventPlugin:
    return LuckyBoxPlugin(keywords=keywords)
