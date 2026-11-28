from __future__ import annotations

import datetime as dt
import re
import time
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

from core.base_task import BaseTask
from core.ocr_engine import RapidOcrPool
from core.vision import ROI, find_orange_buttons, find_red_dots, find_template
from core.watchdog import WatchdogMode

_ELEM_RANK: Tuple[Tuple[int, str, str], ...] = (
    (9, "rong", "Rồng"),
    (8, "bang", "Băng"),
    (7, "da", "Đá"),
    (6, "bay", "Bay"),
    (5, "dat", "Đất"),
    (4, "dien", "Điện"),
    (3, "tien", "Tiên"),
    (2, "ma", "Ma"),
    (1, "thuong", "Thường"),
)


def parse_reset_timer_seconds(text: str) -> Optional[int]:
    """Parse `HH:MM:SS` or `MM:SS` countdown timers into remaining seconds."""
    if not text:
        return None
    m3 = re.search(r"(\d{1,2})\s*[:h]\s*(\d{1,2})\s*[:m]\s*(\d{1,2})", text)
    if m3:
        h, m, s = int(m3.group(1)), int(m3.group(2)), int(m3.group(3))
        total = h * 3600 + m * 60 + s
        return total if total >= 0 else None
    m2 = re.search(r"(\d{1,2})\s*[:m]\s*(\d{1,2})", text)
    if m2:
        m, s = int(m2.group(1)), int(m2.group(2))
        total = m * 60 + s
        return total if total >= 0 else None
    return None


def score_element_node(label_text: str, tier_text: str = "", has_gold_s_badge: bool = False) -> Tuple[int, str, str]:
    """
    Score an Elemental Trial node so Boss tier S always beats Boss tier A/lower (+100),
    followed by team archetype preference (Rồng > Băng > Đá > Bay > ...).
    """
    lbl = RapidOcrPool.normalize_vn(label_text)
    tr = RapidOcrPool.normalize_vn(tier_text)
    is_s = bool(
        has_gold_s_badge
        or "bac s" in tr
        or re.search(r"\bs\b", tr) is not None
        or "bac s" in lbl
        or re.search(r"\bs\b", lbl) is not None
    )
    tier = "S" if is_s else "A"
    elem_score = 0
    elem_name = "Khác"
    for rank, kw, vn_name in _ELEM_RANK:
        if kw in lbl:
            elem_score = rank
            elem_name = vn_name
            break
    total_score = (100 if is_s else 0) + elem_score
    return total_score, tier, elem_name


class ElementalTrialTask(BaseTask):
    """
    Stage 2 Khiêu chiến Nguyên tố v3.2:
    - Strictly NEVER clicks `Từ bỏ` [875, 650] when lacking teammates.
    - Scans 4 element nodes, prioritizes Boss tier S (gold badge / tier text S) then Rồng-Đá-Bay.
    - Sends Guild + Group invites; if room still lacks teammates, reads countdown timer,
      saves `elemental_room` for periodic re-check every 12 minutes, and exits via Back [66, 42]
      so the open room remains active.
    - Runs battle under Watchdog IN_BATTLE if teammates join; if defeated, keeps periodic retry alive.
    """

    name = "elemental_trial"

    def _et_cfg(self) -> Dict[str, Any]:
        return self.ctx.bot_cfg.regions.get("elemental_trial_coords", {})

    @staticmethod
    def _has_gold_s_badge(img: np.ndarray, roi: ROI) -> bool:
        x1, y1, x2, y2 = roi
        rx1, ry1 = max(0, x1 - 15), max(0, y1 - 85)
        rx2, ry2 = min(1280, x2 + 15), min(720, y2 + 10)
        patch = img[ry1:ry2, rx1:rx2]
        if patch.size == 0:
            return False
        hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
        gold_px = int(
            np.count_nonzero(
                (hsv[:, :, 0] >= 16) & (hsv[:, :, 0] <= 34) & (hsv[:, :, 1] >= 140) & (hsv[:, :, 2] >= 165)
            )
        )
        return gold_px >= 90

    def _run_elemental_battle(self, max_wait_rounds: int = 20) -> bool:
        if self.ctx.dry_run:
            return True
        tmpl_bq = self.templates.get("btn_bo_qua")
        tmpl_tv = self.templates.get("btn_tro_ve")
        self.ctx.watchdog.set_mode(WatchdogMode.IN_BATTLE)
        try:
            for _ in range(max_wait_rounds):
                img = self.cap()
                if tmpl_bq is not None:
                    mb = find_template(img, tmpl_bq, 0.85, roi=(0, 280, 220, 480))
                    if mb is not None:
                        self.tap(mb.x, mb.y, label="Bỏ qua trận Nguyên tố", delay=1.2, fast=True)
                        break
                if tmpl_tv is not None:
                    mt = find_template(img, tmpl_tv, 0.75, roi=(420, 520, 860, 700))
                    if mt is not None:
                        res = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(280, 60, 1000, 480), upscale=1.5))
                        won = "that bai" not in res and "choi lai" not in res
                        self.tap(mt.x, mt.y, label="Trở về kết quả Nguyên tố", delay=0.9, fast=True)
                        return won
                time.sleep(0.8)

            won_final = True
            for _ in range(5):
                eimg = self.cap()
                hdr = self.ocr.normalize_vn(self.ocr.read_text(eimg, roi=(120, 10, 600, 75), upscale=1.5))
                if "nguyen to" in hdr or "phong" in hdr or self.navigator.is_home(eimg):
                    return won_final
                res = self.ocr.normalize_vn(self.ocr.read_text(eimg, roi=(280, 60, 1000, 480), upscale=1.5))
                if "that bai" in res or "choi lai" in res:
                    won_final = False
                if tmpl_tv is not None:
                    mt = find_template(eimg, tmpl_tv, 0.75, roi=(420, 520, 860, 700))
                    if mt is not None:
                        self.tap(mt.x, mt.y, label="Trở về Nguyên tố", delay=0.9, fast=True)
                        return won_final
                self.tap(640, 685, delay=0.7, fast=True)
            return won_final
        finally:
            self.ctx.watchdog.set_mode(WatchdogMode.ACTIVE)

    def _enter_elemental_hub(self) -> bool:
        adv_xy = tuple(self.coords.get("adventure", [1100, 468]))
        self.tap(*adv_xy, label="Mở Phiêu Lưu (Nguyên tố)", delay=1.3)
        if not self.header_matches(("phieu luu", "adventure")):
            self.navigator.go_home()
            self.tap(*adv_xy, delay=1.3)
            if not self.header_matches(("phieu luu", "adventure")):
                return False
        ecfg = self._et_cfg()
        ex, ey = tuple(ecfg.get("entry", [1205, 400]))
        self.tap(ex, ey, label="Mở Khiêu chiến Nguyên tố", delay=1.3)
        if not self.header_matches(("nguyen to", "clone")):
            fx, fy = tuple(ecfg.get("entry_fallback", [1150, 400]))
            self.tap(fx, fy, label="Thử mở lại Nguyên tố", delay=1.2)
        return self.header_matches(("nguyen to", "clone"))

    def _select_best_node(self, img_nt: np.ndarray, saved_room: Optional[dict]) -> Tuple[Tuple[int, int], str, str]:
        raw_nodes = self.ctx.bot_cfg.regions.get(
            "elemental_coords",
            [
                [[340, 260], [200, 310, 470, 370]],
                [[945, 260], [810, 310, 1080, 370]],
                [[255, 465], [110, 515, 390, 575]],
                [[1045, 465], [900, 515, 1180, 575]],
            ],
        )
        saved_elem_norm = self.ocr.normalize_vn(str((saved_room or {}).get("element", "")))
        candidates: List[Tuple[int, Tuple[int, int], str, str]] = []
        for xy_raw, lroi_raw in raw_nodes:
            ex, ey = int(xy_raw[0]), int(xy_raw[1])
            lroi: ROI = (int(lroi_raw[0]), int(lroi_raw[1]), int(lroi_raw[2]), int(lroi_raw[3]))
            lbl = self.ocr.normalize_vn(self.ocr.read_text(img_nt, roi=lroi, upscale=1.8))
            tier_roi: ROI = (max(0, ex - 130), max(0, ey - 110), min(1280, ex + 130), min(720, ey + 40))
            tier_txt = self.ocr.normalize_vn(self.ocr.read_text(img_nt, roi=tier_roi, upscale=1.6))
            gold_s = self._has_gold_s_badge(img_nt, lroi)
            sc, tier, ename = score_element_node(lbl, tier_txt, has_gold_s_badge=gold_s)
            if saved_elem_norm and saved_elem_norm in lbl:
                sc += 200
            candidates.append((sc, (ex, ey), tier, ename))
        candidates.sort(key=lambda item: item[0], reverse=True)
        _, best_xy, best_tier, best_name = candidates[0]
        return best_xy, best_tier, best_name

    def _claim_records(self, ecfg: Dict[str, Any]) -> None:
        dot_roi: ROI = tuple(ecfg.get("records_red_dot_roi", [45, 305, 115, 385]))
        if find_red_dots(self.cap(), roi=dot_roi):
            rx, ry = tuple(ecfg.get("records_btn", [80, 345]))
            self.tap(rx, ry, label="Mở Ghi chép Nguyên tố", delay=0.85)
            self.claim_safe_buttons(roi=(350, 180, 1120, 660), max_clicks=5, use_whitelist=True)
            self.navigator.dismiss_popups(max_steps=2)

    def execute(self) -> None:
        if self.state.is_done_today(self.name):
            self.log.info("[ElementalTrial] Đã hết lượt Nguyên tố hôm nay -> bỏ qua.")
            return

        if not self._enter_elemental_hub():
            self.navigator.go_home()
            return

        ecfg = self._et_cfg()
        room_hdr_roi: ROI = tuple(ecfg.get("room_header_roi", [120, 10, 600, 75]))
        attempts_roi: ROI = tuple(ecfg.get("attempts_roi", [540, 140, 1120, 230]))
        invite_guild = tuple(ecfg.get("invite_guild", [725, 455]))
        invite_group = tuple(ecfg.get("invite_group", [725, 515]))
        start_roi: ROI = tuple(ecfg.get("start_battle_roi", [560, 600, 920, 700]))
        start_fallback = tuple(ecfg.get("start_battle", [725, 650]))
        back_xy = tuple(self.coords.get("back_btn", [66, 42]))

        for _attempt in range(3):
            img_nt = self.cap()
            if not self.header_matches(("nguyen to", "clone")):
                break

            saved_room = self.state.data.get("elemental_room")
            best_xy, best_tier, best_elem = self._select_best_node(img_nt, saved_room)
            self.tap(best_xy[0], best_xy[1], label=f"Chọn Nguyên tố {best_elem} (Bậc {best_tier})", delay=1.0)

            img_pop = self.cap()
            if self.guard.has_paid_marker(img_pop, (200, 360, 520, 460), check_ocr=True):
                self.log.warning("[ElementalTrial] Phát hiện yêu cầu phí ở popup -> dừng an toàn.")
                break

            # Prefer 'Tham gia' (join existing tier S room) when available, else 'Tạo phòng'
            join_btn = None
            create_btn = None
            for b in find_orange_buttons(img_pop, roi=(120, 180, 1160, 680), min_area=400):
                if self.guard.is_paid_button(img_pop, b.bbox):
                    continue
                bt = self.ocr.normalize_vn(self.ocr.read_text(img_pop, roi=b.bbox, upscale=1.8))
                if "tham gia" in bt and join_btn is None:
                    join_btn = (b.x, b.y, f"Tham gia nhanh Nguyên tố ({best_elem} {best_tier})")
                elif "tao phong" in bt and create_btn is None:
                    create_btn = (b.x, b.y, f"Tạo phòng Nguyên tố ({best_elem} {best_tier})")

            picked_btn = join_btn or create_btn or (400, 410, f"Mở phòng Nguyên tố ({best_elem} {best_tier})")
            self.tap(picked_btn[0], picked_btn[1], label=picked_btn[2], delay=1.3)

            img_room = self.cap()
            room_hdr = self.ocr.normalize_vn(self.ocr.read_text(img_room, roi=room_hdr_roi, upscale=1.6))
            rem_nt = self.ocr.read_text(img_room, roi=attempts_roi, upscale=1.6)
            cur_nt, _ = self.ocr.parse_fraction(rem_nt)
            if cur_nt == 0 or "het luot" in self.ocr.normalize_vn(rem_nt):
                self.log.info("[ElementalTrial] Đã hết lượt hôm nay (%s).", rem_nt)
                self.state.clear_elemental_room()
                self.state.mark_done_today(self.name)
                self.tap(back_xy[0], back_xy[1], label="Thoát phòng Nguyên tố (hết lượt)", delay=0.8)
                break

            rem_attempts = int(cur_nt) if cur_nt is not None else 1
            timer_txt = self.ocr.read_text(img_room, roi=(120, 85, 1160, 210), upscale=1.6)
            ttl_sec = parse_reset_timer_seconds(timer_txt)
            if ttl_sec is None or ttl_sec < 120:
                ttl_sec = 3600
            expires_iso = (dt.datetime.now() + dt.timedelta(seconds=ttl_sec)).isoformat(timespec="seconds")

            if "phong" in room_hdr:
                self.tap(invite_guild[0], invite_guild[1], label="Lời mời Guild Nguyên tố", delay=0.6)
                self.tap(invite_group[0], invite_group[1], label="Lời mời nhóm Nguyên tố", delay=2.0)

                im_start = self.cap()
                start_b = None
                for b in find_orange_buttons(im_start, roi=start_roi, min_area=600):
                    if self.guard.is_paid_button(im_start, b.bbox):
                        continue
                    bt = self.ocr.normalize_vn(self.ocr.read_text(im_start, roi=b.bbox, upscale=1.8))
                    if "bat dau" in bt or "thu thach" in bt:
                        start_b = b
                        break

                if start_b is not None:
                    self.tap(start_b.x, start_b.y, label="Bắt đầu thử thách Nguyên tố", delay=1.6)
                elif not self.guard.has_paid_marker(im_start, start_roi, check_ocr=True):
                    self.tap(start_fallback[0], start_fallback[1], label="Thử Bắt đầu Nguyên tố", delay=1.6)

            after_try = self.cap()
            still_room = "phong" in self.ocr.normalize_vn(self.ocr.read_text(after_try, roi=room_hdr_roi, upscale=1.6))
            if still_room:
                # Never click Từ bỏ [875, 650]; persist recheck schedule and exit via Back [66, 42]
                self.state.update_elemental_room(
                    element_name=best_elem,
                    boss_tier=best_tier,
                    expires_at_iso=expires_iso,
                    remaining_attempts=rem_attempts,
                )
                self.log.info(
                    "[ElementalTrial] Phòng %s (Bậc %s) chưa đủ người -> giữ phòng & thoát Back (kiểm tra lại sau %ds tối đa tới %s).",
                    best_elem,
                    best_tier,
                    ttl_sec,
                    expires_iso,
                )
                self.tap(back_xy[0], back_xy[1], label="Thoát tạm giữ phòng Nguyên tố", delay=0.9)
                break

            won = self._run_elemental_battle(max_wait_rounds=20)
            self.navigator.dismiss_popups(max_steps=3)
            if not won:
                self.state.update_elemental_room(
                    element_name=best_elem,
                    boss_tier=best_tier,
                    expires_at_iso=expires_iso,
                    remaining_attempts=rem_attempts,
                )
                self.log.info("[ElementalTrial] Đánh thất bại -> giữ lịch kiểm tra lại và thoát làm việc khác.")
                self.tap(back_xy[0], back_xy[1], label="Thoát Nguyên tố sau thất bại", delay=0.9)
                break

            # Won battle: if dropped back to room list, refresh remaining attempts
            rem_post = self.ocr.read_text(self.cap(), roi=attempts_roi, upscale=1.6)
            cur_post, _ = self.ocr.parse_fraction(rem_post)
            if cur_post == 0 or "het luot" in self.ocr.normalize_vn(rem_post):
                self.state.clear_elemental_room()
                self.state.mark_done_today(self.name)
                break
            if cur_post is not None:
                self.state.update_elemental_room(best_elem, best_tier, expires_iso, int(cur_post))

        self._claim_records(ecfg)
        self.navigator.go_home()
