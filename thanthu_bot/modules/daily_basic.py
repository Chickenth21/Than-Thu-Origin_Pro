from __future__ import annotations

from core.base_task import BaseTask
from core.vision import find_orange_buttons, find_red_dots, is_orange_btn


class DailyBasicTask(BaseTask):
    """
    Stage 1 Daily Basics:
    - Hidden Lobby spawns (0 KC)
    - Điểm danh (free cumulative + milestone chests; blocks 10 KC make-up)
    - Thư, Bạn bè (Nhận + Tặng), Pokédex red dots (0 KC)
    - Quà Online (Hoopa Row 1 via chunked OCR)
    - Tiệc Poké (free Dùng + optional 10 KC make-up only if spend_policy flag allows)
    - Nhiệm vụ (Hằng ngày + 5 chests, Hằng tuần, Cốt truyện) + Thành tựu (7 tabs + chest)
    """

    name = "daily_basic"

    def allowed_diamond_spend(self) -> float:
        flags = self.spend_policy.get("feature_flags", {})
        if flags.get("allow_poke_feast_makeup_10kc", False):
            return 30.0
        return 0.0

    def _tap_hidden_lobby_spawns(self) -> None:
        if not self.navigator.is_home(self.cap()):
            return
        for sx, sy in ((310, 555), (465, 555), (620, 555), (750, 555)):
            self.tap(sx, sy, label=f"Chạm Poke ẩn sảnh ({sx},{sy})", delay=0.4)
        self.navigator.dismiss_popups(max_steps=1)
        self.navigator.go_home()

    def _claim_checkin(self) -> None:
        cx, cy = self.coords.get("checkin", [42, 272])
        self.tap(cx, cy, label="Mở Điểm danh", delay=1.2)
        if self.navigator.is_home(self.cap()):
            return
        for _ in range(5):
            im = self.cap()
            clicked = False
            for b in find_orange_buttons(im, roi=(130, 540, 260, 630), min_area=450):
                bt = self.ocr.normalize_vn(self.ocr.read_text(im, roi=b.bbox, upscale=1.8))
                if ("nhan" in bt or bt == "") and not self.guard.is_paid_button(im, b.bbox):
                    self.tap(b.x, b.y, label="Nhận thưởng Tổng cộng Điểm danh", delay=1.0)
                    self.navigator.dismiss_popups(max_steps=2)
                    clicked = True
                    break
            if not clicked:
                break

        for chest_x in (525, 700, 885):
            if find_red_dots(self.cap(), roi=(chest_x - 45, 520, chest_x + 45, 605)):
                self.tap(chest_x, 565, label=f"Mở rương Điểm danh x={chest_x}", delay=0.8)
                self.navigator.dismiss_popups(max_steps=2)

        im_r = self.cap()
        for b in find_orange_buttons(im_r, roi=(920, 530, 1140, 645), min_area=550):
            if not self.guard.is_paid_button(im_r, b.bbox):
                bu_txt = self.ocr.normalize_vn(self.ocr.read_text(im_r, roi=(915, 495, 1140, 560), upscale=1.6))
                if "tieu hao" not in bu_txt and "bu" not in bu_txt and "kc" not in bu_txt:
                    self.tap(b.x, b.y, label="Điểm danh hằng ngày", delay=0.9)
                    self.navigator.dismiss_popups(max_steps=2)
                break
        self.navigator.go_home()

    def _claim_mail_friends_pokedex(self) -> None:
        if find_red_dots(self.cap(), roi=(45, 90, 128, 165)):
            self.tap(*self.coords.get("mail", [72, 132]), label="Mở Thư", delay=1.1)
            self.tap(824, 622, label="Nhận tất cả Thư", delay=1.1)
            self.navigator.dismiss_popups(max_steps=2)
            self.navigator.go_home()

        if find_red_dots(self.cap(), roi=(8, 295, 95, 405)):
            self.tap(*self.coords.get("friends", [38, 340]), label="Mở Bạn bè", delay=1.1)
            self.tap(320, 635, label="Nhận tất cả thể lực Bạn bè", delay=0.9)
            self.tap(720, 635, label="Tặng tất cả thể lực Bạn bè", delay=0.9)
            self.navigator.go_home()

        if find_red_dots(self.cap(), roi=(650, 615, 735, 695)):
            self.tap(*self.coords.get("pokedex", [688, 665]), label="Mở Pokédex", delay=1.2)
            self.claim_safe_buttons(roi=(200, 160, 1200, 680), max_clicks=4, use_whitelist=True)
            self.navigator.go_home()

    def _claim_online_gifts(self) -> None:
        strip_roi = tuple(self.rois.get("row1_strip", (440, 115, 1230, 165)))
        icon_y = int(self.rois.get("row1_icon_y", 98))
        for _ in range(5):
            lob = self.cap()
            hit = self.ocr.scan_strip_chunks(lob, (350, strip_roi[1], 780, strip_roi[3]), icon_y, ("qua online", "online"))
            hx, hy = (hit[0], hit[1]) if hit else tuple(self.coords.get("online_reward", [520, 118]))
            txt = self.ocr.normalize_vn(self.ocr.read_text(lob, roi=(max(0, hx - 70), 115, min(1280, hx + 70), 175), upscale=1.8))
            if "co the nhan" not in txt:
                break
            self.tap(hx, hy, label="Quà Online (Hoopa)", delay=1.1)
            # Handle optional Quà tặng của Hoopa 2-box free pick modal (Wind #25)
            pop = self.cap()
            pop_hdr = self.ocr.normalize_vn(self.ocr.read_text(pop, roi=(320, 90, 960, 210), upscale=1.6))
            if ("hoopa" in pop_hdr or "qua tang" in pop_hdr) and not self.guard.has_paid_marker(pop, (260, 200, 1020, 560), check_ocr=True):
                self.tap(480, 390, label="Chọn hộp quà Hoopa #1", delay=0.6)
                self.tap(790, 390, label="Chọn hộp quà Hoopa #2", delay=0.6)
            self.navigator.dismiss_popups(max_steps=2)
            self.navigator.go_home()

    def _claim_growth_guide(self) -> None:
        """Check Hướng dẫn tăng trưởng banner below Phiêu Lưu for free milestone Gold/KC (Celsius #109)."""
        if find_red_dots(self.cap(), roi=(1020, 505, 1235, 575)):
            self.tap(1120, 540, label="Mở Hướng dẫn tăng trưởng", delay=1.1)
            if not self.navigator.is_home(self.cap()):
                self.claim_safe_buttons(roi=(240, 180, 1200, 680), max_clicks=4, use_whitelist=True)
                self.navigator.go_home()

    def _claim_poke_feast(self) -> None:
        lob = self.cap()
        strip_roi = tuple(self.rois.get("row1_strip", (440, 115, 1230, 165)))
        icon_y = int(self.rois.get("row1_icon_y", 98))
        hit = self.ocr.scan_strip_chunks(lob, strip_roi, icon_y, ("phuc loi", "phuc"))
        wx, wy = (hit[0], hit[1]) if hit else tuple(self.coords.get("welfare", [1174, 98]))
        self.tap(wx, wy, label="Mở Phúc lợi (Tiệc Poké)", delay=1.3)
        if self.navigator.is_home(self.cap()):
            return

        allow_makeup = bool(self.spend_policy.get("feature_flags", {}).get("allow_poke_feast_makeup_10kc", False))
        self.tap(92, 354, label="Rail Phúc lợi", delay=0.9)
        self.tap(239, 127, label="Phúc lợi -> Tiệc Poké", delay=0.9)

        for mx, my, mname in (
            (429, 629, "Bữa sáng"),
            (667, 630, "Bữa trưa"),
            (907, 629, "Bữa tối"),
            (1145, 629, "Bữa khuya"),
        ):
            img_m = self.cap()
            if not find_orange_buttons(img_m, roi=(mx - 75, my - 35, mx + 75, my + 35), min_area=400):
                continue
            btxt = self.ocr.normalize_vn(self.ocr.read_text(img_m, roi=(mx - 75, my - 30, mx + 75, my + 30), upscale=1.8))
            if "bu" in btxt:
                if not allow_makeup:
                    continue
                cost_txt = self.ocr.normalize_vn(self.ocr.read_text(img_m, roi=(mx - 75, my - 80, mx + 75, my - 20), upscale=1.8))
                if "fxu" in cost_txt:
                    continue
                self.tap(mx, my, label=f"Nhận bù Tiệc Poké 10 KC ({mname})", delay=1.0)
                im_cf = self.cap()
                for cb in find_orange_buttons(im_cf, roi=(360, 420, 920, 590), min_area=500):
                    cbt = self.ocr.normalize_vn(self.ocr.read_text(im_cf, roi=cb.bbox, upscale=1.6))
                    if any(k in cbt for k in ("xac nhan", "dong y", "nhan")):
                        self.tap(cb.x, cb.y, label="Xác nhận Nhận bù Tiệc Poké", delay=0.9)
                        break
                self.navigator.dismiss_popups(max_steps=2)
            elif "dung" in btxt or "nhan" in btxt or "an" in btxt or btxt == "":
                if not self.guard.is_paid_button(img_m, (mx - 65, my - 25, mx + 65, my + 25)):
                    self.tap(mx, my, label=f"Dùng Tiệc Poké miễn phí ({mname})", delay=1.0)
                    self.navigator.dismiss_popups(max_steps=2)

        self.navigator.go_home()

    def _claim_quests_and_achievements(self) -> None:
        # 1) Nhiệm vụ (Hằng ngày / Hằng tuần / Cốt truyện)
        self.tap(*self.coords.get("quests", [942, 665]), label="Mở menu Nhiệm vụ", delay=1.0)
        self.tap(868, 565, label="Mở bảng Nhiệm vụ", delay=1.3)
        for tab_name, ty in (("Hằng ngày", 175), ("Hằng tuần", 242), ("Cốt truyện", 315)):
            self.tap(115, ty, label=f"Tab {tab_name}", delay=0.85)
            for pass_i in range(2):
                if is_orange_btn(self.cap(), 1135, 650):
                    self.tap(1135, 650, label=f"Nhận tất cả ({tab_name})", delay=0.9)
                    self.navigator.dismiss_popups(max_steps=3)
                self.claim_safe_buttons(roi=(980, 230, 1215, 675), max_clicks=6)
                if pass_i == 0:
                    self.swipe(780, 560, 780, 260, duration_ms=320, delay=0.55)
            if tab_name in ("Hằng ngày", "Hằng tuần"):
                for cx in (465, 595, 725, 855, 985):
                    self.tap(cx, 175, delay=0.3, fast=True)
                    self.navigator.dismiss_popups(max_steps=2)
                if tab_name == "Hằng ngày":
                    nd_txt = self.ocr.read_text(self.cap(), roi=(340, 110, 475, 165), upscale=2.0)
                    self.log.info("[DailyBasic] Tiến độ Năng động: %r", nd_txt)
            elif tab_name == "Cốt truyện" and find_red_dots(self.cap(), roi=(300, 590, 445, 690)):
                self.tap(355, 650, label="Mở Thẻ thám hiểm Cốt truyện", delay=1.1)
                self.claim_safe_buttons(roi=(200, 180, 1200, 670), max_clicks=5, use_whitelist=True)
                self.tap(66, 42, delay=0.7)
        self.navigator.go_home()

        # 2) Thành tựu (7 tabs + chest)
        self.tap(*self.coords.get("quests", [942, 665]), label="Mở menu Nhiệm vụ", delay=1.0)
        self.tap(955, 565, label="Mở bảng Thành tựu", delay=1.3)
        for ty in (175, 245, 315, 385, 455, 525, 595):
            self.tap(115, ty, label=f"Tab Thành tựu y={ty}", delay=0.7)
            for pass_i in range(2):
                if is_orange_btn(self.cap(), 1135, 650):
                    self.tap(1135, 650, label=f"Nhận tất cả Thành tựu y={ty}", delay=0.9)
                    self.navigator.dismiss_popups(max_steps=2)
                self.claim_safe_buttons(roi=(1000, 240, 1210, 640), max_clicks=5)
                if pass_i == 0 and find_red_dots(self.cap(), roi=(40, ty - 35, 210, ty + 35)):
                    self.swipe(780, 560, 780, 260, duration_ms=320, delay=0.55)
                else:
                    break
        self.tap(1185, 225, delay=0.6)
        self.navigator.dismiss_popups(max_steps=2)
        self.navigator.go_home()

        # 3) Huy chương (3rd button on Nhiệm vụ drawer per Celsius #108)
        self.tap(*self.coords.get("quests", [942, 665]), label="Mở menu Nhiệm vụ (Huy chương)", delay=1.0)
        if find_red_dots(self.cap(), roi=(995, 515, 1090, 610)):
            self.tap(1042, 565, label="Mở bảng Huy chương", delay=1.2)
            if not self.navigator.is_home(self.cap()):
                self.claim_safe_buttons(roi=(240, 180, 1200, 680), max_clicks=5, use_whitelist=True)
        self.navigator.go_home()

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self._only_final_quests = False

    def claim_final_quests_only(self) -> bool:
        """Re-sweep Nhiệm vụ / Thành tựu / Huy chương at the end of full pipeline to collect 100/100 Năng động chests."""
        self._only_final_quests = True
        try:
            return self.run()
        finally:
            self._only_final_quests = False

    def execute(self) -> None:
        if self._only_final_quests:
            self._claim_quests_and_achievements()
            return
        self._tap_hidden_lobby_spawns()
        self._claim_mail_friends_pokedex()
        self._claim_checkin()
        self._claim_online_gifts()
        self._claim_poke_feast()
        self._claim_growth_guide()
        self._claim_quests_and_achievements()
