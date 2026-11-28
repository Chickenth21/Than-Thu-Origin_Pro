from __future__ import annotations

import time
from typing import Any, Dict

from core.base_task import BaseTask
from core.vision import ROI, find_orange_buttons, find_template
from core.watchdog import WatchdogMode


class AdventureRoadTask(BaseTask):
    """
    Stage 2 Con đường mạo hiểm (0 KC):
    - Phase A: fight forward stage-by-stage through road_stages until blocked or Defeat.
    - Phase B: sweep cleared stars, then claim free 1/1 daily Reset (guarding 0 KC) and Quét tất cả.
    """

    name = "adventure_road"

    def _road_cfg(self) -> Dict[str, Any]:
        return self.ctx.bot_cfg.regions.get("adventure_road_coords", {})

    def _run_road_battle(self, max_wait_rounds: int = 18) -> bool:
        """Wait/skip battle under Watchdog IN_BATTLE and return True on Victory, False on Defeat."""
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
                        self.tap(mb.x, mb.y, label="Bỏ qua trận Con đường", delay=1.2, fast=True)
                        break
                if tmpl_tv is not None:
                    mt = find_template(img, tmpl_tv, 0.75, roi=(420, 520, 860, 700))
                    if mt is not None:
                        res = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(280, 60, 1000, 480), upscale=1.5))
                        won = "that bai" not in res and "choi lai" not in res
                        self.tap(mt.x, mt.y, label="Trở về kết quả trận Con đường", delay=0.9, fast=True)
                        return won
                time.sleep(0.8)

            won_final = True
            for _ in range(6):
                eimg = self.cap()
                if self.header_matches(("con duong", "mao hiem", "hiem", "unlimite")):
                    return won_final
                res = self.ocr.normalize_vn(self.ocr.read_text(eimg, roi=(280, 60, 1000, 480), upscale=1.5))
                if "that bai" in res or "choi lai" in res:
                    won_final = False
                if tmpl_tv is not None:
                    mt = find_template(eimg, tmpl_tv, 0.75, roi=(420, 520, 860, 700))
                    if mt is not None:
                        self.tap(mt.x, mt.y, label="Trở về Con đường", delay=0.9, fast=True)
                        return won_final
                if self.navigator.is_reward_overlay(eimg):
                    self.tap(640, 685, label="Đóng màn thưởng trận Con đường", delay=0.7, fast=True)
                else:
                    self.tap(640, 685, delay=0.7, fast=True)
            return won_final
        finally:
            self.ctx.watchdog.set_mode(WatchdogMode.ACTIVE)

    def execute(self) -> None:
        if self.state.is_done_today(self.name):
            self.log.info("[AdventureRoad] Đã hoàn tất Con đường mạo hiểm hôm nay -> bỏ qua.")
            return

        rcfg = self._road_cfg()
        adv_xy = tuple(self.coords.get("adventure", [1100, 468]))
        self.tap(*adv_xy, label="Mở Phiêu Lưu (Con đường mạo hiểm)", delay=1.3)
        if not self.header_matches(("phieu luu", "adventure")):
            self.navigator.go_home()
            self.tap(*adv_xy, label="Mở lại Phiêu Lưu", delay=1.3)
            if not self.header_matches(("phieu luu", "adventure")):
                return

        entry_xy = tuple(rcfg.get("entry", [590, 400]))
        self.tap(entry_xy[0], entry_xy[1], label="Mở Con đường mạo hiểm", delay=1.3)
        if not self.header_matches(("con duong", "mao hiem", "hiem", "unlimite")):
            self.log.warning("[AdventureRoad] Không vào đúng màn Con đường mạo hiểm -> thoát an toàn.")
            self.navigator.go_home()
            return

        stages = [tuple(pt) for pt in self.ctx.bot_cfg.regions.get("road_stages", [[126, 260], [359, 465], [667, 465], [900, 260], [1134, 465]])]
        close_x = tuple(rcfg.get("modal_close_x", [955, 112]))
        close_outer = tuple(rcfg.get("modal_close_outer", [1150, 120]))
        chal_roi: ROI = tuple(rcfg.get("challenge_btn_roi", [560, 460, 1120, 680]))
        start_roi: ROI = tuple(rcfg.get("start_battle_roi", [1020, 600, 1265, 705]))
        sweep_roi: ROI = tuple(rcfg.get("sweep_all_roi", [1060, 615, 1270, 705]))
        reset_btn = tuple(rcfg.get("reset_btn", [995, 661]))
        reset_roi: ROI = tuple(rcfg.get("reset_status_roi", [890, 625, 1085, 695]))
        back_xy = tuple(self.coords.get("back_btn", [66, 42]))

        # Phase A: Fight forward stage-by-stage until blocked or Defeat
        start_idx = 0
        for fight_no in range(25):
            if self.navigator.is_home(self.cap()):
                break
            chosen_btn = None
            for offset in range(len(stages)):
                idx = (start_idx + offset) % len(stages)
                sx, sy = stages[idx]
                self.tap(sx, sy, label=f"Kiểm tra Màn {idx + 1} Con đường", delay=0.9)
                im_st = self.cap()
                for cb in find_orange_buttons(im_st, roi=chal_roi, min_area=600):
                    cbt = self.ocr.normalize_vn(self.ocr.read_text(im_st, roi=cb.bbox, upscale=1.8))
                    if any(k in cbt for k in ("thach dau", "thu thach", "chien")) and not self.guard.is_paid_button(im_st, cb.bbox):
                        chosen_btn = cb
                        start_idx = idx
                        break
                if chosen_btn is not None:
                    break
                self.tap(close_x[0], close_x[1], delay=0.4, fast=True)
                if not find_orange_buttons(self.cap(), roi=sweep_roi, min_area=500):
                    self.tap(close_outer[0], close_outer[1], delay=0.45, fast=True)

            if chosen_btn is None:
                self.log.info("[AdventureRoad] Không còn màn nào khiêu chiến được (fight=%d).", fight_no)
                break

            self.tap(chosen_btn.x, chosen_btn.y, label="Thách đấu Con đường mạo hiểm", delay=1.35)
            im_f = self.cap()
            if not self.guard.has_paid_marker(im_f, start_roi, check_ocr=True):
                for fb in find_orange_buttons(im_f, roi=start_roi, min_area=600):
                    ft = self.ocr.normalize_vn(self.ocr.read_text(im_f, roi=fb.bbox, upscale=1.7))
                    if any(k in ft for k in ("chien", "bat dau", "xuat", "thu thach")) and not self.guard.is_paid_button(im_f, fb.bbox):
                        self.tap(fb.x, fb.y, label="Bắt đầu trận Con đường", delay=1.3)
                        break

            won = self._run_road_battle(max_wait_rounds=18)
            if not won:
                self.log.info("[AdventureRoad] Gặp Thất bại -> dừng đánh tiến, chuyển sang Đặt lại 1/1 / Quét tất cả.")
                break

        # Phase B: Sweep cleared stages, then claim free 1/1 daily Reset -> Quét tất cả
        swept_road = False
        tmpl_confirm = self.templates.get("btn_modal_confirm_check")
        for _ in range(2):
            im_r = self.cap()
            did_sweep = False
            for b in find_orange_buttons(im_r, roi=sweep_roi, min_area=700):
                bt = self.ocr.normalize_vn(self.ocr.read_text(im_r, roi=b.bbox, upscale=1.8))
                if "quet" in bt and not self.guard.is_paid_button(im_r, b.bbox):
                    self.tap(b.x, b.y, label="Quét tất cả Con đường mạo hiểm", delay=1.4)
                    self.navigator.dismiss_popups(max_steps=3)
                    swept_road = True
                    did_sweep = True
                    break

            im_chk_r = self.cap()
            rst_txt = self.ocr.normalize_vn(self.ocr.read_text(im_chk_r, roi=reset_roi, upscale=1.8))
            has_free_reset = ("1/1" in rst_txt or "mien phi" in rst_txt) and ("tieu hao" not in rst_txt and "kc" not in rst_txt)
            if has_free_reset and not self.guard.has_paid_marker(im_chk_r, reset_roi, check_ocr=True):
                self.tap(reset_btn[0], reset_btn[1], label="Đặt lại Con đường mạo hiểm (1/1 miễn phí)", delay=1.0)
                im_chk = self.cap()
                spend_prompt = self.guard.post_click_spend_prompt(im_chk, self.navigator.is_reward_overlay)
                if not spend_prompt and not self.guard.has_paid_marker(im_chk, (300, 200, 980, 560), check_ocr=True):
                    cbtns = find_orange_buttons(im_chk, roi=(320, 400, 960, 600), min_area=600)
                    if cbtns and not self.guard.is_paid_button(im_chk, cbtns[0].bbox):
                        self.tap(cbtns[0].x, cbtns[0].y, label="Xác nhận Đặt lại 1/1", delay=1.0)
                    elif tmpl_confirm is not None:
                        m_chk = find_template(im_chk, tmpl_confirm, 0.72)
                        if m_chk is not None:
                            self.tap(m_chk.x, m_chk.y, label="Xác nhận Đặt lại 1/1 (tmpl)", delay=1.0)
                    self.navigator.dismiss_popups(max_steps=2)
                    continue
                self.navigator.dismiss_popups(max_steps=2)
            elif "0/1" in rst_txt and not did_sweep:
                swept_road = True

            if not did_sweep:
                break

        if swept_road:
            self.state.mark_done_today(self.name)
            self.log.info("[AdventureRoad] Hoàn thành Con đường mạo hiểm trong ngày.")
        self.tap(back_xy[0], back_xy[1], label="Về Phiêu Lưu", delay=1.0)
        self.navigator.go_home()
