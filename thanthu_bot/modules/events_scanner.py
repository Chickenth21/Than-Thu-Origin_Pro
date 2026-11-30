from __future__ import annotations

import datetime as dt
import re
from typing import Any, Dict, List, Tuple

from core.base_task import BaseTask
from core.vision import ROI, find_red_dots, is_orange_btn, save_image
from modules.events_plugins import EventPlugin, load_enabled_plugins


class EventsScannerTask(BaseTask):
    """
    Stage 2 3-Tier Events Architecture:
    - Tier 1 (Fixed): HLV Trở Lại, Hoạt động hạn giờ (4-Rail), Đặc Quyền VIP free,
      Black Friday row 1, Gói quà Ưu đãi 0đ, Thẻ Phiêu lưu, Năng động/Aether pass, 7 Ngày, 1000 rút.
    - Tier 2 (Generic Red-Dot Claimer): scans Row 2 left + scrolled right via HSV pre-filter
      (plus periodic full grid OCR scan every 6 hours) using DiamondGuard free-claim whitelist,
      auto-capturing unrecognized red-dot screens to `logs/unknown_events/`.
    - Tier 3 (Plugins): hot-loaded 7-day rotating event plugins via `events_registry.yaml`.
    """

    name = "events_scanner"

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self.plugins: List[EventPlugin] = load_enabled_plugins(ctx.bot_cfg.events_registry)

    def allowed_diamond_spend(self) -> float:
        flags = self.spend_policy.get("feature_flags", {})
        if flags.get("allow_poke_feast_makeup_10kc", False):
            return 30.0
        return 0.0

    def _ecfg(self) -> Dict[str, Any]:
        return self.ctx.bot_cfg.regions.get("events_coords", {})

    def _capture_unknown_event(self, img, label: str) -> None:
        mid_txt = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(340, 120, 1180, 630), upscale=1.4))
        if "fxu" in mid_txt or "uu dai khoi dau" in mid_txt or "tang ruong chon s+" in mid_txt:
            self.log.info("[Row2] Bỏ qua gói nạp FXu (%s), không lưu unknown_events.", label)
            return
        slug = re.sub(r"[^a-z0-9_]+", "_", self.ocr.normalize_vn(label or "unknown"))[:32].strip("_") or "event"
        done_key = f"unknown_ev_{slug}"
        if self.state.is_done_today(done_key):
            return
        safe_dev = self.ctx.device_cfg.device_id.replace(":", "_")
        ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = self.ctx.bot_cfg.root / "logs" / "unknown_events" / f"{safe_dev}_{slug}_{ts}.png"
        save_image(out_path, img)
        self.state.mark_done_today(done_key)
        msg = f"[Unknown Event][{self.ctx.device_cfg.name}] Phát hiện sự kiện mới còn chấm đỏ ({label or 'unlabeled'}): {out_path}"
        self.log.warning(msg)
        if self.ctx.notifier is not None:
            self.ctx.notifier.send_alert(msg, str(out_path))

    def _claim_hlv_return(self) -> None:
        if "hlv_return" not in self.coords:
            return
        lob = self.cap()
        strip_roi: ROI = tuple(self.rois.get("row1_strip", [440, 115, 1230, 165]))
        icon_y = int(self.rois.get("row1_icon_y", 98))
        hit = self.ocr.scan_strip_chunks(lob, strip_roi, icon_y, ("hlv", "tro lai"))
        hx, hy = (hit[0], hit[1]) if hit else tuple(self.coords["hlv_return"])
        self.tap(hx, hy, label="Mở HLV Trở Lại", delay=1.2)
        if self.navigator.is_home(self.cap()):
            return

        hlv = self._ecfg().get("hlv_return", {})
        tx = int(hlv.get("tab_x", 145))
        tab_ys = [int(y) for y in hlv.get("tab_ys", [145, 222, 298, 372])]
        for idx, ty in enumerate(tab_ys):
            self.tap(tx, ty, label=f"HLV Trở Lại -> Tab #{idx + 1}", delay=0.8)
            if idx == 1:
                self.claim_safe_buttons(roi=(200, 480, 1215, 680), max_clicks=4, use_whitelist=True)
            elif idx == 3:
                for sx in [int(x) for x in hlv.get("sub_tab_xs", [320, 470])]:
                    self.tap(sx, int(hlv.get("sub_tab_y", 290)), delay=0.65)
                    self.claim_safe_buttons(roi=(1020, 320, 1230, 665), max_clicks=8, use_whitelist=True)
                    self.swipe(780, 580, 780, 260, duration_ms=300, delay=0.5)
                    self.claim_safe_buttons(roi=(1020, 320, 1230, 665), max_clicks=6, use_whitelist=True)
            else:
                self.claim_safe_buttons(roi=(880, 200, 1215, 680), max_clicks=6, use_whitelist=True)

        pc_xy = tuple(hlv.get("progress_chest", [1175, 228]))
        self.tap(int(pc_xy[0]), int(pc_xy[1]), label="Rương tiến độ HLV Trở Lại", delay=0.85)
        self.navigator.dismiss_popups(max_steps=2)
        self.navigator.go_home()

    def _claim_row1_lucky_box(self) -> None:
        if self.flex_plan is not None and bool(self.flex_plan.in_reset_cooldown):
            self.log.info("[Events] Đang trong reset cooldown -> bỏ qua Bất ngờ / Săn tìm.")
            return
        lob = self.cap()
        strip_roi: ROI = tuple(self.rois.get("row1_strip", [440, 115, 1230, 165]))
        icon_y = int(self.rois.get("row1_icon_y", 98))
        hit = self.ocr.scan_strip_chunks(lob, strip_roi, icon_y, ("bat ngo", "ap den", "apden", "nhan dieu", "nhandieu"))
        sx, sy = (hit[0], hit[1]) if hit else tuple(self.coords.get("surprise_net", [902, 98]))
        self.tap(sx, sy, label="Mở Row1 Bất ngờ / Săn tìm", delay=1.3)
        if self.navigator.is_home(self.cap()):
            return
        cur = self.cap()
        for plugin in self.plugins:
            if plugin.name == "lucky_box":
                plugin.execute(self, cur)
                break
        self.navigator.go_home()

    def _claim_activity_4_rails(self) -> None:
        lob = self.cap()
        strip_roi: ROI = tuple(self.rois.get("row1_strip", [440, 115, 1230, 165]))
        icon_y = int(self.rois.get("row1_icon_y", 98))
        hit = self.ocr.scan_strip_chunks(lob, strip_roi, icon_y, ("phuc loi", "phuc"))
        wx, wy = (hit[0], hit[1]) if hit else tuple(self.coords.get("welfare", [1174, 98]))
        self.tap(wx, wy, label="Mở Hoạt động hạn giờ (4-Rail)", delay=1.35)
        if self.navigator.is_home(self.cap()):
            return

        rails = self._ecfg().get("activity_4_rails", {})
        # Rail 1: Lễ hội
        r1 = rails.get("rail_le_hoi", [92, 130])
        self.tap(int(r1[0]), int(r1[1]), label="Rail Lễ hội", delay=0.95)
        for _ in range(2):
            self.claim_safe_buttons(roi=(960, 260, 1245, 705), max_clicks=6, use_whitelist=True)
            self.swipe(760, 580, 760, 260, duration_ms=300, delay=0.5)

        # Rail 2: Hạn giờ
        r2 = rails.get("rail_han_gio", [92, 242])
        self.tap(int(r2[0]), int(r2[1]), label="Rail Hạn giờ", delay=0.95)
        hx = int(rails.get("han_gio_sub_x", 233))
        hys = [int(y) for y in rails.get("han_gio_sub_ys", [205, 290, 465])]
        if len(hys) >= 1:
            self.tap(hx, hys[0], label="Hạn giờ -> Quỹ mục tiêu", delay=0.75)
            for qx in (580, 725, 895):
                self.tap(qx, 285, delay=0.6)
                self.claim_safe_buttons(roi=(960, 260, 1225, 695), max_clicks=5, use_whitelist=True)
        if len(hys) >= 2:
            self.tap(hx, hys[1], label="Hạn giờ -> Hoạt động hạn giờ", delay=0.8)
            self.claim_safe_buttons(roi=(940, 220, 1230, 695), max_clicks=6, use_whitelist=True)
        if len(hys) >= 3:
            self.tap(hx, hys[2], label="Hạn giờ -> Tặng phiếu Ưu đãi", delay=0.85)
            for _ in range(2):
                self.claim_safe_buttons(roi=(920, 200, 1240, 700), max_clicks=8, use_whitelist=True)
                self.swipe(760, 580, 760, 260, duration_ms=300, delay=0.5)

        self.swipe(hx, 600, hx, 220, duration_ms=350, delay=0.7)
        for ry in [int(y) for y in rails.get("han_gio_rebate_ys", [620, 555])]:
            self.tap(hx, ry, label="Hoàn trả khi chi tiêu kim cương", delay=0.85)
            hdr_sub = self.ocr.normalize_vn(self.ocr.read_text(self.cap(), roi=(320, 80, 1180, 170), upscale=1.5))
            if any(k in hdr_sub for k in ("hoan tra", "chi tieu", "kim cuong")):
                for _ in range(2):
                    self.claim_safe_buttons(roi=(920, 200, 1240, 700), max_clicks=8, use_whitelist=True)
                    self.swipe(760, 580, 760, 260, duration_ms=300, delay=0.5)
                break

        # Rail 3: Phúc lợi (Tiệc Poké handled by daily_basic + Thẻ tháng, Quà cấp độ, Hoạt động)
        r3 = rails.get("rail_phuc_loi", [92, 354])
        px = int(rails.get("phuc_loi_sub_x", 239))
        pys = [int(y) for y in rails.get("phuc_loi_sub_ys", [127, 210, 295, 380])]
        self.tap(int(r3[0]), int(r3[1]), label="Rail Phúc lợi", delay=0.95)
        for sub_name, sy in zip(("Thẻ tháng", "Quà cấp độ", "Hoạt động hạn giờ"), pys[1:4]):
            self.tap(px, sy, label=f"Phúc lợi -> {sub_name}", delay=0.9)
            self.claim_safe_buttons(roi=(880, 180, 1235, 695), max_clicks=6, use_whitelist=True)

        self.navigator.go_home()

    def _claim_row1_vip_free(self) -> None:
        lob = self.cap()
        strip_roi: ROI = tuple(self.rois.get("row1_strip", [440, 115, 1230, 165]))
        icon_y = int(self.rois.get("row1_icon_y", 98))
        hit = self.ocr.scan_strip_chunks(lob, strip_roi, icon_y, ("dac quyen", "dacquyen"))
        if hit is None:
            return
        vx, vy, _ = hit
        if find_red_dots(lob, roi=(max(0, vx - 45), 50, min(1280, vx + 45), 140)):
            self.tap(vx, vy, label="Mở Đặc Quyền (quà VIP miễn phí)", delay=1.2)
            if not self.navigator.is_home(self.cap()):
                self.claim_safe_buttons(roi=(180, 200, 1180, 680), max_clicks=3, use_whitelist=True)
                self.navigator.go_home()

    def _handle_open_row2_screen(self, lbl_compact: str) -> None:
        cur_ev = self.cap()
        row2 = self._ecfg().get("row2", {})

        # Tier 1 Fast Checks: Black Friday free row 1
        bf_txt = self.ocr.normalize_vn(self.ocr.read_text(cur_ev, roi=(420, 120, 960, 260), upscale=1.5))
        if "black friday" in bf_txt or "sieu uu dai" in bf_txt:
            row1_txt = self.ocr.normalize_vn(self.ocr.read_text(cur_ev, roi=(840, 315, 1100, 395), upscale=1.8))
            if ("mien phi" in row1_txt or "nhan" in row1_txt) and "fxu" not in row1_txt and "kc" not in row1_txt:
                fx, fy = tuple(row2.get("black_friday_free", [970, 352]))
                self.tap(int(fx), int(fy), label="Nhận miễn phí Black Friday", delay=0.95)
                self.navigator.dismiss_popups(max_steps=2)
            cx, cy = tuple(row2.get("black_friday_close", [1096, 181]))
            self.tap(int(cx), int(cy), label="Đóng Black Friday", delay=0.7)
            return

        hdr = self.ocr.normalize_vn(self.ocr.read_text(cur_ev, roi=tuple(self.rois.get("screen_header_roi", [70, 10, 520, 75])), upscale=1.6))
        banner = self.ocr.normalize_vn(self.ocr.read_text(cur_ev, roi=(65, 55, 860, 165), upscale=1.5))
        mid_pack = self.ocr.normalize_vn(self.ocr.read_text(cur_ev, roi=(340, 120, 1180, 630), upscale=1.4))
        if (
            any(pk in hdr for pk in ("nap", "vinh vien", "hoan tra nap", "the thang", "fxu"))
            or any(pk in banner for pk in ("fxu", "khoi dau"))
            or any(pk in mid_pack for pk in ("fxu", "uu dai khoi dau"))
        ):
            self.log.info("[Row2] Bỏ qua màn hình nạp/gói FXu '%s'.", hdr or "fxu_pack")
            self.tap(1076, 152, delay=0.5, fast=True)
            return

        # Tier 3: Hot-loaded Weekly Event Plugins (ensure mining_treasure runs before pocket_search)
        ordered_plugins = sorted(self.plugins, key=lambda p: 0 if p.name == "mining_treasure" else 1)
        for plugin in ordered_plugins:
            if plugin.matches(lbl_compact, hdr, banner):
                if plugin.execute(self, cur_ev):
                    return

        # Tier 1 Fixed Screens
        if "goi qua" in hdr or (("uudai" in lbl_compact or "uuda" in lbl_compact) and "tanthu" not in lbl_compact):
            free_roi: ROI = tuple(row2.get("uudai_free_roi", [537, 318, 710, 372]))
            free_txt = self.ocr.normalize_vn(self.ocr.read_text(cur_ev, roi=free_roi, upscale=1.8))
            if ("mien phi" in free_txt or "nhan" in free_txt) and "fxu" not in free_txt and "kc" not in free_txt:
                ux, uy = tuple(row2.get("uudai_free_btn", [620, 343]))
                self.tap(int(ux), int(uy), label="Nhận Gói miễn phí (Gói quà ưu đãi)", delay=0.95)
                self.navigator.dismiss_popups(max_steps=2)
            return

        if "phieuluu" in lbl_compact or "phieu luu" in hdr:
            qx, qy = tuple(row2.get("adventure_pass_quests", [60, 345]))
            rx, ry = tuple(row2.get("adventure_pass_rewards", [60, 215]))
            ax, ay = tuple(row2.get("adventure_pass_claim_all", [1126, 655]))
            self.tap(int(qx), int(qy), label="Thẻ Phiêu lưu -> Nhiệm vụ", delay=0.9)
            self.claim_safe_buttons(roi=(820, 180, 1230, 685), max_clicks=8, use_whitelist=True)
            self.swipe(760, 580, 760, 260, duration_ms=300, delay=0.45)
            self.claim_safe_buttons(roi=(820, 180, 1230, 685), max_clicks=6, use_whitelist=True)
            self.tap(int(rx), int(ry), label="Thẻ Phiêu lưu -> Quà thẻ", delay=0.85)
            im_tp = self.cap()
            all_txt = self.ocr.normalize_vn(self.ocr.read_text(im_tp, roi=(1040, 625, 1215, 685), upscale=1.8))
            if "nhan tat" in all_txt and not self.guard.is_paid_button(im_tp, (1049, 631, 1205, 681)):
                self.tap(int(ax), int(ay), label="Nhận tất cả Thẻ Phiêu lưu", delay=0.95)
                self.navigator.dismiss_popups(max_steps=2)
            self.claim_safe_buttons(roi=(220, 260, 420, 345), max_clicks=2, use_whitelist=True)
            return

        if "nangdong" in lbl_compact or "nang dong" in hdr:
            nx, ny = tuple(row2.get("nang_dong_claim_all", [1120, 210]))
            if is_orange_btn(cur_ev, int(nx), int(ny)) and not self.guard.is_paid_button(cur_ev, (nx - 80, ny - 30, nx + 80, ny + 30)):
                self.tap(int(nx), int(ny), label="Nhận tất cả Thẻ Năng Động", delay=0.9)
                self.navigator.dismiss_popups(max_steps=2)
            self.claim_safe_buttons(roi=(240, 200, 1210, 480), max_clicks=4, use_whitelist=True)
            return

        if any(k in lbl_compact for k in ("aether", "thevu", "ethi", "ethereum")) or any(k in hdr for k in ("aether", "ethereum", "thong hanh")):
            ax, ay = tuple(row2.get("ethereum_claim_all", [1140, 290]))
            im_eth = self.cap()
            if is_orange_btn(im_eth, int(ax), int(ay)) and not self.guard.is_paid_button(im_eth, (1040, 250, 1240, 330)):
                eth_txt = self.ocr.normalize_vn(self.ocr.read_text(im_eth, roi=(1040, 250, 1240, 330), upscale=1.8))
                if "nhan" in eth_txt and "mua" not in eth_txt:
                    self.tap(int(ax), int(ay), label="Nhận tất cả Thẻ thông hành Ethereum", delay=0.95)
                    self.navigator.dismiss_popups(max_steps=2)
            self.claim_safe_buttons(roi=(200, 180, 1230, 460), max_clicks=4, use_whitelist=True, extra_blacklist=("mua",))
            return

        if any(k in lbl_compact for k in ("lehoichiendau", "johetchiendau", "chiendau")) or "le hoi chien dau" in hdr:
            if find_red_dots(cur_ev, roi=(1175, 595, 1275, 705)):
                self.tap(1225, 650, label="Mở Sự kiện (Lễ hội chiến đấu)", delay=1.0)
                if not self.navigator.is_home(self.cap()):
                    self.claim_safe_buttons(roi=(200, 160, 1220, 680), max_clicks=5, use_whitelist=True)
            self.log.info("[Row2] Đã kiểm tra Lễ hội chiến đấu (0 KC).")
            return

        if "7ngay" in lbl_compact or "zngay" in lbl_compact or "7 ngay" in hdr or "7 ngay" in banner:
            self.claim_safe_buttons(roi=(960, 260, 1210, 680), max_clicks=6, use_whitelist=True)
            cx, cy = tuple(row2.get("login_7day_close", [1170, 155]))
            self.tap(int(cx), int(cy), label="Đóng Đăng nhập 7 Ngày", delay=0.65)
            return

        if "1000" in lbl_compact or "1000" in hdr or "1trong3" in lbl_compact or "luotru" in lbl_compact or "tooo" in lbl_compact or "to0o" in lbl_compact or "lugtru" in lbl_compact:
            self.claim_safe_buttons(roi=(200, 160, 1220, 680), max_clicks=3, use_whitelist=True, extra_blacklist=("cap 63",))
            cx, cy = tuple(row2.get("draw_1000_close", [1243, 185]))
            self.tap(int(cx), int(cy), label="Đóng 1000 lượt rút", delay=0.7)
            return

        # Tier 2: Generic Red-Dot Claimer + Unknown Event Snapshot
        if find_red_dots(cur_ev, roi=(40, 540, 260, 680)):
            for nx, ny in ((85, 625), (165, 635), (285, 560), (380, 610)):
                if find_red_dots(cur_ev, roi=(nx - 55, ny - 55, nx + 55, ny + 55)):
                    self.tap(nx, ny, delay=0.85)
                    break

        self.claim_safe_buttons(roi=(200, 160, 1220, 690), max_clicks=4, use_whitelist=True)
        after_generic = self.cap()
        if not self.navigator.is_home(after_generic) and find_red_dots(after_generic, roi=(40, 120, 1240, 690)):
            self._capture_unknown_event(after_generic, lbl_compact or hdr)

    def _scan_row2_red_dots_and_grid(self) -> None:
        reg = self.ctx.bot_cfg.events_registry
        skip_paid = tuple(str(x).replace(" ", "") for x in reg.get("skip_paid_tiles", ()))
        row2 = self._ecfg().get("row2", {})
        sw_left = row2.get("swipe_left_visible", [380, 195, 1150, 195])
        sw_right = row2.get("swipe_right_visible", [1150, 195, 380, 195])
        row2_dot_roi: ROI = tuple(self.rois.get("row2_red_dot_roi", [180, 140, 1265, 220]))
        row2_strip: ROI = tuple(self.rois.get("row2_strip", [180, 212, 1265, 275]))
        row2_icon_y = int(self.rois.get("row2_icon_y", 185))

        grid_interval = float(self.ctx.bot_cfg.schedule.get("row2_full_grid_scan_interval_minutes", 360))
        do_full_grid = self.state.should_run_interval("row2_full_grid_scan", grid_interval)

        must_visit_groups: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
            ("carnival", ("carnival", "le hoi")),
            ("uudai", ("uu dai", "uudai")),
            ("phieuluu", ("phieu luu", "phieuluu")),
            ("thamhiem", ("tham hiem", "tham")),
            ("7ngay", ("7 ngay", "7ngay")),
            ("khobau", ("kho bau", "truy tim", "tim kiem")),
        )
        visited_keys: set[str] = set()

        for swipe_dir, sw in (("left_visible", sw_left), ("right_visible", sw_right)):
            if not self.navigator.go_home():
                self.log.warning("[Row2] Không thể về Home an toàn -> bỏ qua quét Row2 (%s).", swipe_dir)
                return
            self.swipe(int(sw[0]), int(sw[1]), int(sw[2]), int(sw[3]), duration_ms=350, delay=0.75)

            lob = self.cap()
            targets: List[Tuple[int, str]] = []
            for ix, _, lbl in self.ocr.scan_strip_red_dots_first(
                lob,
                red_dot_roi=row2_dot_roi,
                label_y_band=(row2_strip[1], row2_strip[3]),
                icon_y=row2_icon_y,
            ):
                targets.append((ix, lbl.replace(" ", "")))

            if do_full_grid:
                for mkey, kws in must_visit_groups:
                    if mkey in visited_keys:
                        continue
                    hit = self.ocr.scan_strip_chunks(lob, row2_strip, row2_icon_y, kws)
                    if hit is not None and all(abs(hit[0] - tx) > 45 for tx, _ in targets):
                        targets.append((hit[0], mkey))

            for ix, lbl_compact in targets:
                if any(sp in lbl_compact for sp in skip_paid):
                    self.log.info("[Row2] Bỏ qua mục trả phí '%s' tại x=%d.", lbl_compact, ix)
                    continue
                canonical = next(
                    (mk for mk, kws in must_visit_groups if any(k.replace(" ", "") in lbl_compact for k in kws)),
                    lbl_compact or str(ix),
                )
                if canonical in visited_keys:
                    continue
                visited_keys.add(canonical)

                self.log.info("[Row2] Mở sự kiện miễn phí '%s' tại (%d, %d)", lbl_compact or canonical, ix, row2_icon_y)
                self.tap(ix, row2_icon_y, label=f"Mở Row2 ({lbl_compact or canonical})", delay=1.3)
                if not self.navigator.is_home(self.cap()):
                    self._handle_open_row2_screen(lbl_compact)
                    self.navigator.go_home()
                self.swipe(int(sw[0]), int(sw[1]), int(sw[2]), int(sw[3]), duration_ms=350, delay=0.65)

        if do_full_grid:
            self.state.mark_ran("row2_full_grid_scan")

    def execute(self) -> None:
        self._claim_hlv_return()
        self._claim_row1_lucky_box()
        self._claim_activity_4_rails()
        self._claim_row1_vip_free()
        self._scan_row2_red_dots_and_grid()
