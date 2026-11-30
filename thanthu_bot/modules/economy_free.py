from __future__ import annotations

import time

import cv2
import numpy as np

from core.base_task import BaseTask
from core.vision import find_red_dots, find_template, is_orange_btn


class EconomyFreeTask(BaseTask):
    """
    Stage 1 Zero-KC Economy & Free Draws:
    - Tụ bảo 1x Miễn phí ONLY
    - Rút thẻ: Kim cương free single + milestone chests, Vàng free + 10x Gold batches (within reserve), Sức phẩm free single
    - Cửa hàng Vàng (strict 4-check Gold allowlist: orange + 0 blue KC + gold HSV + OCR price >= 5000)
    """

    name = "economy_free"

    def _claim_tubao_free(self) -> None:
        if self.state.is_done_today("tubao_free"):
            return
        self.tap(*self.coords.get("gold_plus", [858, 35]), label="Mở Tụ bảo", delay=1.2)
        img = self.cap()
        if not self.guard.is_paid_button(img, (680, 560, 860, 640)):
            self.tap(772, 600, label="Tụ bảo Miễn phí 1x", delay=1.0)
            self.navigator.dismiss_popups(max_steps=2)
        self.state.mark_done_today("tubao_free")
        self.navigator.go_home()

    def _confirm_gacha(self) -> bool:
        tmpl_gx = self.templates.get("btn_gacha_xac_nhan")
        for _ in range(6):
            img = self.cap()
            if tmpl_gx is not None:
                mg = find_template(img, tmpl_gx, 0.74)
                if mg is not None:
                    self.tap(mg.x, mg.y, label="Xác nhận Rút thẻ", delay=0.9)
                    return True
            if self.ocr.normalize_vn(self.ocr.read_text(img, roi=(760, 600, 980, 685), upscale=1.6)) == "xac nhan":
                self.tap(865, 650, label="Xác nhận Rút thẻ (OCR)", delay=0.9)
                return True
            time.sleep(0.45)
        return False

    def _run_free_single_in_tab(self, tab_label: str, max_draws: int = 5) -> int:
        cnt = 0
        for _ in range(max_draws):
            img = self.cap()
            if self.guard.is_paid_button(img, (760, 615, 965, 685)):
                break
            btn_txt = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(750, 545, 970, 685), upscale=1.8))
            if "mien phi" not in btn_txt:
                break
            self.tap(870, 650, label=f"[{tab_label}] Rút 1 lần Miễn phí", delay=2.4)
            self._confirm_gacha()
            cnt += 1
        return cnt

    def _run_gacha_free(self) -> None:
        self.tap(*self.coords.get("gacha", [602, 665]), label="Mở Rút thẻ", delay=1.4)

        self.tap(115, 130, label="Tab Rút thẻ Kim Cương", delay=0.8)
        self._run_free_single_in_tab("Kim Cương", max_draws=2)
        for cy in (560, 440, 320):
            if find_red_dots(self.cap(), roi=(1110, cy - 45, 1245, cy + 45)):
                self.tap(1170, cy, label=f"Nhận rương mốc Rút thẻ y={cy}", delay=0.7)
                self.navigator.dismiss_popups(max_steps=2)

        self.tap(115, 225, label="Tab Rút thẻ Vàng", delay=1.0)
        gold_draws = self._run_free_single_in_tab("Vàng", max_draws=6)

        cur_gold = self.ocr.read_top_resources(self.cap(), rois=self.rois).get("gold")
        g_res_m = float(self.spend_policy.get("gold_policy", {}).get("gacha_reserve_million", 20.0))
        in_cooldown = self.flex_plan is not None and bool(self.flex_plan.in_reset_cooldown)
        if not self.state.is_done_today("gold_gacha_full") and not in_cooldown:
            if cur_gold is None or float(cur_gold) >= g_res_m * 1_000_000:
                tmpl_x = self.templates.get("btn_modal_cancel_x")
                for i in range(10):
                    img = self.cap()
                    if self.guard.is_paid_button(img, (980, 600, 1225, 685)):
                        break
                    cnt_txt = self.ocr.read_text(img, roi=(940, 110, 1140, 148), upscale=1.8)
                    cur_d, max_d = self.ocr.parse_fraction(cnt_txt)
                    if cur_d is not None and max_d is not None and cur_d >= max_d:
                        self.state.mark_done_today("gold_gacha_full")
                        break
                    self.tap(1105, 640, label=f"Rút Vàng 10 lần #{i + 1}", delay=2.3)
                    gold_draws += 10
                    if not self._confirm_gacha():
                        rimg = self.cap()
                        mx = find_template(rimg, tmpl_x, 0.74) if tmpl_x is not None else None
                        if mx is not None:
                            self.tap(mx.x, mx.y, delay=0.7)
                        self.state.mark_done_today("gold_gacha_full")
                        break

        if gold_draws < 3 and not self.state.is_done_today("daily_gacha_3x") and not in_cooldown:
            if cur_gold is None or float(cur_gold) >= 5_000_000:
                for _ in range(3 - gold_draws):
                    if self.guard.is_paid_button(self.cap(), (760, 615, 965, 685)):
                        break
                    self.tap(870, 650, label="Rút Vàng 1 lần nhiệm vụ 3/3", delay=2.3)
                    if not self._confirm_gacha():
                        break
                    gold_draws += 1
                if gold_draws >= 3:
                    self.state.mark_done_today("daily_gacha_3x")

        if find_red_dots(self.cap(), roi=(35, 395, 210, 475)):
            self.tap(115, 435, label="Tab Sức phẩm", delay=1.0)
            self._run_free_single_in_tab("Sức phẩm", max_draws=2)

        self.navigator.go_home()

    def _is_verified_gold_slot(self, img: np.ndarray, bx: int, by: int) -> bool:
        if not is_orange_btn(img, bx, by):
            return False
        if self.guard.is_paid_button(img, (bx - 90, by - 25, bx + 90, by + 25)):
            return False
        pill = img[max(0, by - 26):min(720, by + 26), max(0, bx - 95):min(1280, bx + 95)]
        if pill.size == 0:
            return False
        hsv = cv2.cvtColor(pill, cv2.COLOR_BGR2HSV)
        blue_px = int(np.count_nonzero((hsv[:, :, 0] >= 86) & (hsv[:, :, 0] <= 132) & (hsv[:, :, 1] >= 75) & (hsv[:, :, 2] >= 110)))
        gold_px = int(np.count_nonzero((hsv[:, :, 0] >= 20) & (hsv[:, :, 0] <= 36) & (hsv[:, :, 1] >= 110) & (hsv[:, :, 2] >= 145)))
        if blue_px >= 12 or gold_px < 15:
            return False
        price = self.ocr.parse_compact_number(self.ocr.read_text(img, roi=(bx - 75, by - 24, bx + 95, by + 24), upscale=2.2))
        return price is not None and price >= 5000

    def _run_shop_gold(self) -> None:
        min_gold = float(self.spend_policy.get("gold_policy", {}).get("min_reserve_million", 15.0)) * 1_000_000
        cur_gold = self.ocr.read_top_resources(self.cap(), rois=self.rois).get("gold")
        if cur_gold is not None and float(cur_gold) < min_gold * 0.5:
            return

        self.tap(*self.coords.get("shop", [520, 665]), label="Mở Cửa hàng (chỉ Vàng)", delay=1.4)
        shop_slots = (
            (377, 317), (612, 317), (847, 317), (1082, 317),
            (377, 608), (612, 608), (847, 608), (1082, 608),
        )
        for bx, by in shop_slots:
            img_s = self.cap()
            if not self._is_verified_gold_slot(img_s, bx, by):
                continue
            self.tap(bx, by, delay=0.9)
            img_m = self.cap()
            strip = img_m[360:520, 440:840]
            mhsv = cv2.cvtColor(strip, cv2.COLOR_BGR2HSV)
            modal_blue = int(np.count_nonzero((mhsv[:, :, 0] >= 86) & (mhsv[:, :, 0] <= 132) & (mhsv[:, :, 1] >= 80) & (mhsv[:, :, 2] >= 115)))
            modal_txt = self.ocr.read_text(img_m, roi=(420, 260, 860, 540), upscale=1.6)
            has_kc_tmpl = self.guard.has_paid_marker(img_m, (440, 360, 840, 520), check_ocr=False, check_blue_hsv=False)
            if modal_blue < 18 and not has_kc_tmpl and not self.guard.has_diamond_or_fxu_only(modal_txt):
                self.tap(640, 480, label=f"Mua vật phẩm Vàng ({bx},{by})", delay=0.9)
                self.navigator.dismiss_popups(max_steps=2)
            else:
                self.log.warning("[SAFETY][ShopGold] Chặn mua modal (%d,%d) blue_px=%d tmpl=%s!", bx, by, modal_blue, has_kc_tmpl)
                self.tap(808, 190, delay=0.6)
        self.navigator.go_home()

    def execute(self) -> None:
        self._claim_tubao_free()
        self._run_gacha_free()
        self._run_shop_gold()
