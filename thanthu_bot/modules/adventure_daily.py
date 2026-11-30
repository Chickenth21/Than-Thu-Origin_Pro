from __future__ import annotations

import re
from typing import Optional

from core.base_task import BaseTask
from core.vision import find_orange_buttons, find_red_dots, find_template, is_orange_btn


class AdventureDailyTask(BaseTask):
    """
    Stage 1 Daily PvE Resources (strictly 0 KC):
    - Auto-skips legacy Daily Dungeons at Trainer Lv.90+ to preserve attempts for Extreme Dungeons (Celsius #148).
    - Otherwise sweeps 5 Phụ bản hàng ngày, Điều phái, and Ải Tinh Anh 3/3.
    """

    name = "adventure_daily"

    @staticmethod
    def parse_player_level(text: str) -> Optional[int]:
        """Parse numeric trainer level (1..200) from OCR text such as 'Lv.62' or 'Lv 90'."""
        if not text:
            return None
        m = re.search(r"(?:lv\.?\s*)?(\d{1,3})", text.lower())
        if not m:
            return None
        val = int(m.group(1))
        return val if 1 <= val <= 200 else None

    def _sweep_single_dungeon(self, label: str) -> None:
        for _ in range(5):
            img_d = self.cap()
            rem_txt = self.ocr.read_text(img_d, roi=(50, 110, 175, 170), upscale=1.8)
            cur_att, _ = self.ocr.parse_fraction(rem_txt)
            if cur_att == 0:
                self.log.info("[%s] Đã hết lượt hôm nay (%s).", label, rem_txt)
                break
            btns = find_orange_buttons(img_d, roi=(950, 140, 1220, 680), min_area=700)
            if not btns:
                break
            sweeps = []
            fights = []
            for b in btns:
                if self.guard.is_paid_button(img_d, b.bbox):
                    continue
                bt = self.ocr.normalize_vn(self.ocr.read_text(img_d, roi=b.bbox, upscale=1.8))
                if "quet" in bt:
                    sweeps.append((b.y, b, bt))
                elif "thu thach" in bt or "khieu chien" in bt:
                    fights.append((b.y, b, bt))
            if sweeps:
                sweeps.sort(key=lambda item: item[0], reverse=True)
                _, tgt, btxt = sweeps[0]
                self.tap(tgt.x, tgt.y, label=f"{label}: {btxt}", delay=1.1)
                self.tap(640, 660, delay=0.65, fast=True)
                self.navigator.dismiss_popups(max_steps=2)
            elif fights:
                fights.sort(key=lambda item: item[0], reverse=True)
                _, tgt, btxt = fights[0]
                self.tap(tgt.x, tgt.y, label=f"{label}: {btxt}", delay=1.3)
                img_f = self.cap()
                if not self.header_matches(("phu ban", "thu thach")) and not self.guard.is_paid_button(img_f, (1060, 615, 1255, 700)):
                    f_btns = find_orange_buttons(img_f, roi=(1060, 615, 1255, 705), min_area=700)
                    if f_btns:
                        self.tap(f_btns[0].x, f_btns[0].y, label=f"Xác nhận {label}", delay=1.3)
                self.wait_and_skip_battle(max_wait_rounds=16)
                self.navigator.dismiss_popups(max_steps=2)
            else:
                break

    def _run_daily_dungeons(self) -> None:
        lv_txt = self.ocr.read_text(self.cap(), roi=(70, 8, 185, 56), upscale=2.0)
        player_lv = self.parse_player_level(lv_txt)
        if player_lv is not None and player_lv >= 90:
            self.log.warning(
                "[Adventure] HLV đạt Lv.%d >= 90 -> bỏ qua Phụ bản Hằng ngày cũ để giữ lượt Phụ bản Cực Hạn (Celsius #148).",
                player_lv,
            )
            return

        if not self.open_adventure_card(("phu ban", "hang ngay"), "Mở Phụ bản hàng ngày"):
            self.tap(210, 400, label="Mở Phụ bản hàng ngày", delay=1.3)
        if self.header_matches(("phu ban",)):
            for idx, px in enumerate((160, 465, 770, 1070), start=1):
                self.tap(px, 400, label=f"Mở Phụ bản #{idx}", delay=1.1)
                if not self.header_matches(("phu ban hang",)):
                    self._sweep_single_dungeon(f"Phụ bản #{idx}")
                    if not self.header_matches(("phu ban hang",)):
                        self.tap(66, 42, label="Về danh sách Phụ bản", delay=0.95)
            self.swipe(1050, 400, 200, 400, duration_ms=400, delay=0.85)
            for idx_extra, px_extra in ((5, 705), (6, 970)):
                self.tap(px_extra, 400, label=f"Kiểm tra Phụ bản #{idx_extra}", delay=1.1)
                if not self.header_matches(("phu ban hang",)):
                    self._sweep_single_dungeon(f"Phụ bản #{idx_extra}")
                    if not self.header_matches(("phu ban hang",)):
                        self.tap(66, 42, label="Về danh sách Phụ bản", delay=0.95)
            if self.header_matches(("phu ban",)):
                self.tap(66, 42, label="Về Phiêu Lưu", delay=1.0)

    def _run_dispatch(self) -> None:
        if not self.open_adventure_card(("dieu phai",), "Mở Điều phái"):
            self.tap(810, 400, label="Mở Điều phái", delay=1.3)
        if not self.header_matches(("dieu phai",)):
            return

        for _ in range(3):
            claimed_dp = 0
            for _ in range(5):
                img_dp = self.cap()
                did_c = False
                for b in find_orange_buttons(img_dp, roi=(80, 560, 1190, 665), min_area=900):
                    btxt = self.ocr.normalize_vn(self.ocr.read_text(img_dp, roi=b.bbox, upscale=1.8))
                    if "nhan" in btxt and not self.guard.is_paid_button(img_dp, b.bbox):
                        self.tap(b.x, b.y, label="Nhận Điều phái", delay=1.0)
                        self.tap(640, 660, delay=0.65, fast=True)
                        self.navigator.dismiss_popups(max_steps=2)
                        claimed_dp += 1
                        did_c = True
                        break
                if not did_c:
                    break
            if claimed_dp == 0:
                self.swipe(1000, 400, 300, 400, duration_ms=350, delay=0.7)

        for sw_round in range(2):
            avail_txt = self.ocr.read_text(self.cap(), roi=(680, 645, 920, 705), upscale=1.8)
            cur_av, _ = self.ocr.parse_fraction(avail_txt)
            self.log.info("[Dispatch] Vòng %d avail=%r(%s)", sw_round + 1, avail_txt, cur_av)
            if cur_av == 0:
                break
            for card_x in (205, 515, 825, 205, 515):
                avail_now, _ = self.ocr.parse_fraction(self.ocr.read_text(self.cap(), roi=(680, 645, 920, 705), upscale=1.8))
                if avail_now == 0:
                    break
                self.tap(card_x, 400, label=f"Mở thẻ Điều phái x={card_x}", delay=0.95)
                im_mod = self.cap()
                if not self.ocr.normalize_vn(self.ocr.read_text(im_mod, roi=(630, 305, 860, 360), upscale=1.6)):
                    continue
                self.tap(1175, 211, label="TỰ ĐỘNG chọn Poke Điều phái", delay=0.7)
                img_ready = self.cap()
                if is_orange_btn(img_ready, 924, 657) and not self.guard.is_paid_button(img_ready, (840, 620, 1015, 695)):
                    self.tap(924, 657, label="Xác nhận Phái Điều phái", delay=0.95)
                else:
                    self.tap(45, 350, delay=0.6)
            if sw_round == 0:
                self.swipe(1000, 400, 300, 400, duration_ms=350, delay=0.7)
        self.tap(66, 42, label="Thoát Điều phái", delay=1.0)
        self.navigator.go_home()

    def _run_elite_daily_3x(self) -> None:
        if self.state.is_done_today("elite_daily_3x"):
            return
        self.navigator.go_home()
        st_cur = self.ocr.read_top_resources(self.cap(), rois=self.rois).get("stamina_cur")
        if st_cur is not None and float(st_cur) < 12:
            return

        self.tap(*self.coords.get("expedition", [898, 430]), label="Mở Thám Hiểm (Ải Tinh Anh)", delay=1.4)
        self.tap(330, 655, label="Chuyển tab Ải Khó (Tinh Anh)", delay=1.1)
        if find_red_dots(self.cap(), roi=(1130, 550, 1230, 645)):
            self.tap(1170, 610, label="Mở Rương sao Ải Khó", delay=0.9)
            self.claim_safe_buttons(roi=(350, 200, 1180, 660), max_clicks=4)
            self.navigator.dismiss_popups(max_steps=2)

        tmpl_src = self.templates.get("btn_source_quet_nhanh")
        tmpl_qn = self.templates.get("btn_quet_nhanh")
        tmpl_q = self.templates.get("btn_quet")
        tmpl_swx = self.templates.get("btn_sweep_xac_nhan")

        swept = 0
        for sx, sy in ((690, 185), (990, 390), (665, 455), (395, 305), (300, 515), (500, 500)):
            if swept >= 3:
                break
            self.tap(sx, sy, label=f"Mở ải Khó ({sx},{sy})", delay=1.1)
            img_st = self.cap()
            sweep_xy = None
            for tmpl in (tmpl_src, tmpl_qn, tmpl_q):
                if tmpl is not None:
                    m = find_template(img_st, tmpl, 0.72, roi=(700, 200, 1200, 680))
                    if m is not None and not self.guard.is_paid_button(img_st, m.bbox):
                        sweep_xy = (m.x, m.y)
                        break
            if sweep_xy is None:
                for b in find_orange_buttons(img_st, roi=(620, 420, 1220, 690), min_area=550):
                    btxt = self.ocr.normalize_vn(self.ocr.read_text(img_st, roi=b.bbox, upscale=1.8))
                    if ("quet" in btxt or "ouet" in btxt) and not self.guard.is_paid_button(img_st, b.bbox):
                        sweep_xy = (b.x, b.y)
                        break
            if sweep_xy is None:
                self.tap(1038, 125, delay=0.6)
                continue

            for _ in range(3 - swept):
                img_now = self.cap()
                st_before = self.ocr.read_top_resources(img_now, rois=self.rois).get("stamina_cur")
                if is_orange_btn(img_now, 640, 476) or self.guard.post_click_spend_prompt(img_now, self.navigator.is_reward_overlay):
                    self.tap(510, 495, delay=0.5, fast=True)
                    self.tap(904, 190, delay=0.6)
                    break
                self.tap(sweep_xy[0], sweep_xy[1], label=f"Quét Ải Tinh Anh ({swept + 1}/3)", delay=1.45)
                rimg = self.cap()
                if is_orange_btn(rimg, 640, 476) or self.guard.post_click_spend_prompt(rimg, self.navigator.is_reward_overlay):
                    self.log.info("[Elite3x] Ải (%d,%d) hết lượt / hiện popup KC -> chuyển ải khác (0 KC).", sx, sy)
                    self.tap(510, 495, delay=0.5, fast=True)
                    self.tap(904, 190, delay=0.6)
                    break
                mxn = find_template(rimg, tmpl_swx, 0.75, roi=(280, 520, 620, 685)) if tmpl_swx is not None else None
                res_txt = self.ocr.normalize_vn(self.ocr.read_text(rimg, roi=(280, 80, 960, 220), upscale=1.5))
                st_after = self.ocr.read_top_resources(rimg, rois=self.rois).get("stamina_cur")
                verified = (
                    mxn is not None
                    or "can quet" in res_txt
                    or "nhan vat pham" in res_txt
                    or (isinstance(st_before, (int, float)) and isinstance(st_after, (int, float)) and st_after < st_before)
                )
                if mxn is not None:
                    self.tap(mxn.x, mxn.y, delay=0.8, fast=True)
                else:
                    self.navigator.dismiss_popups(max_steps=2)
                if verified:
                    swept += 1
                else:
                    break
            self.tap(1038, 125, delay=0.6)

        self.log.info("[Elite3x] Hoàn tất quét Ải Tinh Anh: %d/3 lượt.", swept)
        if swept >= 3:
            self.state.mark_done_today("elite_daily_3x")
        self.navigator.go_home()

    def execute(self) -> None:
        self._run_daily_dungeons()
        self._run_dispatch()
        self._run_elite_daily_3x()
