from __future__ import annotations

from typing import Optional

import numpy as np

from core.base_task import BaseTask
from core.vision import find_orange_buttons, find_red_dots, find_template, is_orange_btn, is_stone_enough_in_source


class StaminaDrainTask(BaseTask):
    """
    Context-Aware Zero-KC Stamina Drain:
    - Runs immediately whenever Stamina >= 85% or during 22h+ sleep drain window.
    - Farms breakthrough stones for Core 5 carry priority `[5, 4, 2, 6, 1]` ONLY
      (strictly skips `locked_slots: [3]`).
    - Stops cleanly on green 'Có: X/185', stamina depletion modal, or target_floor.
    """

    name = "stamina"

    def _check_stamina_modal(self, img: np.ndarray) -> Optional[str]:
        if not is_orange_btn(img, 640, 476):
            return None
        hdr = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(420, 190, 860, 260), upscale=1.8))
        if "nang lu" in hdr or "mua" in hdr:
            return "buy"
        if "vat pham" in hdr or "dung" in hdr:
            return "item"
        return None

    def _close_stone_source(self, tmpl_pk) -> None:
        mpk = find_template(self.cap(), tmpl_pk, 0.55, roi=(980, 65, 1110, 145)) if tmpl_pk is not None else None
        self.tap(mpk.x, mpk.y, delay=0.7) if mpk is not None else self.tap(1059, 97, delay=0.7)

    def _try_promote_unit(self, slot_id: int) -> bool:
        img_b = self.cap()
        tier_b = self.ocr.normalize_vn(self.ocr.read_text(img_b, roi=(640, 535, 815, 580), upscale=2.0))
        self.tap(741, 662, delay=1.05)
        img_kh = self.cap()
        if is_orange_btn(img_kh, 797, 502):
            hdr = self.ocr.normalize_vn(self.ocr.read_text(img_kh, roi=(290, 120, 680, 185), upscale=1.8))
            if ("nang nhanh" in hdr or "dot pha" in hdr) and not self.guard.is_paid_button(img_kh, (680, 465, 920, 540)):
                self.tap(797, 502, label=f"[Slot {slot_id}] Xác nhận Nâng nhanh Đột phá", delay=1.3)
                self.navigator.dismiss_popups(max_steps=3)
            else:
                self.tap(954, 152, delay=0.6)
        img_m = self.cap()
        if is_orange_btn(img_m, 797, 502):
            self.tap(954, 152, delay=0.6)
            img_m = self.cap()
        tier_m = self.ocr.normalize_vn(self.ocr.read_text(img_m, roi=(640, 535, 815, 580), upscale=2.0))
        if tier_m == tier_b and is_orange_btn(img_m, 1001, 663) and not self.guard.is_paid_button(img_m, (880, 615, 1135, 700)):
            self.tap(1001, 663, label=f"[Slot {slot_id}] Đột phá", delay=1.3)
            self.navigator.dismiss_popups(max_steps=3)
            self.tap(640, 650, delay=0.6, fast=True)
        tier_a = self.ocr.normalize_vn(self.ocr.read_text(self.cap(), roi=(640, 535, 815, 580), upscale=2.0))
        return bool(tier_b and tier_a and tier_a != tier_b)

    def execute(self) -> None:
        st_cur = self.ocr.read_top_resources(self.cap(), rois=self.rois).get("stamina_cur")
        if st_cur is not None and float(st_cur) < 6:
            self.log.info("[Stamina] Thể lực đã cạn (%.0f) -> bỏ qua.", st_cur)
            return

        tcfg = self.ctx.bot_cfg.regions.get("team_policy", {})
        locked = set(int(x) for x in tcfg.get("locked_slots", [3]))
        priority = [int(x) for x in tcfg.get("carry_priority_slots", [1, 5, 4, 2, 6])]
        # Reorder to match breakthrough stone farming priority [5, 4, 2, 6, 1] while honoring locked_slots
        ordered = [s for s in (5, 4, 2, 6, 1) if s in priority and s not in locked]
        for s in priority:
            if s not in locked and s not in ordered:
                ordered.append(s)

        pocket_grid = {1: (175, 210), 2: (375, 210), 4: (765, 210), 5: (960, 210), 6: (175, 495)}
        stone_coords = ((948, 480), (795, 480), (1028, 368))
        tmpl_src = self.templates.get("btn_source_quet_nhanh")
        tmpl_swx = self.templates.get("btn_sweep_xac_nhan")
        tmpl_pk = self.templates.get("btn_close_pokeball")

        target_floor = int(getattr(self.flex_plan, "stamina_target_floor", 20)) if self.flex_plan is not None else 20
        self.tap(*self.coords.get("pocket", [1028, 665]), label="Mở Pocket xả thể lực", delay=1.5)

        stamina_empty = False
        for pass_idx in range(3):
            if stamina_empty:
                break
            cur_st = self.ocr.read_top_resources(self.cap(), rois=self.rois).get("stamina_cur")
            if cur_st is not None and float(cur_st) < target_floor:
                self.log.info("[Stamina] Đã xả thể lực xuống ngưỡng (%.0f < %d).", cur_st, target_floor)
                break
            progressed = False
            for sid in ordered:
                if stamina_empty or sid not in pocket_grid:
                    break
                ux, uy = pocket_grid[sid]
                self.tap(ux, uy, label=f"[Slot {sid}] Mở Pocket (lượt {pass_idx + 1})", delay=1.2)
                self.tap(1200, 290, label="Tab Đột phá", delay=1.0)

                for sx, sy in stone_coords:
                    if stamina_empty:
                        break
                    self.tap(sx, sy, label=f"Mở nguồn đá ({sx},{sy})", delay=1.2)
                    img_s = self.cap()
                    if is_stone_enough_in_source(img_s):
                        self.log.info("[Stamina] Slot %d đá (%d,%d) đã đủ xanh -> bỏ qua.", sid, sx, sy)
                        self._close_stone_source(tmpl_pk)
                        continue
                    ms = find_template(img_s, tmpl_src, 0.72, roi=(800, 220, 1120, 440)) if tmpl_src is not None else None
                    sweep_xy = (ms.x, ms.y) if ms is not None else None
                    if sweep_xy is None:
                        for sb in find_orange_buttons(img_s, roi=(780, 220, 1140, 540), min_area=450):
                            sbt = self.ocr.normalize_vn(self.ocr.read_text(img_s, roi=sb.bbox, upscale=1.8))
                            if "quet" in sbt:
                                sweep_xy = (sb.x, sb.y)
                                break
                    if sweep_xy is None:
                        self.log.info("[Stamina] Slot %d (%d,%d) không thấy nút Quét nhanh -> đóng nguồn đá.", sid, sx, sy)
                        self._close_stone_source(tmpl_pk)
                        continue

                    self.log.info("[Stamina] Slot %d (%d,%d) tìm thấy nút Quét tại %s.", sid, sx, sy, sweep_xy)
                    for mode_y, max_it in ((445, 10), (385, 12)):
                        self.tap(933, 211, delay=0.5)
                        self.tap(940, mode_y, delay=0.5)
                        for _ in range(max_it):
                            img_now = self.cap()
                            if is_stone_enough_in_source(img_now):
                                self.log.info("[Stamina] Slot %d đá đã đủ -> dừng quét.", sid)
                                break
                            mk_now = self._check_stamina_modal(img_now)
                            has_mid_buy = (mk_now is not None) or (
                                is_orange_btn(img_now, 640, 476)
                                and self.guard.has_paid_marker(img_now, (420, 220, 860, 520), check_ocr=True)
                            )
                            if has_mid_buy:
                                self.log.info("[Stamina] Hiện modal hết thể lực/năng lượng (%s) -> đóng an toàn 0 KC.", mk_now)
                                self.tap(904, 190, delay=0.7)
                                if mode_y == 385:
                                    stamina_empty = True
                                break
                            self.tap(sweep_xy[0], sweep_xy[1], label=f"Quét đá Slot {sid}", delay=1.55)
                            progressed = True
                            rimg = self.cap()
                            mk_after = self._check_stamina_modal(rimg)
                            has_mid_after = (mk_after is not None) or (
                                is_orange_btn(rimg, 640, 476)
                                and self.guard.has_paid_marker(rimg, (420, 220, 860, 520), check_ocr=True)
                            )
                            if has_mid_after:
                                self.log.info("[Stamina] Hết thể lực sau quét (%s) -> đóng modal 0 KC.", mk_after)
                                self.tap(904, 190, delay=0.7)
                                if mode_y == 385:
                                    stamina_empty = True
                                break
                            mxn = find_template(rimg, tmpl_swx, 0.75, roi=(280, 520, 620, 685)) if tmpl_swx is not None else None
                            if mxn is not None:
                                self.tap(mxn.x, mxn.y, delay=0.75, fast=True)
                            elif self._check_stamina_modal(rimg) is None:
                                self.tap(435, 608, delay=0.75, fast=True)
                        if is_stone_enough_in_source(self.cap()) or stamina_empty:
                            break
                    self._close_stone_source(tmpl_pk)

                if self._try_promote_unit(sid):
                    progressed = True
                self.tap(66, 42, delay=0.9)
            if not progressed:
                break

        self.navigator.go_home()
        if not stamina_empty:
            self._drain_via_hard_stages_fallback(target_floor)

    def _drain_via_hard_stages_fallback(self, target_floor: int) -> None:
        """
        Fallback when all Core 5 stones are already satisfied/capped but stamina >= target_floor:
        sweep cleared Hard/Elite chapters (0 KC) until stamina < target_floor or empty.
        """
        cur_st = self.ocr.read_top_resources(self.cap(), rois=self.rois).get("stamina_cur")
        if cur_st is None or float(cur_st) < target_floor:
            return
        self.log.info("[Stamina][Fallback] Thể lực còn %.0f >= %d sau vòng Đột phá -> xả tiếp qua Ải Khó (0 KC).", float(cur_st), target_floor)
        self.tap(*self.coords.get("expedition", [898, 430]), label="Mở Thám Hiểm (xả thể lực fallback)", delay=1.4)
        self.tap(330, 655, label="Tab Ải Khó", delay=1.1)

        tmpl_src = self.templates.get("btn_source_quet_nhanh")
        tmpl_qn = self.templates.get("btn_quet_nhanh")
        tmpl_q = self.templates.get("btn_quet")
        tmpl_swx = self.templates.get("btn_sweep_xac_nhan")

        for sx, sy in ((690, 185), (990, 390), (665, 455), (395, 305), (300, 515), (500, 500)):
            cur_now = self.ocr.read_top_resources(self.cap(), rois=self.rois).get("stamina_cur")
            if isinstance(cur_now, (int, float)) and float(cur_now) < target_floor:
                break
            self.tap(sx, sy, label=f"Mở ải Khó fallback ({sx},{sy})", delay=1.1)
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
                self.tap(1038, 125, delay=0.5, fast=True)
                continue

            stop_all = False
            for _ in range(12):
                img_now = self.cap()
                st_v = self.ocr.read_top_resources(img_now, rois=self.rois).get("stamina_cur")
                if isinstance(st_v, (int, float)) and float(st_v) < target_floor:
                    stop_all = True
                    break
                sp_now = self.guard.post_click_spend_prompt(img_now, self.navigator.is_reward_overlay)
                if sp_now or (is_orange_btn(img_now, 640, 476) and self.guard.has_paid_marker(img_now, (420, 220, 860, 520), check_ocr=True)):
                    self.tap(510, 495, delay=0.5, fast=True)
                    self.tap(904, 190, delay=0.6)
                    if sp_now is None or "dat lai" not in sp_now:
                        stop_all = True
                    break
                self.tap(sweep_xy[0], sweep_xy[1], label="Quét nhanh xả thể lực (Ải Khó)", delay=1.45)
                rimg = self.cap()
                sp_after = self.guard.post_click_spend_prompt(rimg, self.navigator.is_reward_overlay)
                if sp_after or (is_orange_btn(rimg, 640, 476) and self.guard.has_paid_marker(rimg, (420, 220, 860, 520), check_ocr=True)):
                    self.tap(510, 495, delay=0.5, fast=True)
                    self.tap(904, 190, delay=0.6)
                    if sp_after is None or "dat lai" not in sp_after:
                        stop_all = True
                    break
                mxn = find_template(rimg, tmpl_swx, 0.75, roi=(280, 520, 620, 685)) if tmpl_swx is not None else None
                if mxn is not None:
                    self.tap(mxn.x, mxn.y, delay=0.75, fast=True)
                else:
                    self.navigator.dismiss_popups(max_steps=2)
            self.tap(1038, 125, delay=0.5, fast=True)
            if stop_all:
                break

        if find_red_dots(self.cap(), roi=(1130, 550, 1230, 645)):
            self.tap(1170, 610, label="Mở Rương sao Ải Khó", delay=0.8)
            self.claim_safe_buttons(roi=(350, 200, 1180, 660), max_clicks=4, use_whitelist=True)
        self.navigator.go_home()
