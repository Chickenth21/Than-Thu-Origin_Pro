from __future__ import annotations

import gc
import re
import time
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

from core.base_task import BaseTask
from core.vision import ROI, find_orange_buttons, find_red_dots, find_template, frame_similarity


class AetherParadiseTask(BaseTask):
    """
    Stage 2 Thiên đường Aether (7 floors roguelike, strictly 0 KC):
    - Dynamic 1/2/3/4-column card detection with `w > 350px` wide-band splitting.
    - Scores buffs for Rồng-Đá-Bay archetype, swaps fainted starters, avoids weak matchups.
    - Enforces at most 1 FREE chest per floor (auto-resets per floor) and closes Merchant at 0 KC.
    - Keeps Watchdog IN_BATTLE during fights and collects milestone rewards when ready.
    """

    name = "aether_paradise"

    def _acfg(self) -> Dict[str, Any]:
        return self.ctx.bot_cfg.regions.get("aether_coords", {})

    @staticmethod
    def _is_free_chest_green(img: np.ndarray, roi: ROI = (855, 550, 955, 585)) -> bool:
        x1, y1, x2, y2 = roi
        patch = img[max(0, y1):min(720, y2), max(0, x1):min(1280, x2)]
        if patch.size == 0:
            return False
        hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
        green = (hsv[:, :, 0] >= 35) & (hsv[:, :, 0] <= 85) & (hsv[:, :, 1] >= 90) & (hsv[:, :, 2] >= 90)
        return int(np.count_nonzero(green)) > 20

    @staticmethod
    def scan_card_band(
        img: np.ndarray,
        y1: int,
        y2: int,
        title_y1: int,
        title_y2: int,
    ) -> List[Tuple[int, ROI]]:
        """
        Detect active cyan card headers inside `y1..y2` and automatically split merged
        4-card horizontal cyan strips when width > 350px.
        """
        band = img[max(0, y1):min(720, y2), 40:1240]
        if band.size == 0:
            return []
        hsv = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
        cyan = (hsv[:, :, 0] >= 82) & (hsv[:, :, 0] <= 106) & (hsv[:, :, 1] >= 105) & (hsv[:, :, 2] >= 135)
        col_frac = np.mean(cyan, axis=0)
        active_cols = np.where(col_frac >= 0.25)[0]
        if len(active_cols) == 0:
            return []

        segments: List[Tuple[int, int]] = []
        s_start = int(active_cols[0])
        prev = s_start
        for col in active_cols[1:]:
            c = int(col)
            if c - prev > 12:
                if prev - s_start >= 135:
                    segments.append((s_start + 40, prev + 40))
                s_start = c
            prev = c
        if prev - s_start >= 135:
            segments.append((s_start + 40, prev + 40))

        split_segments: List[Tuple[int, int]] = []
        for x1, x2 in segments:
            w = x2 - x1
            if w > 350:
                cnt = max(2, min(4, round(w / 285)))
                step_w = w / cnt
                for k in range(cnt):
                    split_segments.append((int(x1 + k * step_w), int(x1 + (k + 1) * step_w)))
            else:
                split_segments.append((x1, x2))

        cards: List[Tuple[int, ROI]] = []
        for x1, x2 in split_segments:
            cx = (x1 + x2) // 2
            bx1 = max(20, cx - 128)
            bx2 = min(1260, cx + 128)
            cards.append((cx, (bx1, title_y1, bx2, title_y2)))
        return cards

    def _detect_active_cards(self, img: np.ndarray) -> List[Tuple[int, ROI]]:
        bands = self._acfg().get(
            "card_scan_bands",
            [[195, 248, 175, 255], [248, 302, 238, 315], [270, 340, 260, 330]],
        )
        best: List[Tuple[int, ROI]] = []
        for b in bands:
            cards = self.scan_card_band(img, int(b[0]), int(b[1]), int(b[2]), int(b[3]))
            if len(cards) > len(best):
                best = cards
            if len(best) >= 2:
                return best
        return best

    def score_card(
        self,
        title: str,
        body: str,
        fainted: int = 0,
        low_hp: int = 0,
        avoid_keywords: Tuple[str, ...] = ("magnezone", "dusknoir", "dust"),
    ) -> Tuple[str, float]:
        t = self.ocr.normalize_vn(title)
        b = self.ocr.normalize_vn(body)
        full = f"{t} {b}"
        bruised = fainted >= 1 or low_hp >= 2

        if "hoi sinh" in full or "tiep te" in t:
            return ("revive", 500.0 if fainted > 0 else -350.0)
        if "hoi phuc" in full or "hoi hp" in full or "chua tri" in full:
            return ("heal", (300.0 if bruised else 250.0) if low_hp > 0 else -350.0)
        if "thuong nhan" in t or "cua hang" in t or "shop" in t:
            return ("merchant", 5.0)
        if any(k in t for k in ("su kien", "bi an", "ngau nhien")) or "?" in f"{title} {body}":
            return ("event", 145.0)

        if any(k in t for k in ("ke dich", "kee dich", "dich de", "dich thuong", "dich kho", "boss", "thu linh")):
            if any(self.ocr.normalize_vn(ak) in full for ak in avoid_keywords):
                return ("enemy", -200.0)
            if "de" in t:
                return ("enemy", 60.0)
            if "thuong" in t:
                return ("enemy", 40.0)
            if bruised and ("kho" in t or "boss" in t or "thu linh" in t):
                return ("enemy", -100.0)
            return ("enemy", 20.0)

        if "buff" in t or "tang" in b or "+" in b:
            score = 120.0
            for kw, w in (
                ("them luot", 80),
                ("hanh dong them", 80),
                ("hoi mau khi", 75),
                ("hoi hp khi", 75),
                ("no khi ha", 70),
                ("ha guc", 65),
                ("no khoi dau", 65),
                ("chan hoi", 55),
                ("rong", 60),
                ("da", 55),
                ("bay", 45),
                ("song cong", 55),
                ("toc do", 55),
                ("hut mau", 45),
                ("sat thuong chuan", 50),
                ("xuyen giap", 45),
                ("cong v.ly", 40),
                ("cong", 40),
                ("no", 40),
                ("khien", 35),
                ("bao kich", 35),
                ("phong thu", 25),
            ):
                if kw in full:
                    score += w
            if bruised and any(sk in full for sk in ("hoi mau", "hoi hp", "hut mau", "khien", "phong thu")):
                score += 65.0
            nums = [int(n) for n in re.findall(r"\+?(\d+)%", full)]
            if nums:
                score += max(nums) * 0.8
            return ("buff", score)

        if any(k in full for k in ("ruong", "uong", "sang trong", "kho bau")):
            return ("chest", 110.0)

        return ("other", 10.0)

    def _inspect_and_fix_team(self) -> Tuple[int, int]:
        acfg = self._acfg()
        tx, ty = tuple(acfg.get("team_btn", [725, 650]))
        self.tap(tx, ty, label="Kiểm tra Đội hình Aether", delay=1.0)
        img = self.cap()
        tray_xs = [int(x) for x in acfg.get("team_tray_xs", [92, 192, 292, 392, 492, 592, 692, 792, 892])]
        fainted_x: List[int] = []
        healthy_bench_x: List[int] = []
        low_hp_cnt = 0
        for cx in tray_xs:
            hp_patch = img[678:692, max(0, cx - 28):min(1280, cx + 28)]
            hsv = cv2.cvtColor(hp_patch, cv2.COLOR_BGR2HSV)
            green_px = int(
                np.count_nonzero((hsv[:, :, 0] >= 35) & (hsv[:, :, 0] <= 85) & (hsv[:, :, 1] >= 85) & (hsv[:, :, 2] >= 85))
            )
            in_team_patch = img[590:638, max(0, cx - 32):min(1280, cx + 32)]
            hsv_t = cv2.cvtColor(in_team_patch, cv2.COLOR_BGR2HSV)
            orange_badge = int(np.count_nonzero((hsv_t[:, :, 0] <= 20) & (hsv_t[:, :, 1] >= 120) & (hsv_t[:, :, 2] >= 160)))
            if orange_badge > 60 and green_px < 15:
                fainted_x.append(cx)
            elif orange_badge > 60 and green_px < 120:
                low_hp_cnt += 1
            elif orange_badge <= 60 and green_px >= 25:
                healthy_bench_x.append(cx)

        swapped = 0
        for fx, bx in zip(fainted_x, healthy_bench_x):
            self.tap(fx, 630, label=f"Tháo poke ngất Aether x={fx}", delay=0.45)
            self.tap(bx, 630, label=f"Thay poke khỏe Aether x={bx}", delay=0.45)
            swapped += 1

        back_xy = tuple(self.coords.get("back_btn", [66, 42]))
        self.tap(back_xy[0], back_xy[1], delay=0.8)
        return max(0, len(fainted_x) - swapped), low_hp_cnt

    def _handle_chest_if_present(self, chest_opened: List[int], max_free: int = 1) -> bool:
        acfg = self._acfg()
        open_roi: ROI = tuple(acfg.get("chest_open_roi", [800, 575, 1000, 655]))
        skip_roi: ROI = tuple(acfg.get("chest_skip_roi", [270, 575, 490, 655]))
        green_roi: ROI = tuple(acfg.get("free_chest_green_roi", [855, 550, 955, 585]))

        img = self.cap()
        right_open = find_orange_buttons(img, roi=open_roi, min_area=1500)
        left_skip = find_orange_buttons(img, roi=skip_roi, min_area=1500)
        right_txt = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(760, 520, 1080, 685), upscale=1.8))
        left_txt = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(240, 520, 560, 670), upscale=1.8))
        paid_right = self.guard.has_paid_marker(img, (760, 500, 1080, 670), check_ocr=True)
        open_btn_txt = self.ocr.normalize_vn(self.ocr.read_text(img, roi=right_open[0].bbox, upscale=1.8)) if right_open else ""
        is_free_chest = (not paid_right) and (
            self._is_free_chest_green(img, roi=green_roi)
            or "mien phi" in right_txt
            or "con co the mo" in right_txt
            or "1/1" in right_txt
            or (bool(right_open) and "mo" in open_btn_txt)
        )

        opened_free = False
        if right_open and is_free_chest and chest_opened[0] < max_free:
            self.tap(right_open[0].x, right_open[0].y, label="Mở Rương miễn phí Aether (1x/tầng)", delay=1.1)
            chest_opened[0] += 1
            opened_free = True
            self.tap(640, 660, delay=0.75, fast=True)
            self.navigator.dismiss_popups(max_steps=2)
            img = self.cap()
            left_skip = find_orange_buttons(img, roi=skip_roi, min_area=1500)
            left_txt = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(240, 520, 560, 670), upscale=1.8))
            paid_right = self.guard.has_paid_marker(img, (760, 500, 1080, 670), check_ocr=True)

        if left_skip and (paid_right or "bo qua" in left_txt or "dong" in left_txt):
            best_skip = max(left_skip, key=lambda b: b.score)
            self.tap(best_skip.x, best_skip.y, label="Bỏ qua Rương Aether (bảo toàn 0 KC)", delay=1.0)
            cimg = self.cap()
            if not self.guard.has_paid_marker(cimg, (340, 230, 860, 470), check_ocr=True):
                ctxt = self.ocr.normalize_vn(self.ocr.read_text(cimg, roi=(300, 200, 980, 560), upscale=1.6))
                if any(k in ctxt for k in ("xac nhan", "dong y")) and "tang tiep" not in ctxt and "vao tang" not in ctxt:
                    cbtns = find_orange_buttons(cimg, roi=(560, 420, 940, 600), min_area=700)
                    if cbtns:
                        self.tap(cbtns[0].x, cbtns[0].y, label="Xác nhận bỏ qua Rương Aether", delay=0.95)
                    else:
                        self.tap(760, 495, label="Xác nhận bỏ qua Rương Aether", delay=0.95)
            return True
        return opened_free

    def _handle_quick_assistant_if_present(self, img: np.ndarray) -> bool:
        """Handle Lv.70+ Trợ lý thường ngày / Vượt tầng nhanh screen (Celsius #108, 0 KC)."""
        hdr_txt = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(280, 60, 1000, 180), upscale=1.6))
        bot_txt = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(240, 520, 1040, 670), upscale=1.6))
        if not any(k in f"{hdr_txt} {bot_txt}" for k in ("vuot tang nhanh", "chon ngau nhien", "tro ly")):
            return False

        # Score the 3 buff attribute choices if visible across (330, 640, 940), else tap Tiếp theo
        best_cx = None
        best_score = -1e9
        for cx in (330, 640, 940):
            txt = self.ocr.read_text(img, roi=(cx - 125, 250, cx + 125, 480), upscale=1.6)
            if not txt:
                continue
            kind, sc = self.score_card("Buff", txt)
            if kind == "buff" and sc > best_score:
                best_score = sc
                best_cx = cx
        if best_cx is not None:
            self.tap(best_cx, 380, label="Trợ lý Aether -> chọn Buff tối ưu", delay=0.7)

        for b in find_orange_buttons(img, roi=(360, 535, 1060, 665), min_area=600):
            if self.guard.is_paid_button(img, b.bbox):
                continue
            bt = self.ocr.normalize_vn(self.ocr.read_text(img, roi=b.bbox, upscale=1.7))
            if any(k in bt for k in ("tiep theo", "xac nhan", "vuot", "nhan")) and "ngau nhien" not in bt:
                self.tap(b.x, b.y, label=f"Trợ lý Aether -> {bt}", delay=1.1)
                self.navigator.dismiss_popups(max_steps=2)
                return True
        return False

    def _handle_open_modal_or_battle(
        self,
        img: np.ndarray,
        tmpl_vn: Optional[np.ndarray],
        tmpl_tt: Optional[np.ndarray],
        chest_opened: List[int],
        max_free: int = 1,
    ) -> bool:
        if self._handle_quick_assistant_if_present(img):
            self.log.info("[Aether][Modal] Xử lý Trợ lý Aether / Vượt tầng nhanh.")
            return True

        welcome_txt = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(330, 220, 950, 445), upscale=1.6))
        if "quet thang" in welcome_txt or "thanh tich hom qua" in welcome_txt:
            for b in find_orange_buttons(img, roi=(380, 430, 900, 540), min_area=600):
                if not self.guard.is_paid_button(img, b.bbox):
                    self.log.info("[Aether][Modal] Xác nhận quét thẳng Aether (%r).", welcome_txt[:55])
                    self.tap(b.x, b.y, label="Xác nhận quét thẳng tầng Aether", delay=1.4)
                    self.navigator.dismiss_popups(max_steps=3)
                    return True

        start_adv = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(490, 430, 790, 540), upscale=1.6))
        if "bat dau tham hiem" in start_adv:
            self.log.info("[Aether][Modal] Nhấn Bắt đầu thám hiểm Aether.")
            self.tap(640, 485, label="Bắt đầu thám hiểm Aether", delay=1.4)
            return True

        portal_txt = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(240, 180, 1040, 640), upscale=1.5))
        if any(k in portal_txt for k in ("tang tiep", "vao tang", "sang tang", "hoan thanh tang")):
            self.log.info("[Aether][Modal] Cổng sang tầng mới (%r).", portal_txt[:80])
            for b in find_orange_buttons(img, roi=(360, 400, 920, 580), min_area=700):
                if not self.guard.is_paid_button(img, b.bbox):
                    self.tap(b.x, b.y, label="Vào tầng tiếp theo Aether", delay=1.3)
                    return True
            self.tap(640, 410, label="Chọn cổng Tầng tiếp theo Aether", delay=0.65)
            self.tap(640, 410, label="Vào tầng tiếp theo Aether", delay=1.25)
            return True

        chest_hdr = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(360, 45, 920, 175), upscale=1.6))
        chest_right = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(760, 620, 1060, 690), upscale=1.8))
        skip_roi: ROI = tuple(self._acfg().get("chest_skip_roi", [270, 575, 490, 655]))
        chest_skip = find_orange_buttons(img, roi=skip_roi, min_area=1500)
        left_btn_txt = (
            self.ocr.normalize_vn(self.ocr.read_text(img, roi=chest_skip[0].bbox, upscale=1.7)) if chest_skip else ""
        )
        right_btn_txt = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(760, 520, 1060, 675), upscale=1.6))
        is_chest_modal = (
            "sang trong" in chest_hdr
            or "ruong" in chest_hdr
            or "con co the mo" in chest_right
            or (
                bool(chest_skip)
                and (
                    "bo qua" in left_btn_txt
                    or "mo" in right_btn_txt
                    or self._is_free_chest_green(img, roi=tuple(self._acfg().get("free_chest_green_roi", [855, 550, 955, 585])))
                )
            )
        )
        if is_chest_modal:
            self.log.info("[Aether][Modal] Xử lý Rương Aether (hdr=%r, left=%r).", chest_hdr[:60], left_btn_txt[:30])
            return self._handle_chest_if_present(chest_opened, max_free)

        if tmpl_vn is not None:
            mv = find_template(img, tmpl_vn, 0.76, roi=(280, 460, 980, 680))
            if mv is not None and not self.guard.is_paid_button(img, mv.bbox):
                self.log.info("[Aether][Modal] Vượt nhanh Aether tại (%d,%d).", mv.x, mv.y)
                self.tap(mv.x, mv.y, label="Vượt nhanh Aether", delay=1.2)
                self.navigator.dismiss_popups(max_steps=2)
                return True

        mt = find_template(img, tmpl_tt, 0.74, roi=(280, 460, 1240, 700)) if tmpl_tt is not None else None
        if mt is not None and not self.guard.is_paid_button(img, mt.bbox):
            self.log.info("[Aether][Modal] Thử thách Aether tại (%d,%d).", mt.x, mt.y)
            self.tap(mt.x, mt.y, label="Thử thách Aether", delay=1.3)
            self.wait_and_skip_battle(max_wait_rounds=18)
            return True

        top_hdr = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(102, 10, 415, 74), upscale=1.8))
        if "aether" not in top_hdr and "thien du" not in top_hdr:
            is_formation = "doi hinh" in top_hdr or "chon doi" in top_hdr
            start_btn = None
            if not is_formation:
                for b in find_orange_buttons(img, roi=(1060, 610, 1255, 700), min_area=700):
                    bt = self.ocr.normalize_vn(self.ocr.read_text(img, roi=b.bbox, upscale=1.8))
                    if any(k in bt for k in ("chien", "bat dau", "xuat", "thu thach")):
                        start_btn = b
                        break
            if (is_formation or start_btn is not None) and not self.guard.has_paid_marker(img, (1060, 600, 1255, 700), check_ocr=True):
                tx, ty = (start_btn.x, start_btn.y) if start_btn is not None else (1156, 650)
                self.log.info("[Aether][Modal] Xác nhận chiến đấu Aether (top_hdr=%r, xy=(%d,%d)).", top_hdr[:40], tx, ty)
                self.tap(tx, ty, label="Xác nhận chiến đấu Aether", delay=1.4)
                self.wait_and_skip_battle(max_wait_rounds=18)
                return True

        mid_hdr = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(360, 90, 920, 200), upscale=1.6))
        if "cua hang" in mid_hdr or "thuong nhan" in mid_hdr:
            self.log.info("[Aether][Modal] Đóng Thương nhân / Cửa hàng Aether (%r).", mid_hdr[:40])
            self.navigator.dismiss_popups(max_steps=3)
            return True
        return False

    def execute(self) -> None:
        if self.state.is_done_today(self.name):
            self.log.info("[Aether] Đã hoàn tất 7 tầng Aether hôm nay -> bỏ qua.")
            return

        acfg = self._acfg()
        if not self.open_adventure_card(("thien du", "thien dudng", "aether", "dinh cao"), "Mở Thiên đường Aether"):
            self.log.warning("[Aether] Không tìm thấy thẻ Thiên đường Aether trên Phiêu Lưu -> thoát an toàn.")
            self.navigator.go_home()
            return

        tmpl_vn = self.templates.get("btn_aether_vuot_nhanh")
        tmpl_tt = self.templates.get("btn_aether_thu_thach")
        init_img = self.cap()
        init_hdr = self.ocr.normalize_vn(self.ocr.read_text(init_img, roi=(70, 10, 520, 75), upscale=1.8))
        floor_init = self.ocr.normalize_vn(self.ocr.read_text(init_img, roi=(15, 600, 385, 665), upscale=1.6))
        if any(bad in init_hdr for bad in ("phieu luu", "adventure", "cau ca", "fishing", "nguyen to", "con duong", "phu ban", "dieu phai")):
            self.log.warning("[Aether] Đang ở sai màn (%r) -> thoát an toàn.", init_hdr)
            self.navigator.go_home()
            return
        has_modal = (
            (tmpl_vn is not None and find_template(init_img, tmpl_vn, 0.76, roi=(280, 460, 980, 680)) is not None)
            or (tmpl_tt is not None and find_template(init_img, tmpl_tt, 0.74, roi=(280, 460, 1240, 700)) is not None)
            or self._handle_quick_assistant_if_present(init_img)
        )
        if "aether" not in init_hdr and "thien du" not in init_hdr and "tang" not in floor_init and not has_modal:
            self.log.warning("[Aether] Không vào đúng màn Aether (header=%r, floor=%r) -> thoát an toàn.", init_hdr, floor_init)
            self.navigator.go_home()
            return

        floor_roi: ROI = tuple(acfg.get("floor_status_roi", [15, 600, 385, 665]))
        body_y = acfg.get("card_body_y", [475, 605])
        card_tap_y = int(acfg.get("card_tap_y", 410))
        chest_opened = [0]
        last_sig: Optional[str] = None
        tried_rank = 0
        last_floor_key = ""
        last_room_key = ""
        modal_streak = 0
        prev_modal_img: Optional[np.ndarray] = None

        for step in range(120):
            if step % 5 == 0:
                gc.collect()
            img = self.cap()
            if self.navigator.is_home(img):
                break

            if self._handle_open_modal_or_battle(img, tmpl_vn, tmpl_tt, chest_opened, max_free=1):
                last_sig = None
                tried_rank = 0
                if prev_modal_img is not None and frame_similarity(prev_modal_img, img) >= 0.96:
                    modal_streak += 1
                else:
                    modal_streak = 1
                prev_modal_img = img
                if modal_streak >= 6:
                    hdr_dbg = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(102, 10, 800, 85), upscale=1.5))
                    mid_dbg = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(240, 150, 1040, 580), upscale=1.4))
                    self.log.warning("[Aether] Kẹt modal lặp lại (%dx, hdr=%r, mid=%r) -> thoát an toàn.", modal_streak, hdr_dbg[:50], mid_dbg[:70])
                    self.navigator.dismiss_popups(max_steps=3)
                    break
                continue
            modal_streak = 0
            prev_modal_img = None

            room_txt = self.ocr.normalize_vn(self.ocr.read_text(img, roi=floor_roi, upscale=1.5))
            rm_key = re.sub(r"[^a-z0-9:/]+", "", room_txt)
            if rm_key and rm_key != last_room_key:
                last_room_key = rm_key
                chest_opened[0] = 0
            fm = re.search(r"tang\s*(\d+)", room_txt)
            if fm and fm.group(1) != last_floor_key:
                last_floor_key = fm.group(1)
                self.log.info("[Aether] Đang ở Tầng %s (%r).", last_floor_key, room_txt)

            if "lam moi" in room_txt or "hoan thanh" in room_txt:
                self.log.info("[Aether] Đã hoàn tất 7 tầng Aether (%s).", room_txt)
                self.state.mark_done_today(self.name)
                break

            mid_status = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(280, 180, 1000, 520), upscale=1.4))
            if "toan bo pocket" in mid_status or "bai tran" in mid_status or "that bai" in mid_status:
                self.log.info("[Aether] Đội hình thất bại/bại trận (%s) -> dừng an toàn.", mid_status)
                break

            fainted, low_hp = (0, 0)
            if step % 3 == 0:
                fainted, low_hp = self._inspect_and_fix_team()
                img = self.cap()

            active_cards = self._detect_active_cards(img)
            candidates = []
            for cx, title_roi in active_cards:
                title = self.ocr.read_text(img, roi=title_roi, upscale=1.8)
                body = self.ocr.read_text(img, roi=(max(20, cx - 125), int(body_y[0]), min(1260, cx + 125), int(body_y[1])), upscale=1.6)
                if not title and not body:
                    continue
                kind, sc = self.score_card(title, body, fainted, low_hp)
                self.log.info("[Aether] Card x=%d kind=%s score=%.1f title=%r", cx, kind, sc, title)
                candidates.append((sc, kind, cx, title))

            if not candidates:
                recovered = False
                for r_idx in range(4):
                    time.sleep(1.1)
                    if r_idx == 1:
                        self.tap(640, 120, delay=0.6, fast=True)
                    rimg = self.cap()
                    if self.navigator.is_home(rimg):
                        break
                    if self._handle_open_modal_or_battle(rimg, tmpl_vn, tmpl_tt, chest_opened, max_free=1):
                        recovered = True
                        break
                    if self._detect_active_cards(rimg):
                        recovered = True
                        break
                if recovered:
                    last_sig = None
                    tried_rank = 0
                    continue
                self.log.info("[Aether] Không còn thẻ hoạt động tại '%s' -> dừng.", room_txt)
                if "tang 7" in room_txt and "10/10" in room_txt:
                    self.state.mark_done_today(self.name)
                break

            candidates.sort(key=lambda c: c[0], reverse=True)
            sig = f"{room_txt}|{[(c[1], c[2] // 40) for c in candidates]}"
            if sig == last_sig:
                tried_rank += 1
            else:
                last_sig = sig
                tried_rank = 0

            if tried_rank >= len(candidates):
                self.log.warning("[Aether] Đã thử hết %d thẻ tại '%s' -> dừng an toàn.", len(candidates), room_txt)
                break

            _, kind, cx, title = candidates[tried_rank]
            self.tap(cx, card_tap_y, label=f"Chọn thẻ {kind} ({title})", delay=0.65)
            self.tap(cx, card_tap_y, label=f"Kích hoạt thẻ {kind} ({title})", delay=1.15)

            if kind in ("buff", "revive", "heal", "merchant"):
                self.navigator.dismiss_popups(max_steps=2)
            elif kind == "event":
                self.claim_safe_buttons(
                    roi=(240, 220, 1040, 680),
                    max_clicks=1,
                    use_whitelist=False,
                    extra_blacklist=("mua", "kc", "fxu", "tieu hao", "nap"),
                )
                self.navigator.dismiss_popups(max_steps=2)
            elif kind == "chest":
                self._handle_chest_if_present(chest_opened, max_free=1)
            elif kind == "enemy":
                img_e = self.cap()
                mt = find_template(img_e, tmpl_tt, 0.74) if tmpl_tt is not None else None
                if mt is not None and not self.guard.is_paid_button(img_e, mt.bbox):
                    self.tap(mt.x, mt.y, label="Thử thách Aether", delay=1.3)
                    self.wait_and_skip_battle(max_wait_rounds=18)
                elif self.navigator.is_home(img_e):
                    break
                else:
                    self.claim_safe_buttons(roi=(400, 500, 1220, 690), max_clicks=1, extra_blacklist=("mua", "kc"))
                    self.wait_and_skip_battle(max_wait_rounds=16)
            else:
                img_o = self.cap()
                if not self._handle_open_modal_or_battle(img_o, tmpl_vn, tmpl_tt, chest_opened, max_free=1):
                    self.claim_safe_buttons(roi=(240, 300, 1040, 680), max_clicks=1, use_whitelist=True)
                self.navigator.dismiss_popups(max_steps=2)

        m_dot_roi: ROI = tuple(acfg.get("milestone_red_dot_roi", [1020, 595, 1145, 690]))
        if find_red_dots(self.cap(), roi=m_dot_roi):
            rx, ry = tuple(acfg.get("milestone_reward_btn", [1090, 640]))
            self.tap(rx, ry, label="Mở Phần thưởng Aether", delay=1.0)
            self.claim_safe_buttons(roi=(350, 180, 1180, 680), max_clicks=8, use_whitelist=True)
            self.navigator.dismiss_popups(max_steps=2)

        self.navigator.go_home()
