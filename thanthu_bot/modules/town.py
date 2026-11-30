from __future__ import annotations

from typing import Any, Dict

from core.base_task import BaseTask
from core.vision import ROI, find_orange_buttons, find_red_dots, find_template, is_orange_btn


class TownTask(BaseTask):
    """
    P0 Town Automation (strictly 0 KC):
    - Checks Lobby bottom-left shortcut banner (`Tiệc thị trấn GO >>`).
    - Claims `Thu thập tất cả` in Town.
    - Claims free red-dot alerts on `Đài ước nguyện` & `Ngân hàng tài chính`.
    - Sweeps `Cuộc thám hiểm bí ẩn / Điều phái Nghỉ Dưỡng` rewards & safe dispatches.
    """

    name = "town"

    def _tcfg(self) -> Dict[str, Any]:
        return self.ctx.bot_cfg.regions.get("town_coords", {})

    def _check_lobby_town_party(self, tcfg: Dict[str, Any]) -> None:
        p_roi: ROI = tuple(tcfg.get("lobby_town_party_roi", [15, 555, 265, 650]))
        lob = self.cap()
        txt = self.ocr.normalize_vn(self.ocr.read_text(lob, roi=p_roi, upscale=1.6))
        if "tiec" in txt and "thi tran" in txt:
            self.tap((p_roi[0] + p_roi[2]) // 2, (p_roi[1] + p_roi[3]) // 2, label="Mở Tiệc thị trấn (Lối tắt)", delay=1.2)
            if not self.navigator.is_home(self.cap()):
                self.claim_safe_buttons(roi=(240, 180, 1180, 680), max_clicks=4, use_whitelist=True)
                self.navigator.go_home()

    def _claim_free_building(self, bx: int, by: int, label: str) -> None:
        self.tap(bx, by, label=f"Kiểm tra {label}", delay=1.0)
        img = self.cap()
        if not self.guard.has_paid_marker(img, (240, 160, 1040, 660), check_ocr=True):
            for b in find_orange_buttons(img, roi=(320, 380, 960, 670), min_area=650):
                if self.guard.is_paid_button(img, b.bbox):
                    continue
                bt = self.ocr.normalize_vn(self.ocr.read_text(img, roi=b.bbox, upscale=1.8))
                if any(k in bt for k in ("nhan", "uoc", "mien")) and not any(bk in bt for bk in ("kc", "mua", "nap", "fxu")):
                    self.tap(b.x, b.y, label=f"{label}: {bt}", delay=0.9)
                    self.navigator.dismiss_popups(max_steps=2)
                    break
        self.navigator.dismiss_popups(max_steps=2)
        tmpl_collect = self.templates.get("btn_town_collect_all")
        if tmpl_collect is None or find_template(self.cap(), tmpl_collect, 0.72) is None:
            back_xy = tuple(self.coords.get("back_btn", [66, 42]))
            self.tap(back_xy[0], back_xy[1], delay=0.7)

    def _run_secret_exploration(self, tcfg: Dict[str, Any]) -> None:
        self.swipe(1000, 400, 300, 400, duration_ms=350, delay=0.9)
        se_xy = tuple(tcfg.get("secret_explore", [810, 150]))
        self.tap(int(se_xy[0]), int(se_xy[1]), label="Mở Cuộc thám hiểm bí ẩn / Điều phái Nghỉ Dưỡng", delay=1.4)

        isl_xy = tuple(tcfg.get("island", [200, 260]))
        act_xy = tuple(tcfg.get("action", [890, 560]))
        eq_xy = tuple(tcfg.get("equip", [1102, 635]))
        back_xy = tuple(self.coords.get("back_btn", [66, 42]))

        for attempt in range(4):
            img = self.cap()
            teams_txt = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(20, 650, 260, 705), upscale=1.8))
            cur_t, _ = self.ocr.parse_fraction(teams_txt)
            self.tap(int(isl_xy[0]), int(isl_xy[1]), label=f"Chọn đảo Thám hiểm bí ẩn #{attempt + 1}", delay=1.1)
            img_m = self.cap()
            m_txt = self.ocr.normalize_vn(self.ocr.read_text(img_m, roi=(280, 150, 960, 260), upscale=1.6))
            if "dieu phai thanh cong" in m_txt or "phan thuong" in m_txt:
                self.tap(640, 660, label="Đóng thưởng Thám hiểm bí ẩn", delay=0.8, fast=True)
                continue
            if is_orange_btn(img_m, int(act_xy[0]), int(act_xy[1])) and not self.guard.has_paid_marker(
                img_m, (720, 500, 1020, 620), check_ocr=True
            ):
                self.tap(int(act_xy[0]), int(act_xy[1]), label="Hành động Thám hiểm bí ẩn", delay=1.1)
                img_d = self.cap()
                if self.guard.has_paid_marker(img_d, (280, 180, 1020, 660), check_ocr=True):
                    self.navigator.dismiss_popups(max_steps=2)
                    break
                if is_orange_btn(img_d, 1040, 620) and not self.guard.is_paid_button(img_d, (960, 585, 1120, 655)):
                    self.tap(1040, 620, delay=0.9)
                self.claim_safe_buttons(roi=(400, 450, 1150, 690), max_clicks=2, use_whitelist=True)
            elif cur_t == 0:
                self.tap(1038, 125, delay=0.6)
                break
            if cur_t == 0:
                break

        if find_red_dots(self.cap(), roi=(1050, 585, 1160, 675)):
            self.tap(int(eq_xy[0]), int(eq_xy[1]), label="Mở Thiết bị Thám hiểm bí ẩn", delay=1.1)
            self.claim_safe_buttons(roi=(350, 420, 1180, 680), max_clicks=3, use_whitelist=True)
            self.tap(1110, 120, delay=0.6)

        self.tap(back_xy[0], back_xy[1], label="Thoát Thám hiểm bí ẩn", delay=0.9)

    def execute(self) -> None:
        tcfg = self._tcfg()
        self._check_lobby_town_party(tcfg)

        self.tap(*self.coords.get("town", [1200, 665]), label="Vào Thị trấn", delay=1.6)
        tmpl_collect = self.templates.get("btn_town_collect_all")
        m = find_template(self.cap(), tmpl_collect, 0.72) if tmpl_collect is not None else None
        if m is not None and not self.guard.is_paid_button(self.cap(), m.bbox):
            self.tap(m.x, m.y, label="Thu thập tất cả Thị trấn", delay=1.3)
            self.navigator.dismiss_popups(max_steps=2)
        else:
            collect_txt = self.ocr.normalize_vn(self.ocr.read_text(self.cap(), roi=(780, 600, 1020, 685), upscale=1.6))
            if "thu thap" in collect_txt:
                cx, cy = tuple(tcfg.get("collect_all", [855, 640]))
                self.tap(int(cx), int(cy), label="Thu thập tất cả Thị trấn (OCR)", delay=1.3)
                self.navigator.dismiss_popups(max_steps=2)

        w_dot: ROI = tuple(tcfg.get("wish_dot_roi", [690, 260, 810, 360]))
        if find_red_dots(self.cap(), roi=w_dot):
            wx, wy = tuple(tcfg.get("wish_fountain", [710, 340]))
            self._claim_free_building(int(wx), int(wy), "Đài ước nguyện")

        b_dot: ROI = tuple(tcfg.get("bank_dot_roi", [865, 295, 965, 395]))
        if find_red_dots(self.cap(), roi=b_dot):
            bx, by = tuple(tcfg.get("bank", [880, 395]))
            self._claim_free_building(int(bx), int(by), "Ngân hàng tài chính")

        self._run_secret_exploration(tcfg)
        self.log.info("[Town] Hoàn tất thu thập, công trình miễn phí & Thám hiểm bí ẩn.")
        self.navigator.go_home()
