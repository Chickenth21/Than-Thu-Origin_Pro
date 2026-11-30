from __future__ import annotations

import cv2
import numpy as np

from core.base_task import BaseTask
from core.vision import find_orange_buttons, find_red_dots


class GuildTask(BaseTask):
    """
    Stage 1 Full Guild Automation (horizontal-scrolling map):
    - Lobby Lì xì Guild shortcut check
    - Trung tâm huấn luyện (free Slot 1 Đặt + Tab 2 Gia tốc ngẫu nhiên 6/6) with close guard
    - Phòng điều ước (donate free shards + chest + Ước nguyện free)
    - Đóng góp Guild (optional policy mid-tier donate + claim daily/weekly quests)
    - Gói hàng ngày + Lì xì Guild (Lì xì ngày + Lì xì thành viên; NEVER Phát lì xì)
    - Phụ bản Guild (Boss Guild 3x + Phần thưởng)
    """

    name = "guild"

    def allowed_diamond_spend(self) -> float:
        flags = self.spend_policy.get("feature_flags", {})
        if flags.get("allow_guild_mid_tier_diamond", False) and not self.state.is_done_today("guild_mid_donate"):
            return 160.0
        return 0.0

    def _claim_lixi_modal(self) -> None:
        """Collect free daily & member Lì xì envelopes (STRICTLY NEVER tap Phát lì xì)."""
        for ex in (435, 745, 1055):
            if not self.guard.is_paid_button(self.cap(), (ex - 95, 530, ex + 95, 650)):
                self.tap(ex, 330, label=f"Nhận Lì xì ngày x={ex}", delay=0.85)
                self.navigator.dismiss_popups(max_steps=2)
        self.tap(125, 232, label="Tab Lì xì thành viên", delay=0.9)
        for _ in range(2):
            self.claim_safe_buttons(roi=(780, 180, 1185, 660), max_clicks=6, extra_blacklist=("phat",))
            self.swipe(760, 540, 760, 260, duration_ms=300, delay=0.55)

    def _close_modal_until_guild_map(self, close_xy: tuple[int, int] = (1113, 90), title_kw: str = "huan luyen") -> None:
        for _ in range(3):
            hdr = self.ocr.normalize_vn(self.ocr.read_text(self.cap(), roi=(135, 61, 800, 121), upscale=1.6))
            if title_kw not in hdr:
                return
            self.tap(close_xy[0], close_xy[1], label=f"Đóng modal ({title_kw})", delay=0.75)

    def execute(self) -> None:
        # 0) Lobby Lì xì Guild GO>> shortcut
        lob = self.cap()
        if "li xi" in self.ocr.normalize_vn(self.ocr.read_text(lob, roi=(15, 585, 190, 648), upscale=1.6)):
            self.tap(125, 612, label="Mở Lì xì Guild (Lối tắt sảnh)", delay=1.2)
            if not self.navigator.is_home(self.cap()):
                self._claim_lixi_modal()
                self.navigator.go_home()

        gcoords = self.ctx.bot_cfg.regions.get("guild_coords", {})
        self.tap(*self.coords.get("guild", [36, 495]), label="Mở Guild", delay=1.8)
        self.swipe(220, 400, 1100, 400, duration_ms=350, delay=0.9)

        # 1) Trung tâm huấn luyện (145, 450)
        tx, ty = gcoords.get("training_center", [145, 450])
        self.tap(tx, ty, label="Mở Trung tâm huấn luyện Guild", delay=1.1)
        im_tr = self.cap()
        if "huan luyen" in self.ocr.normalize_vn(self.ocr.read_text(im_tr, roi=(135, 61, 800, 121), upscale=1.6)):
            slot1_txt = self.ocr.normalize_vn(self.ocr.read_text(im_tr, roi=(500, 170, 625, 232), upscale=1.8))
            slot1_patch = im_tr[150:240, 240:625]
            shsv = cv2.cvtColor(slot1_patch, cv2.COLOR_BGR2HSV) if slot1_patch.size else None
            blue_px = int(np.count_nonzero((shsv[:, :, 0] >= 86) & (shsv[:, :, 0] <= 132) & (shsv[:, :, 1] >= 75) & (shsv[:, :, 2] >= 110))) if shsv is not None else 0
            if blue_px < 12 and ("dat" in slot1_txt or slot1_txt == "") and "mo khoa" not in slot1_txt and not self.guard.is_paid_button(im_tr, (521, 176, 617, 227)):
                self.tap(568, 200, label="Đặt Pocket Slot 1 miễn phí", delay=0.9)
                if "chon" in self.ocr.normalize_vn(self.ocr.read_text(self.cap(), roi=(150, 65, 520, 130), upscale=1.6)):
                    self.tap(245, 215, label="Chọn Pocket huấn luyện (Slot 1)", delay=0.5)
                    self.tap(965, 608, label="Xác nhận đặt Pocket", delay=0.9)
                    self.navigator.dismiss_popups(max_steps=2)

            self.tap(105, 385, label="Tab Tăng tốc cho đồng đội", delay=0.9)
            for _ in range(6):
                im_spd = self.cap()
                rem_sp = self.ocr.read_text(im_spd, roi=(150, 545, 420, 598), upscale=1.7)
                cur_sp, _ = self.ocr.parse_fraction(rem_sp)
                if cur_sp == 0:
                    break
                if not find_orange_buttons(im_spd, roi=(200, 590, 410, 665), min_area=400):
                    break
                if self.guard.is_paid_button(im_spd, (200, 590, 410, 665)):
                    break
                self.tap(302, 628, label="Gia tốc ngẫu nhiên cho đồng đội", delay=0.8)
                self.navigator.dismiss_popups(max_steps=2)
            self._close_modal_until_guild_map((1113, 90), "huan luyen")

        # 2) Phòng điều ước (705, 385)
        wx, wy = gcoords.get("wish_room", [705, 385])
        self.tap(wx, wy, label="Mở Phòng điều ước Guild", delay=1.1)
        im_w = self.cap()
        if any("uoc nguyen" in self.ocr.normalize_vn(self.ocr.read_text(im_w, roi=b.bbox, upscale=1.6)) for b in find_orange_buttons(im_w, roi=(770, 615, 935, 690), min_area=400)):
            for gb in find_orange_buttons(im_w, roi=(950, 175, 1185, 565), min_area=500):
                gt = self.ocr.normalize_vn(self.ocr.read_text(im_w, roi=gb.bbox, upscale=1.6))
                if ("qua tang" in gt or "tang" in gt) and not self.guard.is_paid_button(im_w, gb.bbox):
                    self.tap(gb.x, gb.y, label="Tặng mảnh Phòng điều ước", delay=0.85)
                    self.navigator.dismiss_popups(max_steps=2)
                    break
            if find_red_dots(self.cap(), roi=(180, 575, 300, 670)):
                self.tap(245, 625, label="Nhận rương Điểm nhiệt tình", delay=0.85)
                self.navigator.dismiss_popups(max_steps=2)
            self.tap(853, 651, label="Mở Ước nguyện", delay=0.95)
            if "uoc nguyen" in self.ocr.normalize_vn(self.ocr.read_text(self.cap(), roi=(160, 70, 460, 140), upscale=1.6)):
                self.tap(640, 215, label="Chọn Pocket Ước nguyện", delay=0.5)
                self.tap(982, 608, label="Xác nhận Ước nguyện", delay=0.9)
                self.navigator.dismiss_popups(max_steps=2)
                self.tap(1038, 125, delay=0.5)
            self.tap(67, 40, label="Quay lại Guild", delay=0.9)

        # 3) Đóng góp Guild (925, 360)
        dx, dy = gcoords.get("donate_hall", [925, 360])
        self.tap(dx, dy, label="Mở Đóng góp Guild", delay=1.1)
        if "dong gop" in self.ocr.normalize_vn(self.ocr.read_text(self.cap(), roi=(135, 61, 800, 121), upscale=1.6)):
            flags = self.spend_policy.get("feature_flags", {})
            if flags.get("allow_guild_mid_tier_diamond", False) and not self.state.is_done_today("guild_mid_donate"):
                self.tap(348, 605, label="Mở bảng Cống hiến Guild", delay=1.0)
                for _ in range(5):
                    self.tap(640, 507, label="Cống hiến Guild mốc Trung", delay=0.6)
                self.navigator.dismiss_popups(max_steps=2)
                self.state.mark_done_today("guild_mid_donate")
            self.claim_safe_buttons(roi=(940, 220, 1160, 640), max_clicks=6)
            self.swipe(760, 520, 760, 260, duration_ms=300, delay=0.5)
            self.claim_safe_buttons(roi=(940, 220, 1160, 640), max_clicks=4)
            self.tap(1038, 125, label="Đóng Đóng góp Guild", delay=0.8)

        # 4) Gói hàng ngày & Lì xì Guild
        px, py = gcoords.get("daily_pack", [1025, 560])
        self.tap(px, py, label="Nhận Gói hàng ngày Guild", delay=1.0)
        self.navigator.dismiss_popups(max_steps=2)

        lx, ly = gcoords.get("lixi_icon", [1205, 650])
        self.tap(lx, ly, label="Mở Lì xì Guild", delay=1.0)
        self._claim_lixi_modal()
        self.tap(67, 40, label="Quay lại Guild", delay=0.9)

        # 5) Phụ bản Guild (Boss Guild)
        self.swipe(1050, 400, 200, 400, duration_ms=400, delay=0.7)
        self.swipe(1050, 400, 200, 400, duration_ms=400, delay=0.9)
        bx, by = gcoords.get("boss_torii", [648, 300])
        self.tap(bx, by, label="Mở Phụ bản Guild (Boss Guild)", delay=1.4)
        txt_top = self.ocr.normalize_vn(self.ocr.read_text(self.cap(), roi=(80, 15, 450, 70), upscale=1.5))
        if not any(k in txt_top for k in ("guild", "phu ban", "boss")):
            self.tap(505, 330, label="Thử lại mở Phụ bản Guild", delay=1.3)

        for _ in range(4):
            img_b = self.cap()
            txt_top = self.ocr.normalize_vn(self.ocr.read_text(img_b, roi=(80, 15, 450, 70), upscale=1.5))
            if not any(k in txt_top for k in ("guild", "phu ban", "boss")):
                break
            rem_txt = self.ocr.read_text(img_b, roi=(360, 590, 575, 638), upscale=1.8)
            cur_ch, _ = self.ocr.parse_fraction(rem_txt)
            if cur_ch == 0:
                self.log.info("[GuildBoss] Đã hết lượt Phụ bản Guild (%s).", rem_txt)
                break
            btns = find_orange_buttons(img_b, roi=(240, 620, 720, 710), min_area=700)
            scored = []
            for b in btns:
                if self.guard.is_paid_button(img_b, b.bbox):
                    continue
                bt = self.ocr.normalize_vn(self.ocr.read_text(img_b, roi=b.bbox, upscale=1.8))
                if "3 lan" in bt or "lan" in bt:
                    scored.append((0, b, bt))
                elif any(k in bt for k in ("thu thach", "khieu chien", "bat dau", "quet")):
                    scored.append((1, b, bt))
            if not scored:
                break
            scored.sort(key=lambda it: it[0])
            _, chosen, ctxt = scored[0]
            self.tap(chosen.x, chosen.y, label=f"Đánh Boss Guild ({ctxt})", delay=1.6)
            img_post = self.cap()
            if self.ocr.normalize_vn(self.ocr.read_text(img_post, roi=(1060, 620, 1255, 695), upscale=1.6)) and not self.guard.is_paid_button(img_post, (1060, 615, 1255, 700)):
                post_b = find_orange_buttons(img_post, roi=(1060, 615, 1255, 705), min_area=700)
                if post_b:
                    self.tap(post_b[0].x, post_b[0].y, label="Xác nhận đội hình Boss Guild", delay=1.4)
            self.wait_and_skip_battle(max_wait_rounds=22)
            self.navigator.dismiss_popups(max_steps=2)

        rx, ry = gcoords.get("boss_reward_chest", [1215, 645])
        if any(k in self.ocr.normalize_vn(self.ocr.read_text(self.cap(), roi=(80, 15, 450, 70), upscale=1.5)) for k in ("guild", "phu ban", "boss")) or find_red_dots(self.cap(), roi=(1140, 585, 1270, 700)):
            self.tap(rx, ry, label="Mở Phần thưởng Phụ bản Guild", delay=1.0)
            self.claim_safe_buttons(roi=(350, 180, 1200, 680), max_clicks=6)
            self.navigator.dismiss_popups(max_steps=2)

        self._upgrade_guild_practice(gcoords)
        self.log.info("[Guild] Hoàn tất Huấn luyện, Điều ước, Đóng góp, Lì xì, Boss Guild & Thực tiễn.")
        self.navigator.go_home()

    def _upgrade_guild_practice(self, gcoords: dict) -> None:
        """Spend excess Guild Coins on Guild Thực tiễn prioritizing PVP ATK/DEF & Crit (Celsius #108, 0 KC)."""
        self.navigator.go_home()
        self.tap(*self.coords.get("guild", [36, 495]), label="Mở Guild (Thực tiễn)", delay=1.5)
        self.swipe(220, 400, 1100, 400, duration_ms=350, delay=0.8)
        px, py = gcoords.get("practice_hall", [380, 345])
        self.tap(int(px), int(py), label="Mở Guild Thực tiễn", delay=1.1)
        hdr = self.ocr.normalize_vn(self.ocr.read_text(self.cap(), roi=(135, 61, 800, 121), upscale=1.6))
        if "thuc tien" not in hdr and "practice" not in hdr:
            return

        priorities = ("tang s.thuong pvp", "giam s.thuong pvp", "tri lieu", "bao kich", "nguon song")
        for _ in range(3):
            img_p = self.cap()
            clicked = False
            for kw in priorities:
                for b in find_orange_buttons(img_p, roi=(220, 160, 1140, 670), min_area=500):
                    if self.guard.is_paid_button(img_p, b.bbox):
                        continue
                    around = self.ocr.normalize_vn(
                        self.ocr.read_text(img_p, roi=(max(0, b.x - 160), max(0, b.y - 90), min(1280, b.x + 160), min(720, b.y + 45)), upscale=1.5)
                    )
                    if kw in around or "nang cap" in around:
                        self.tap(b.x, b.y, label=f"Nâng Guild Thực tiễn ({kw})", delay=0.75)
                        clicked = True
                        break
                if clicked:
                    break
            if not clicked:
                break
        self._close_modal_until_guild_map((1113, 90), "thuc tien")
