from __future__ import annotations

import re
import time
from typing import Any, Dict, Optional, Tuple

import cv2
import numpy as np

from core.base_task import BaseTask
from core.vision import ROI, find_orange_buttons, find_red_dots, is_orange_btn, is_screen_dimmed
from core.watchdog import WatchdogMode


class FishingTask(BaseTask):
    """
    Stage 3 Real-Time Câu cá (0 KC):
    - Drops game speed x3 -> x1 via Celebi Bộ tăng tốc and guarantees restoring x3 in `finally:`.
    - Auto-buys +10 Gold bait (strictly Gold verified via HSV + 0 KC guard, reserve >= 5M Gold).
    - Plays the continuous catch bar minigame using persistent `sendevent` Protocol A/B
      wrapped inside `WatchdogMode.IN_BATTLE` and `try ... finally: touch_up()`.
    - Claims Cấp độ [65, 645] & Đồ giám [165, 645] red dots cleanly.
    """

    name = "fishing"

    def _fcfg(self) -> Dict[str, Any]:
        return self.ctx.bot_cfg.regions.get("fishing_coords", {})

    def _set_game_speed(self, target_x: int) -> None:
        sc = self.ctx.bot_cfg.regions.get("speed_booster_coords", {})
        ix, iy = tuple(sc.get("icon", [440, 18]))
        mx, my = tuple(sc.get("minus", [511, 359]))
        px, py = tuple(sc.get("plus", [769, 359]))
        vroi: ROI = tuple(sc.get("value_roi", [580, 325, 700, 395]))
        cx, cy = tuple(sc.get("close_x", [1031, 249]))

        self.navigator.dismiss_popups(max_steps=2)
        self.tap(int(ix), int(iy), label=f"Mở Bộ tăng tốc (mục tiêu x{target_x})", delay=0.85, fast=True)
        for _ in range(5):
            txt = self.ocr.normalize_vn(self.ocr.read_text(self.cap(), roi=vroi, upscale=2.0))
            m = re.search(r"x\s*(\d)", txt)
            if not m:
                self.log.warning("[Fishing] Không đọc được tốc độ Bộ tăng tốc (txt=%r).", txt)
                break
            cur_x = int(m.group(1))
            if cur_x == target_x:
                self.log.info("[Fishing] Bộ tăng tốc đang ở x%d.", cur_x)
                break
            if cur_x > target_x:
                self.tap(int(mx), int(my), label=f"Giảm tốc x{cur_x}->x{cur_x - 1}", delay=0.35, fast=True)
            else:
                self.tap(int(px), int(py), label=f"Tăng tốc x{cur_x}->x{cur_x + 1}", delay=0.35, fast=True)
        self.tap(int(cx), int(cy), label="Đóng Bộ tăng tốc", delay=0.6, fast=True)

    def _read_bait_count(self, img: np.ndarray) -> Optional[int]:
        broi: ROI = tuple(self._fcfg().get("bait_count_roi", [605, 640, 678, 694]))
        txt = self.ocr.read_text(img, roi=broi, upscale=2.4)
        val = self.ocr.parse_compact_number(txt)
        return int(val) if val is not None else None

    def _buy_gold_bait(self, need_count: int) -> bool:
        gcfg = self.spend_policy.get("gold_policy", {})
        if not bool(gcfg.get("buy_fishing_bait", True)):
            return False
        cur_gold = self.ocr.read_top_resources(self.cap(), rois=self.rois).get("gold")
        if isinstance(cur_gold, (int, float)) and float(cur_gold) < 5_000_000:
            self.log.info("[Fishing] Vàng (%.2fM) < 5M -> không mua mồi Vàng.", float(cur_gold) / 1_000_000)
            return False

        fcfg = self._fcfg()
        bag_xy = tuple(fcfg.get("bait_bag_btn", [632, 645]))
        close_bag = tuple(fcfg.get("bait_close_bag", [1115, 118]))
        plus_10 = tuple(fcfg.get("bait_plus_10", [800, 382]))
        confirm_buy = tuple(fcfg.get("bait_confirm_buy", [639, 474]))

        self.tap(int(bag_xy[0]), int(bag_xy[1]), label="Mở Mồi câu", delay=1.0)
        im_bag = self.cap()
        mua_btn = None
        for b in find_orange_buttons(im_bag, roi=(680, 540, 1180, 660), min_area=600):
            t = self.ocr.normalize_vn(self.ocr.read_text(im_bag, roi=b.bbox, upscale=1.8))
            if "mua" in t:
                mua_btn = b
                break
        if mua_btn is None:
            self.tap(int(close_bag[0]), int(close_bag[1]), delay=0.7)
            return False

        cost_roi: ROI = (720, 515, 960, 650)
        if self.guard.has_paid_marker(im_bag, cost_roi, check_ocr=False, check_blue_hsv=False) or self.guard.has_diamond_or_fxu_only(
            self.ocr.read_text(im_bag, roi=cost_roi, upscale=1.7)
        ):
            self.log.warning("[SAFETY][Fishing] Phát hiện dấu hiệu KC ở nút Mua mồi -> hủy!")
            self.tap(int(close_bag[0]), int(close_bag[1]), delay=0.7)
            return False

        patch = im_bag[cost_roi[1]:cost_roi[3], cost_roi[0]:cost_roi[2]]
        hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
        blue_px = int(np.count_nonzero((hsv[:, :, 0] >= 86) & (hsv[:, :, 0] <= 132) & (hsv[:, :, 1] >= 75) & (hsv[:, :, 2] >= 110)))
        gold_px = int(np.count_nonzero((hsv[:, :, 0] >= 20) & (hsv[:, :, 0] <= 36) & (hsv[:, :, 1] >= 110) & (hsv[:, :, 2] >= 145)))
        if blue_px >= 10 or gold_px < 12:
            self.log.warning("[SAFETY][Fishing] Không xác nhận được giá xu Vàng (blue=%d, gold=%d) -> hủy!", blue_px, gold_px)
            self.tap(int(close_bag[0]), int(close_bag[1]), delay=0.7)
            return False

        self.tap(mua_btn.x, mua_btn.y, label="Mở Mua Mồi Vàng", delay=0.85)
        im_m = self.cap()
        # Inspect strictly the cost + confirm button band (exclude the blue bait icon frame above y=395)
        m_patch = im_m[405:505, 460:820]
        mhsv = cv2.cvtColor(m_patch, cv2.COLOR_BGR2HSV)
        m_blue = int(np.count_nonzero((mhsv[:, :, 0] >= 86) & (mhsv[:, :, 0] <= 132) & (mhsv[:, :, 1] >= 80) & (mhsv[:, :, 2] >= 115)))
        m_txt = self.ocr.read_text(im_m, roi=(380, 390, 900, 535), upscale=1.6)
        if (
            m_blue >= 18
            or self.guard.has_paid_marker(im_m, (460, 405, 700, 505), check_ocr=False, check_blue_hsv=False)
            or self.guard.has_diamond_or_fxu_only(m_txt)
        ):
            self.log.warning("[SAFETY][Fishing] Modal mua mồi có KC (blue=%d) -> đóng ngay!", m_blue)
            self.navigator.dismiss_popups(max_steps=2)
            self.tap(int(close_bag[0]), int(close_bag[1]), delay=0.7)
            return False

        packs_10 = 2 if need_count > 11 else 1
        for _ in range(packs_10):
            self.tap(int(plus_10[0]), int(plus_10[1]), label="+10 Mồi câu Vàng", delay=0.35, fast=True)
        self.tap(int(confirm_buy[0]), int(confirm_buy[1]), label="Xác nhận Mua Mồi Vàng (0 KC)", delay=0.95)
        self.navigator.dismiss_popups(max_steps=2)

        im_after = self.cap()
        for b in find_orange_buttons(im_after, roi=(940, 540, 1160, 660), min_area=600):
            bt = self.ocr.normalize_vn(self.ocr.read_text(im_after, roi=b.bbox, upscale=1.8))
            if "su dung" in bt or "dung" in bt:
                self.tap(b.x, b.y, label="Trang bị Mồi câu Vàng", delay=0.6)
                break
        self.tap(int(close_bag[0]), int(close_bag[1]), label="Đóng Câu cá Túi", delay=0.75)
        return True

    @staticmethod
    def detect_fishing_bar(
        img: np.ndarray,
        fcfg: Optional[Dict[str, Any]] = None,
    ) -> Tuple[bool, Optional[int], Optional[int], int]:
        """Detect active fishing catch bar and return `(active, fish_y, hook_y, yellow_progress_px)`."""
        cfg = fcfg or {}
        cx1, cy1, cx2, cy2 = cfg.get("bar_red_cap_roi", [650, 100, 712, 142])
        px1, py1, px2, py2 = cfg.get("bar_yellow_progress_roi", [720, 140, 736, 590])
        sx1, sy1, sx2, sy2 = cfg.get("bar_track_strip_roi", [662, 140, 701, 568])
        ex1, ey1, ex2, ey2 = cfg.get("bar_box_edge_roi", [657, 140, 661, 568])

        cap_patch = img[cy1:cy2, cx1:cx2]
        if cap_patch.size == 0:
            return False, None, None, 0
        chsv = cv2.cvtColor(cap_patch, cv2.COLOR_BGR2HSV)
        red_cap = int(
            np.count_nonzero(((chsv[:, :, 0] <= 10) | (chsv[:, :, 0] >= 170)) & (chsv[:, :, 1] >= 150) & (chsv[:, :, 2] >= 140))
        )
        prog = img[py1:py2, px1:px2]
        hp = cv2.cvtColor(prog, cv2.COLOR_BGR2HSV) if prog.size else prog
        y_cnt = int(
            np.count_nonzero((hp[:, :, 0] >= 18) & (hp[:, :, 0] <= 38) & (hp[:, :, 1] >= 140) & (hp[:, :, 2] >= 140))
        ) if prog.size else 0
        if red_cap < 80 and y_cnt < 30:
            return False, None, None, y_cnt

        strip = img[sy1:sy2, sx1:sx2]
        if strip.size == 0:
            return True, None, None, y_cnt
        b, g, r = cv2.split(strip)
        white = (b > 230) & (g > 235) & (r > 235)
        f_rows = np.where(np.sum(white, axis=1) >= 8)[0]
        fish_y = int(sy1 + np.median(f_rows)) if len(f_rows) else None

        # Primary live hook detector: left pill border of the 56px catch box (`x=657..661`)
        hook_y: Optional[int] = None
        edge_patch = img[ey1:ey2, ex1:ex2]
        if edge_patch.size > 0:
            eb, eg, er = cv2.split(edge_patch)
            e_rows = np.where(np.sum((eb > 220) & (eg > 220) & (er > 200), axis=1) >= 2)[0]
            if len(e_rows) >= 2:
                hook_y = int(ey1 + (int(e_rows.min()) + int(e_rows.max())) // 2)

        # Fallback dark-hook detector restricted to inner track columns (handles synthetic test frames)
        if hook_y is None:
            inner_x0 = max(0, 672 - sx1)
            inner_strip = strip[:, inner_x0:] if inner_x0 < strip.shape[1] else strip
            px_sum = np.sum(inner_strip.astype(int), axis=2)
            dark = (px_sum >= 15) & (px_sum < 380)
            ys_h = np.where(dark)[0]
            hook_y = int(sy1 + np.median(ys_h)) if len(ys_h) >= 12 else None
        return True, fish_y, hook_y, y_cnt

    def _play_single_cast(self, cast_idx: int) -> str:
        fcfg = self._fcfg()
        cast_x, cast_y = tuple(fcfg.get("cast_hold_btn", [1160, 565]))
        self.tap(int(cast_x), int(cast_y), label=f"Quăng cần câu #{cast_idx}", delay=0.15, fast=True)

        active_seen = False
        touch_held = False
        prev_hook_y: Optional[int] = None
        active_frames = 0
        fish_seen = 0
        hook_seen = 0
        holds = 0
        max_y_cnt = 0
        last_ocr_ts = 0.0
        t0 = time.monotonic()

        try:
            while time.monotonic() - t0 < 45.0:
                img = self.cap()
                active, fish_y, hook_y, y_cnt = self.detect_fishing_bar(img, fcfg=fcfg)
                if y_cnt > max_y_cnt:
                    max_y_cnt = y_cnt
                if active:
                    active_seen = True
                    active_frames += 1
                    if fish_y is not None:
                        fish_seen += 1
                    if hook_y is not None:
                        hook_seen += 1
                    if fish_y is not None and hook_y is not None:
                        v_hook = (hook_y - prev_hook_y) if prev_hook_y is not None else 0
                        prev_hook_y = hook_y
                        pred_y = hook_y + 0.60 * v_hook
                        if pred_y > fish_y + 4:
                            if not touch_held:
                                self.ctx.adb.touch_down(int(cast_x), int(cast_y))
                                touch_held = True
                                holds += 1
                        elif pred_y < fish_y - 4:
                            if touch_held:
                                self.ctx.adb.touch_up()
                                touch_held = False
                    elif not touch_held:
                        self.ctx.adb.touch_down(int(cast_x), int(cast_y))
                        touch_held = True
                        holds += 1
                    time.sleep(0.05)
                    continue

                if touch_held:
                    self.ctx.adb.touch_up()
                    touch_held = False

                if active_seen:
                    time.sleep(0.35)
                    img_res = self.cap()
                    pop_txt = self.ocr.normalize_vn(self.ocr.read_text(img_res, roi=(240, 80, 1040, 620), upscale=1.0))
                    if any(k in pop_txt for k in ("that bai", "tuot", "chay mat")):
                        return "failed"
                    if self.navigator.is_reward_overlay(img_res) or any(
                        k in pop_txt for k in ("chuc mung", "cau duoc", "nhan duoc", "ky luc", "cm", "kg", "nhap vung trong")
                    ):
                        self.tap(640, 645, label="Nhận cá câu được", delay=0.7, fast=True)
                        self.navigator.dismiss_popups(max_steps=2)
                        return "caught"
                    return "failed"

                now = time.monotonic()
                if (now - t0) >= 8.5:
                    return "failed"

                if is_screen_dimmed(img) or (now - last_ocr_ts) >= 1.2:
                    last_ocr_ts = now
                    # Check no-bait prompt BEFORE post_click_spend_prompt (because 'khong du' is a spend keyword)
                    mid_txt = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(300, 220, 980, 460), upscale=1.0))
                    if ("het moi" in mid_txt or "khong du" in mid_txt) and not self.guard.has_diamond_or_fxu_only(mid_txt):
                        self.navigator.dismiss_popups(max_steps=1)
                        return "no_bait"

                    # Check real spend confirmation ONLY when catch bar is NOT active (never trigger on blue ocean water!)
                    if self.guard.post_click_spend_prompt(img, self.navigator.is_reward_overlay):
                        self.navigator.dismiss_popups(max_steps=2)
                        return "paid"

                    if any(k in mid_txt for k in ("chuc mung", "cau duoc", "nhan duoc")):
                        self.tap(640, 645, label="Nhận cá câu được", delay=0.7, fast=True)
                        self.navigator.dismiss_popups(max_steps=2)
                        return "caught"
                time.sleep(0.10)
        finally:
            if touch_held:
                self.ctx.adb.touch_up()
            self.log.info(
                "[Fishing] Lượt #%d telemetry: elapsed=%.1fs active=%d fish=%d hook=%d holds=%d max_y=%d",
                cast_idx,
                time.monotonic() - t0,
                active_frames,
                fish_seen,
                hook_seen,
                holds,
                max_y_cnt,
            )
        if active_seen and max_y_cnt >= 3100:
            time.sleep(0.8)
            img_fin = self.cap()
            fin_txt = self.ocr.normalize_vn(self.ocr.read_text(img_fin, roi=(240, 80, 1040, 620), upscale=1.0))
            if self.navigator.is_reward_overlay(img_fin) or any(
                k in fin_txt for k in ("chuc mung", "cau duoc", "nhan duoc", "ky luc", "cm", "kg", "nhap vung trong")
            ):
                self.tap(640, 645, label="Nhận cá câu được", delay=0.7, fast=True)
                self.navigator.dismiss_popups(max_steps=2)
                return "caught"
        return "failed"

    def execute(self) -> None:
        if self.state.is_done_today(self.name):
            self.log.info("[Fishing] Đã hoàn thành lượt câu hôm nay -> bỏ qua.")
            return

        fcfg = self._fcfg()
        if not self.open_adventure_card(("cau ca",), "Mở Câu cá"):
            sw = fcfg.get("adventure_swipe", [1050, 400, 260, 400])
            self.swipe(int(sw[0]), int(sw[1]), int(sw[2]), int(sw[3]), duration_ms=400, delay=0.8)
            ex, ey = tuple(fcfg.get("entry", [645, 400]))
            self.tap(int(ex), int(ey), label="Mở Câu cá", delay=1.4)

        img_hub = self.cap()
        hub_roi: ROI = tuple(fcfg.get("hub_attempts_roi", [1010, 600, 1270, 645]))
        rem_txt = self.ocr.read_text(img_hub, roi=hub_roi, upscale=1.8)
        cur_c, _ = self.ocr.parse_fraction(rem_txt)
        if cur_c == 0:
            self.log.info("[Fishing] Đã hết lượt câu hôm nay (%s).", rem_txt)
            self.state.mark_done_today(self.name)
            self.navigator.go_home()
            return

        sh_x, sh_y = tuple(fcfg.get("enter_shore_btn", [1165, 655]))
        if not is_orange_btn(img_hub, int(sh_x), int(sh_y)):
            self.navigator.go_home()
            return

        self.tap(int(sh_x), int(sh_y), label="Vào Bờ biển thủy triều", delay=1.4)
        self.ctx.adb.probe_touch_device()
        self.ctx.watchdog.set_mode(WatchdogMode.IN_BATTLE)
        shore_roi: ROI = tuple(fcfg.get("shore_attempts_roi", [1050, 658, 1265, 708]))
        bought_rounds = 0

        try:
            self._set_game_speed(1)
            for cast_idx in range(1, 35):
                img = self.cap()
                rem_line = self.ocr.read_text(img, roi=shore_roi, upscale=1.8)
                rem_num = self.ocr.parse_compact_number(rem_line)
                if rem_num is not None and rem_num <= 0:
                    self.log.info("[Fishing] Còn lại 0 lượt câu -> hoàn tất.")
                    self.state.mark_done_today(self.name)
                    break

                bait_num = self._read_bait_count(img)
                self.log.info("[Fishing] Lượt #%d trạng thái: rem=%r(%s) bait=%s", cast_idx, rem_line, rem_num, bait_num)
                if bait_num is not None and bait_num <= 0:
                    need = int(rem_num) if rem_num is not None else 10
                    if bought_rounds >= 3 or not self._buy_gold_bait(need):
                        self.log.info("[Fishing] Mồi vàng còn 0 và không mua thêm được -> dừng 0 KC.")
                        break
                    bought_rounds += 1

                status = self._play_single_cast(cast_idx)
                self.log.info("[Fishing] Lượt #%d -> %s", cast_idx, status)
                if status == "paid":
                    break
                if status == "no_bait":
                    need = int(rem_num) if rem_num is not None else 10
                    if bought_rounds >= 3 or not self._buy_gold_bait(need):
                        break
                    bought_rounds += 1
                time.sleep(0.5)
        finally:
            self.ctx.adb.touch_up()
            self.ctx.adb.close_touch_shell()
            try:
                self._set_game_speed(3)
            except Exception as exc:
                self.log.warning("[Fishing] Không thể trả tốc độ x3 tự động: %s", exc)
            self.ctx.watchdog.set_mode(WatchdogMode.ACTIVE)

        lvl_xy = tuple(fcfg.get("level_btn", [65, 645]))
        dex_xy = tuple(fcfg.get("dex_btn", [165, 645]))
        for label, rx, ry in (
            ("Cấp độ câu cá", int(lvl_xy[0]), int(lvl_xy[1])),
            ("Đồ giám câu cá", int(dex_xy[0]), int(dex_xy[1])),
        ):
            if find_red_dots(self.cap(), roi=(rx - 45, ry - 45, rx + 45, ry + 45)):
                self.tap(rx, ry, label=f"Mở {label}", delay=1.0)
                self.claim_safe_buttons(roi=(240, 160, 1180, 670), max_clicks=5, use_whitelist=True)
                self.navigator.dismiss_popups(max_steps=2)

        self.navigator.go_home()
