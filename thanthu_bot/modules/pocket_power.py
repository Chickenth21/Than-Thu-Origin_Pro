from __future__ import annotations

import re
from typing import Dict, List, Optional

from core.base_task import BaseTask
from core.vision import evaluate_nurture_result, find_orange_buttons, is_orange_btn


class PocketPowerTask(BaseTask):
    """
    P0 Core 5 Pocket Power Progression (strictly 0 KC, hard-skips locked Slot 3):
    - Even Held-Item Lv.31 rule across Core 5 (Wind #50b)
    - Thuộc tính Level up
    - Kỹ năng (passives/PVP prioritized, respecting Gold reserves 15M/30M)
    - Đột phá BEFORE Trang sức so shared materials aren't drained (Wind #24)
    - Bồi dưỡng Thường ONLY (saves only when green > red via `evaluate_nurture_result`)
    - Tình bạn free foods for Dragon & Rock groups
    """

    name = "pocket_power"

    @staticmethod
    def select_held_item_target(
        core_levels: Dict[int, int],
        target_lv: int = 31,
        priority_slots: Optional[List[int]] = None,
        locked_slots: Optional[List[int]] = None,
    ) -> Optional[int]:
        """Pick lowest-level Core 5 held item strictly below `target_lv`, breaking ties by `priority_slots`."""
        locked = set(locked_slots or [3])
        prio = list(priority_slots or [1, 5, 4, 2, 6])
        rank = {sid: idx for idx, sid in enumerate(prio)}
        candidates = [
            (int(lv), rank.get(int(sid), 999), int(sid))
            for sid, lv in core_levels.items()
            if int(sid) not in locked and int(lv) < int(target_lv)
        ]
        if not candidates:
            return None
        candidates.sort()
        return candidates[0][2]

    def _safe_back(self) -> None:
        bx, by = tuple(self.coords.get("back_btn", [66, 42]))
        self.tap(int(bx), int(by), label="Quay lại Pocket", delay=0.9)

    def _in_unit_detail(self) -> bool:
        hdr = self.ocr.normalize_vn(self.ocr.read_text(self.cap(), roi=(100, 15, 390, 68), upscale=1.8))
        return "nuoi" in hdr or "pocket" in hdr

    def _upgrade_level_up(self, unit_name: str) -> None:
        self.tap(1200, 158, label=f"[{unit_name}] Tab Thuộc tính", delay=0.8)
        self.tap(1035, 515, label=f"[{unit_name}] Mở Nâng nhanh cấp độ", delay=0.95)
        img_m = self.cap()
        hdr = self.ocr.normalize_vn(self.ocr.read_text(img_m, roi=(290, 120, 660, 185), upscale=1.8))
        if "nang nhanh" not in hdr and not is_orange_btn(img_m, 798, 496):
            return
        self.swipe(565, 411, 910, 412, duration_ms=300, delay=0.35)
        self.tap(943, 412, delay=0.45, fast=True)
        img_r = self.cap()
        if is_orange_btn(img_r, 798, 496) and not self.guard.has_paid_marker(img_r, (280, 120, 995, 540), check_ocr=True):
            self.tap(798, 496, label=f"[{unit_name}] Xác nhận Nâng nhanh cấp độ", delay=0.95)
        if is_orange_btn(self.cap(), 798, 496):
            self.tap(954, 152, delay=0.6, fast=True)
        self.navigator.dismiss_popups(max_steps=2)

    def _activate_and_breakthrough(self, unit_name: str) -> bool:
        self.tap(1200, 290, label=f"[{unit_name}] Tab Đột phá", delay=0.85)
        tier_before = self.ocr.normalize_vn(self.ocr.read_text(self.cap(), roi=(640, 535, 815, 580), upscale=2.0))
        self.tap(741, 662, label=f"[{unit_name}] Kích hoạt toàn bộ", delay=1.05)
        img_kh = self.cap()
        if is_orange_btn(img_kh, 797, 502):
            hdr = self.ocr.normalize_vn(self.ocr.read_text(img_kh, roi=(290, 120, 680, 185), upscale=1.8))
            if ("nang nhanh" in hdr or "dot pha" in hdr) and not self.guard.has_paid_marker(img_kh, (280, 120, 995, 540), check_ocr=True):
                self.tap(797, 502, label=f"[{unit_name}] Xác nhận Nâng nhanh Đột phá", delay=1.3)
                self.navigator.dismiss_popups(max_steps=3)
            else:
                self.tap(954, 152, delay=0.6, fast=True)

        img_after_kh = self.cap()
        if is_orange_btn(img_after_kh, 797, 502):
            self.tap(954, 152, delay=0.6, fast=True)
            img_after_kh = self.cap()
        tier_mid = self.ocr.normalize_vn(self.ocr.read_text(img_after_kh, roi=(640, 535, 815, 580), upscale=2.0))
        if tier_mid == tier_before and is_orange_btn(img_after_kh, 1001, 663) and not self.guard.is_paid_button(img_after_kh, (880, 610, 1140, 700)):
            self.tap(1001, 663, label=f"[{unit_name}] Đột phá", delay=1.3)
            self.navigator.dismiss_popups(max_steps=3)
            self.tap(640, 650, delay=0.6, fast=True)

        tier_after = self.ocr.normalize_vn(self.ocr.read_text(self.cap(), roi=(640, 535, 815, 580), upscale=2.0))
        return bool(tier_before and tier_after and tier_after != tier_before)

    def _upgrade_skills(self, unit_name: str, allow_active: bool = True) -> None:
        self.tap(1200, 420, label=f"[{unit_name}] Tab Kỹ năng", delay=0.85)
        img0 = self.cap()
        if not is_orange_btn(img0, 958, 175):
            txt_cb = self.ocr.normalize_vn(self.ocr.read_text(img0, roi=(940, 155, 1085, 198), upscale=1.8))
            if "nang cap" in txt_cb:
                self.tap(958, 175, label=f"[{unit_name}] Bật Nâng cấp nhanh", delay=0.45)

        phases = (("bottom", "down"),) if not allow_active else (("bottom", "down"), ("top", "up"))
        for phase, scroll_dir in phases:
            if scroll_dir == "down":
                self.swipe(900, 560, 900, 220, duration_ms=350, delay=0.7)
            else:
                self.swipe(900, 220, 900, 560, duration_ms=350, delay=0.7)
            for _ in range(4):
                img = self.cap()
                btns = sorted(find_orange_buttons(img, roi=(1000, 210, 1125, 685), min_area=300), key=lambda b: b.y, reverse=True)
                did = False
                for b in btns:
                    if not self.guard.is_paid_button(img, b.bbox):
                        self.tap(b.x, b.y, label=f"[{unit_name}] Nâng kỹ năng ({phase}) y={b.y}", delay=0.4)
                        did = True
                if not did:
                    break

    def _upgrade_nurture(self, unit_name: str, max_batches: int = 8) -> None:
        self.tap(1200, 485, label=f"[{unit_name}] Tab Bồi dưỡng", delay=0.9)
        for _ in range(max_batches):
            img = self.cap()
            # Check ONLY the exact cost strips above Bồi dưỡng 1x/10x buttons for KC templates/text (ignore blue UI decor)
            for cost_roi in ((685, 595, 800, 642), (940, 595, 1055, 642)):
                has_tmpl = self.guard.has_paid_marker(img, cost_roi, check_ocr=False, check_blue_hsv=False)
                cost_txt = self.ocr.read_text(img, roi=cost_roi, upscale=1.8)
                if has_tmpl or self.guard.has_diamond_or_fxu_only(cost_txt):
                    self.log.warning("[%s] Phát hiện KC ở dải giá Bồi dưỡng -> dừng ngay!", unit_name)
                    return

            if is_orange_btn(img, 870, 650) and not is_orange_btn(img, 741, 663) and not is_orange_btn(img, 1001, 663):
                self.tap(870, 650, label=f"[{unit_name}] Thăng cấp Bồi dưỡng", delay=1.0)
                self.navigator.dismiss_popups(max_steps=2)
                continue

            btn_r_pre = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(920, 635, 1085, 692), upscale=2.0))
            if "luu" in btn_r_pre and "boi" not in btn_r_pre:
                huy_pre = is_orange_btn(img, 741, 663)
                if (not huy_pre) or evaluate_nurture_result(img):
                    self.tap(1001, 663, label=f"[{unit_name}] Lưu Bồi dưỡng", delay=0.8)
                else:
                    self.tap(741, 663, label=f"[{unit_name}] Hủy Bồi dưỡng", delay=0.8)
                continue

            coins = self.ocr.parse_compact_number(self.ocr.read_text(img, roi=(970, 112, 1075, 154), upscale=3.0))
            if coins is not None and coins < 6:
                return

            tried_modes = (1001, 741) if (coins is None or coins >= 60) else (741,)
            img_r = img
            rolled = False
            for roll_x in tried_modes:
                mode_lbl = "10 lần" if roll_x == 1001 else "1 lần"
                self.tap(roll_x, 663, label=f"[{unit_name}] Bồi dưỡng Thường {mode_lbl}", delay=1.0)
                img_r = self.cap()
                if self.guard.post_click_spend_prompt(img_r, self.navigator.is_reward_overlay):
                    self.tap(808, 190, delay=0.6)
                    return
                btn_r_post = self.ocr.normalize_vn(self.ocr.read_text(img_r, roi=(920, 635, 1085, 692), upscale=2.0))
                if "luu" in btn_r_post and "boi" not in btn_r_post:
                    rolled = True
                    break
            if not rolled or not is_orange_btn(img_r, 1001, 663):
                return

            if (not is_orange_btn(img_r, 741, 663)) or evaluate_nurture_result(img_r):
                self.tap(1001, 663, label=f"[{unit_name}] Lưu Bồi dưỡng", delay=0.8)
            else:
                self.tap(741, 663, label=f"[{unit_name}] Hủy Bồi dưỡng", delay=0.8)

    def _feed_held_crystals(self, label_name: str) -> bool:
        img = self.cap()
        _, b_tot = self.ocr.parse_fraction(self.ocr.read_text(img, roi=(525, 180, 602, 218), upscale=2.2))
        _, p_tot = self.ocr.parse_fraction(self.ocr.read_text(img, roi=(615, 180, 692, 218), upscale=2.2))
        used = False
        if (b_tot or 0) > 0:
            self.tap(560, 168, delay=0.5)
            self.swipe(600, 570, 810, 570, duration_ms=300, delay=0.4)
            used = True
        if (p_tot or 0) > 0:
            self.tap(648, 168, delay=0.5)
            self.swipe(600, 570, 810, 570, duration_ms=300, delay=0.4)
            used = True
        if used and not self.guard.has_paid_marker(self.cap(), (650, 580, 1060, 695), check_ocr=True):
            self.tap(871, 664, label=f"[{label_name}] Dùng tinh thể XP Bảo vật", delay=0.9)
            self.tap(640, 660, delay=0.7, fast=True)
            return True
        return False

    def _upgrade_held_xp_even_core5(self, target_lv: int, priority: List[int], locked: List[int]) -> None:
        core_item_slots = {
            1: ((95, 215), (42, 210, 148, 265)),
            2: ((205, 215), (152, 210, 258, 265)),
            5: ((425, 215), (372, 210, 478, 265)),
            4: ((535, 215), (482, 210, 588, 265)),
            6: ((95, 328), (42, 323, 148, 378)),
        }
        self.tap(175, 210, label="[Bảo vật Đều] Mở Kyurem", delay=1.2)
        self.tap(250, 515, label="[Bảo vật Đều] Mở màn Bảo vật", delay=1.0)
        img = self.cap()
        if is_orange_btn(img, 981, 644):
            core_levels: Dict[int, int] = {}
            for sid, (_, lv_roi) in core_item_slots.items():
                if sid in locked:
                    continue
                raw = self.ocr.read_text(img, roi=lv_roi, upscale=2.4)
                m = re.search(r"(\d{1,3})", raw or "")
                if m:
                    core_levels[sid] = int(m.group(1))
            chosen = self.select_held_item_target(core_levels, target_lv=target_lv, priority_slots=priority, locked_slots=locked)
            if chosen is not None and chosen in core_item_slots:
                ix, iy = core_item_slots[chosen][0]
                self.log.info("[Bảo vật Đều Lv.%d] %s -> chọn Slot %d.", target_lv, core_levels, chosen)
                self.tap(ix, iy, delay=0.55)
                if is_orange_btn(self.cap(), 981, 644):
                    self.tap(981, 644, label=f"[Bảo vật Slot {chosen}] Nâng cấp", delay=0.9)
                    self._feed_held_crystals(f"Core5 Slot {chosen}")

        for _ in range(4):
            if self._in_unit_detail():
                self._safe_back()
                break
            hdr = self.ocr.normalize_vn(self.ocr.read_text(self.cap(), roi=(100, 15, 390, 68), upscale=1.8))
            if "tui" in hdr or "pocket" in hdr:
                break
            self._safe_back()

    def _upgrade_ornaments(self, unit_name: str, allow_breakthrough_orn: bool) -> None:
        self.tap(555, 515, label=f"[{unit_name}] Mở Đồ trang sức", delay=1.0)
        for ox in (715, 815, 915, 1020):
            self.tap(ox, 175, delay=0.35)
            for _ in range(3):
                img = self.cap()
                if not is_orange_btn(img, 872, 663) or self.guard.has_paid_marker(img, (720, 580, 1020, 695), check_ocr=True):
                    break
                btxt = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(770, 632, 975, 695), upscale=1.8))
                if "dot pha" in btxt and not allow_breakthrough_orn:
                    break
                self.tap(872, 663, label=f"[{unit_name}] {btxt or 'Nâng trang sức'}", delay=0.6)
                if "dot pha" in btxt:
                    self.navigator.dismiss_popups(max_steps=1)
        self._safe_back()

    def _upgrade_friendship_batch(self) -> None:
        for group_name, ux, uy, slots_y in (
            ("Dragon", 175, 210, (165, 375, 480)),
            ("Rock", 375, 210, (165, 375)),
        ):
            self.tap(ux, uy, delay=1.2)
            self.tap(330, 650, label=f"Tình bạn nhóm {group_name}", delay=1.0)
            for sy in slots_y:
                self.tap(92, sy, delay=0.45)
                for fx in (735, 825, 915):
                    cnt_txt = self.ocr.read_text(self.cap(), roi=(fx - 38, 560, fx + 45, 610), upscale=2.0)
                    cnt = self.ocr.parse_compact_number(cnt_txt)
                    if cnt is not None and cnt > 0 and not self.guard.has_paid_marker(self.cap(), (680, 620, 1260, 710), check_ocr=True):
                        self.tap(fx, 570, delay=0.3)
                        for _ in range(min(8, int(cnt))):
                            self.tap(768, 668, delay=0.25, fast=True)
            self._safe_back()
            self._safe_back()

    def execute(self) -> None:
        gpol = self.spend_policy.get("gold_policy", {})
        min_gold = float(gpol.get("min_reserve_million", 15.0)) * 1_000_000
        active_gold = float(gpol.get("active_skill_reserve_million", 30.0)) * 1_000_000
        even_held_lv = int(gpol.get("even_held_item_target_lv", 31))
        max_nurture = int(gpol.get("max_nurture_rolls_per_unit", 8))

        cur_gold = self.ocr.read_top_resources(self.cap(), rois=self.rois).get("gold")
        allow_skills = cur_gold is None or float(cur_gold) >= min_gold
        allow_active = cur_gold is None or float(cur_gold) >= active_gold

        tcfg = self.ctx.bot_cfg.regions.get("team_policy", {})
        locked = [int(x) for x in tcfg.get("locked_slots", [3])]
        priority = [int(x) for x in tcfg.get("carry_priority_slots", [1, 5, 4, 2, 6]) if int(x) not in locked]

        self.tap(*self.coords.get("pocket", [1028, 665]), label="Mở Túi Pocket", delay=1.5)
        self._upgrade_held_xp_even_core5(even_held_lv, priority=priority, locked=locked)

        pocket_grid = {1: (175, 210), 2: (375, 210), 4: (765, 210), 5: (960, 210), 6: (175, 495)}
        for sid in priority:
            if sid in locked or sid not in pocket_grid:
                continue
            ux, uy = pocket_grid[sid]
            name = f"Slot {sid}"
            self.tap(ux, uy, label=f"Mở {name}", delay=1.2)
            self._upgrade_level_up(name)
            if allow_skills:
                self._upgrade_skills(name, allow_active=allow_active)
            self._activate_and_breakthrough(name)
            if allow_skills:
                tier_now = self.ocr.normalize_vn(self.ocr.read_text(self.cap(), roi=(640, 535, 815, 580), upscale=2.0))
                allow_bt_orn = any(t in tier_now for t in ("+4", "+5", "+6"))
                self._upgrade_ornaments(name, allow_breakthrough_orn=allow_bt_orn)
            self._upgrade_nurture(name, max_batches=max_nurture)
            self._safe_back()

        self._upgrade_friendship_batch()
        self.navigator.go_home()
