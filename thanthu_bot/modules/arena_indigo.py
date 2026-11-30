from __future__ import annotations

import re

import numpy as np

from core.base_task import BaseTask
from core.vision import Match, find_all_templates, find_orange_buttons, find_red_dots, is_orange_btn


class ArenaIndigoTask(BaseTask):
    """
    Stage 1 PvP & Indigo League (strictly 0 KC):
    - Đại hội Indigo: free register + rewards claim
    - Đấu trường: picks weakest non-counter opponent among visible targets (v3.2),
      bounds free refreshes, supports 21h Snipe window, claims score chests.
    """

    name = "arena_indigo"
    _COUNTERS = ("miraidon", "pikachu", "raichu", "dien", "darkrai", "zamazenta", "jirachi")

    def _run_indigo(self) -> None:
        self.tap(*self.coords.get("arena", [1100, 405]), label="Mở Đấu trường Hub (Indigo)", delay=1.2)
        self.tap(640, 420, label="Mở Đại hội Indigo", delay=1.3)
        if not self.header_matches(("indigo", "dai hoi")):
            self.navigator.go_home()
            return
        img_ind = self.cap()
        for b in find_orange_buttons(img_ind, roi=(480, 615, 800, 705), min_area=700):
            bt = self.ocr.normalize_vn(self.ocr.read_text(img_ind, roi=b.bbox, upscale=1.8))
            if "dang ky" in bt and not self.guard.is_paid_button(img_ind, b.bbox):
                self.tap(b.x, b.y, label="Đăng ký Đại hội Indigo (0 KC)", delay=1.2)
                img_c = self.cap()
                if not self.guard.is_paid_button(img_c, (1060, 615, 1255, 700)):
                    c_btns = find_orange_buttons(img_c, roi=(1060, 615, 1255, 705), min_area=700)
                    if c_btns:
                        self.tap(c_btns[0].x, c_btns[0].y, label="Xác nhận đội hình Indigo", delay=1.0)
                self.navigator.dismiss_popups(max_steps=2)
                break
        self.tap(955, 645, label="Mở Phần thưởng Indigo", delay=1.0)
        self.tap(122, 345, label="Tab Phần thưởng Indigo", delay=0.75)
        claimed = self.claim_safe_buttons(roi=(350, 180, 1180, 670), max_clicks=5)
        self.log.info("[Indigo] Đã kiểm tra Đại hội Indigo (claimed=%d).", claimed)
        self.navigator.dismiss_popups(max_steps=2)
        self.tap(66, 42, delay=0.9)
        self.navigator.go_home()

    def _choose_weakest_opponent(self, img: np.ndarray, matches: list[Match]) -> tuple[Match, bool]:
        """Return (best_target_match, all_have_counters)."""
        scored = []
        for idx, m in enumerate(matches):
            card_roi = (max(0, m.x - 108), max(0, m.y - 80), min(1280, m.x + 108), max(0, m.y - 16))
            txt = self.ocr.normalize_vn(self.ocr.read_text(img, roi=card_roi, upscale=2.0))
            bm = re.search(r"(\d{4,9})", txt.replace(",", "").replace(" ", ""))
            bp = int(bm.group(1)) if bm else (10**9 - m.x)
            is_cnt = 1 if any(kw in txt for kw in self._COUNTERS) else 0
            scored.append((is_cnt, bp, -m.x, idx, m))
        scored.sort()
        all_counter = all(it[0] == 1 for it in scored)
        return scored[0][4], all_counter

    def _run_arena(self) -> None:
        is_snipe = self.flex_plan is not None and bool(self.flex_plan.arena_snipe_window)
        if self.state.is_done_today("arena_free") and not is_snipe:
            return
        self.tap(*self.coords.get("arena", [1100, 405]), label="Mở Đấu Trường", delay=1.2)
        self.tap(265, 420, label="Vào Đấu Trường", delay=1.3)
        tmpl_tt = self.templates.get("btn_thu_thach")
        completed = 0
        free_refreshes_used = 0

        import time as _t

        for _ in range(7):
            im = self.cap()
            rem_ar = ""
            ar_cur = None
            ms = []
            on_cooldown = False
            for _wait in range(4):
                bot_status = self.ocr.normalize_vn(self.ocr.read_text(im, roi=(470, 640, 1080, 695), upscale=1.8))
                if "dem nguoc" in bot_status or "lam moi ngay" in self.ocr.normalize_vn(
                    self.ocr.read_text(im, roi=(1060, 630, 1265, 698), upscale=1.8)
                ):
                    on_cooldown = True
                    break
                rem_ar = self.ocr.read_text(im, roi=(470, 640, 725, 695), upscale=1.8)
                if not rem_ar:
                    rem_ar = self.ocr.read_text(im, roi=(870, 640, 1065, 695), upscale=1.8)
                ar_cur, _ = self.ocr.parse_fraction(rem_ar)
                if ar_cur == 0:
                    break
                ms = find_all_templates(im, tmpl_tt, 0.75) if tmpl_tt is not None else []
                if not ms:
                    ms = [
                        b
                        for b in find_orange_buttons(im, roi=(40, 525, 1245, 620), min_area=650)
                        if any(kw in self.ocr.normalize_vn(self.ocr.read_text(im, roi=b.bbox, upscale=1.8)) for kw in ("thu", "thach", "khieu"))
                    ]
                if ms:
                    break
                self.navigator.dismiss_popups(max_steps=1)
                _t.sleep(1.0)
                im = self.cap()

            if on_cooldown:
                self.log.info("[Arena] Đang trong hồi chiêu Đấu Trường (%r) -> dừng an toàn 0 KC (claimed=%d).", bot_status[:45], completed)
                break
            if ar_cur == 0:
                self.log.info("[Arena] Hết lượt Đấu Trường hôm nay (%r).", rem_ar)
                self.state.mark_done_today("arena_free")
                break
            self.log.info("[Arena] Trạng thái: rem=%r(%s) targets=%d completed=%d", rem_ar, ar_cur, len(ms), completed)
            if not ms:
                break
            target, all_cnt = self._choose_weakest_opponent(im, ms)
            if all_cnt and free_refreshes_used < 2:
                rf_btns = [
                    b
                    for b in find_orange_buttons(im, roi=(1060, 625, 1265, 705), min_area=500)
                    if any(kw in self.ocr.normalize_vn(self.ocr.read_text(im, roi=b.bbox, upscale=1.8)) for kw in ("lam moi", "doi doi", "doi"))
                    and "ngay" not in self.ocr.normalize_vn(self.ocr.read_text(im, roi=b.bbox, upscale=1.8))
                    and not self.guard.is_paid_button(im, b.bbox)
                ]
                if rf_btns:
                    self.tap(rf_btns[0].x, rf_btns[0].y, label="Làm mới Đấu trường miễn phí", delay=1.0)
                    free_refreshes_used += 1
                    continue

            self.tap(target.x, target.y, label="Thử thách đối thủ yếu nhất", delay=1.3)
            img_post = self.cap()
            if self.guard.post_click_spend_prompt(img_post, self.navigator.is_reward_overlay):
                self.log.info("[Arena] Hết lượt miễn phí (hiện popup KC) -> dừng an toàn.")
                self.navigator.dismiss_popups(max_steps=2)
                self.state.mark_done_today("arena_free")
                break
            if is_orange_btn(img_post, 1156, 650) and not self.guard.is_paid_button(img_post, (1060, 615, 1255, 700)):
                self.tap(1156, 650, label="Xác nhận Thử thách Đấu Trường", delay=1.4)
            self.wait_and_skip_battle(max_wait_rounds=30)
            _t.sleep(0.9)
            completed += 1

        if completed >= 5:
            self.state.mark_done_today("arena_free")

        for rx, ry in ((855, 130), (745, 130), (960, 145), (1080, 145)):
            if find_red_dots(self.cap(), roi=(rx - 45, ry - 45, rx + 45, ry + 45)):
                self.tap(rx, ry, label=f"Mở rương Đấu Trường ({rx},{ry})", delay=0.95)
                self.claim_safe_buttons(roi=(350, 180, 1180, 670), max_clicks=5)
                self.navigator.dismiss_popups(max_steps=2)
        self.navigator.go_home()

    def _check_cross_arena_predict(self) -> None:
        """Check Gigantamax / Cross Arena Peak for free red-dot Dự đoán rewards (Celsius #109, 0 KC)."""
        self.tap(*self.coords.get("arena", [1100, 405]), label="Mở Đấu trường Hub (Kiểm tra Dự đoán)", delay=1.2)
        if find_red_dots(self.cap(), roi=(860, 160, 1220, 620)):
            self.tap(1020, 420, label="Mở Liên đấu / Đấu trường Đỉnh Cao", delay=1.3)
            if not self.navigator.is_home(self.cap()):
                self.claim_safe_buttons(roi=(200, 160, 1200, 680), max_clicks=4, use_whitelist=True)
        self.navigator.go_home()

    def execute(self) -> None:
        self._run_indigo()
        self._run_arena()
        self._check_cross_arena_predict()
