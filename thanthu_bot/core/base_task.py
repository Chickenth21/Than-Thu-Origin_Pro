from __future__ import annotations

import gc
import logging
import time
from dataclasses import dataclass
from typing import Any, Dict, Optional

import numpy as np

from .adb_client import AdbClient
from .capture import ScreenCapture
from .config_loader import BotConfig, DeviceConfig
from .context_engine import ContextEngine, ContextPlan
from .diamond_guard import DiamondGuard
from .humanizer import Humanizer
from .navigator import Navigator
from .ocr_engine import RapidOcrPool
from .state_manager import StateManager
from .vision import ROI, TemplateLibrary, find_claim_buttons, find_orange_buttons, find_template
from .watchdog import Watchdog, WatchdogMode


class DeviceLoggerAdapter(logging.LoggerAdapter):
    """Prefixes every log record with `[device_id | account_name]`."""

    def process(self, msg, kwargs):
        dev = self.extra.get("device_id", "unknown")
        acc = self.extra.get("account", "")
        tag = f"[{dev}|{acc}]" if acc else f"[{dev}]"
        return f"{tag} {msg}", kwargs


@dataclass
class TaskContext:
    """Isolated per-emulator runtime container sharing a bounded RapidOcrPool."""

    bot_cfg: BotConfig
    device_cfg: DeviceConfig
    adb: AdbClient
    capture: ScreenCapture
    templates: TemplateLibrary
    ocr: RapidOcrPool
    humanizer: Humanizer
    state: StateManager
    guard: DiamondGuard
    navigator: Navigator
    watchdog: Watchdog
    context_engine: ContextEngine
    log: logging.LoggerAdapter
    dry_run: bool = False
    notifier: Any = None


class BaseTask:
    """Base task class integrating 3-layer DiamondGuard, Navigator, Watchdog & Ledger verification."""

    name: str = "base"

    def __init__(self, ctx: TaskContext) -> None:
        self.ctx = ctx
        self.flex_plan: Optional[ContextPlan] = None
        self.log = ctx.log

    @property
    def coords(self) -> Dict[str, Any]:
        return self.ctx.bot_cfg.regions.get("lobby_coords", {})

    @property
    def rois(self) -> Dict[str, Any]:
        return self.ctx.bot_cfg.regions.get("rois", {})

    @property
    def ocr(self) -> RapidOcrPool:
        return self.ctx.ocr

    @property
    def guard(self) -> DiamondGuard:
        return self.ctx.guard

    @property
    def state(self) -> StateManager:
        return self.ctx.state

    @property
    def templates(self) -> TemplateLibrary:
        return self.ctx.templates

    @property
    def navigator(self) -> Navigator:
        return self.ctx.navigator

    @property
    def spend_policy(self) -> Dict[str, Any]:
        return self.ctx.bot_cfg.spend_policy

    def set_flex_plan(self, plan: Optional[ContextPlan]) -> None:
        self.flex_plan = plan

    def header_matches(self, keywords: tuple[str, ...]) -> bool:
        h_roi: ROI = tuple(self.rois.get("screen_header_roi", (70, 10, 520, 75)))
        hdr = self.ocr.normalize_vn(self.ocr.read_text(self.cap(), roi=h_roi, upscale=1.6))
        return any(k in hdr for k in keywords)

    def open_adventure_card(self, keywords: tuple[str, ...], label: str) -> bool:
        """Open Phiêu Lưu and dynamically locate the target card via OCR across carousel pages."""
        adv_xy = tuple(self.coords.get("adventure", [1100, 468]))
        self.tap(*adv_xy, label=f"Mở Phiêu Lưu ({label})", delay=1.3)
        if not self.ctx.dry_run and not self.header_matches(("phieu luu", "adventure")):
            self.navigator.go_home()
            self.tap(*adv_xy, label="Mở lại Phiêu Lưu", delay=1.3)
            if not self.header_matches(("phieu luu", "adventure")):
                return False

        for page in range(4):
            img = self.cap()
            hit = self.ocr.scan_strip_chunks(img, (40, 425, 1240, 555), 380, keywords, chunk_w=260, step=100)
            if hit is not None:
                cx = max(140, min(1140, hit[0]))
                self.log.info("[%s] Tìm thấy thẻ '%s' tại x=%d (trang %d).", self.name, hit[2], cx, page + 1)
                self.tap(cx, 380, label=label, delay=1.4)
                return True
            if self.ctx.dry_run:
                return False
            if page < 3:
                # Verified 510px slow drag (950ms): aligns Khiêu chiến Nguyên tố (~412) & Thiên đường Aether (~803) without inertia overshoot
                self.swipe(900, 400, 390, 400, duration_ms=950, delay=1.1)
        return False

    def wait_and_skip_battle(self, max_wait_rounds: int = 30) -> None:
        """
        Monitor an active battle under Watchdog IN_BATTLE (300s timeout),
        skip animations via `btn_bo_qua`, collect 3-card victory picks, and close overlays.
        """
        if self.ctx.dry_run:
            return
        tmpl_bq = self.templates.get("btn_bo_qua")
        tmpl_tv = self.templates.get("btn_tro_ve")
        self.ctx.watchdog.set_mode(WatchdogMode.IN_BATTLE)
        try:
            skip_taps = 0
            for _ in range(max_wait_rounds):
                img = self.cap()
                mb = find_template(img, tmpl_bq, 0.80, roi=(0, 280, 220, 480)) if tmpl_bq is not None else None
                if mb is not None:
                    self.tap(mb.x, mb.y, label="Bỏ qua trận", delay=1.1, fast=True)
                    skip_taps += 1
                    after_skip = self.cap()
                    mb_again = find_template(after_skip, tmpl_bq, 0.80, roi=(0, 280, 220, 480)) if tmpl_bq is not None else None
                    if mb_again is None or skip_taps >= 3:
                        break
                    continue
                if tmpl_tv is not None:
                    mt = find_template(img, tmpl_tv, 0.75, roi=(420, 520, 860, 700))
                    if mt is not None:
                        self.tap(mt.x, mt.y, label="Trở về kết quả trận", delay=0.9, fast=True)
                        return
                time.sleep(0.8)

            saw_overlay = False
            for _ in range(8):
                eimg = self.cap()
                if tmpl_bq is not None:
                    mb = find_template(eimg, tmpl_bq, 0.80, roi=(0, 280, 220, 480))
                    if mb is not None:
                        self.tap(mb.x, mb.y, label="Bỏ qua trận", delay=1.1, fast=True)
                        continue
                if tmpl_tv is not None:
                    mt = find_template(eimg, tmpl_tv, 0.75, roi=(420, 520, 860, 700))
                    if mt is not None:
                        self.tap(mt.x, mt.y, label="Trở về kết quả trận", delay=0.9, fast=True)
                        return
                if self.navigator.is_home(eimg):
                    return
                if self.navigator.is_pick_reward_cards(eimg):
                    self.tap(640, 420, label="Chọn thẻ Phần thưởng Chiến đấu", delay=1.0, fast=True)
                    continue
                end_list_mid = self.ocr.normalize_vn(self.ocr.read_text(eimg, roi=(370, 520, 535, 580), upscale=1.8))
                if "danh sach" in end_list_mid:
                    self.tap(452, 502, label="Về Danh sách ải sau trận", delay=1.0, fast=True)
                    return
                end_home_mid = self.ocr.normalize_vn(self.ocr.read_text(eimg, roi=(550, 520, 730, 580), upscale=1.8))
                if "giao dien" in end_home_mid:
                    self.tap(640, 502, label="Về giao diện chính sau trận", delay=1.0, fast=True)
                    return
                end_list_txt = self.ocr.normalize_vn(self.ocr.read_text(eimg, roi=(610, 610, 860, 690), upscale=1.8))
                if "danh sach" in end_list_txt:
                    self.tap(730, 648, label="Về Danh sách ải sau trận", delay=1.0, fast=True)
                    return
                end_home_txt = self.ocr.normalize_vn(self.ocr.read_text(eimg, roi=(160, 610, 405, 690), upscale=1.8))
                if "giao dien" in end_home_txt:
                    self.tap(278, 648, label="Về giao diện chính sau trận", delay=1.0, fast=True)
                    return
                if self.navigator.is_reward_overlay(eimg):
                    saw_overlay = True
                    self.tap(640, 685, label="Đóng màn thưởng trận", delay=0.65, fast=True)
                elif saw_overlay:
                    return
                else:
                    self.tap(640, 685, delay=0.65, fast=True)
        finally:
            self.ctx.watchdog.set_mode(WatchdogMode.ACTIVE)

    def allowed_diamond_spend(self) -> float:
        return self.ctx.guard.module_allowed_limit(self.name)

    def cap(self) -> np.ndarray:
        for attempt in range(2):
            try:
                frame = self.ctx.capture.grab()
                if not self.ctx.dry_run:
                    self.ctx.watchdog.report_capture_ok()
                    self.ctx.watchdog.observe(frame)
                return frame
            except (TimeoutError, RuntimeError, OSError) as exc:
                if self.ctx.dry_run:
                    raise
                action = self.ctx.watchdog.report_capture_failure(str(exc))
                if action == "rebooted_emulator":
                    self.ctx.capture._prefer_socket = None
                    self.ctx.capture._prefer_raw = None
                    continue
                if attempt >= 1:
                    raise
        return self.ctx.capture.grab()

    def tap(self, x: int, y: int, label: str = "", delay: Optional[float] = None, fast: Optional[bool] = None) -> None:
        if self.ctx.dry_run:
            self.log.info("[DRY-RUN][%s] Tap (%d, %d) %s", self.name, x, y, label)
            return
        tx, ty = self.ctx.humanizer.jitter_point(x, y, fast_mode=fast)
        self.ctx.adb.tap(tx, ty)
        self.ctx.humanizer.sleep(base_delay=delay, fast_mode=fast)

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 350, delay: float = 0.7) -> None:
        if self.ctx.dry_run:
            self.log.info("[DRY-RUN][%s] Swipe (%d,%d)->(%d,%d)", self.name, x1, y1, x2, y2)
            return
        self.ctx.adb.swipe(x1, y1, x2, y2, duration_ms=duration_ms)
        self.ctx.humanizer.sleep(base_delay=delay)

    def claim_safe_buttons(
        self,
        roi: ROI = (820, 180, 1220, 690),
        max_clicks: int = 8,
        use_whitelist: bool = False,
        extra_blacklist: tuple[str, ...] = (),
        include_alt_colors: bool = True,
    ) -> int:
        """Click safe free claim buttons using Layer 1 (pre-click) + optional Generic Whitelist + Layer 2 (post-click)."""
        if self.ctx.dry_run:
            return 0
        claimed = 0
        for _ in range(max_clicks):
            img = self.cap()
            btns = (
                find_claim_buttons(img, roi=roi, min_area=480)
                if include_alt_colors
                else find_orange_buttons(img, roi=roi, min_area=550)
            )
            clicked = False
            for b in btns:
                if self.ctx.guard.is_paid_button(img, b.bbox):
                    continue
                lbl = self.ctx.ocr.normalize_vn(self.ctx.ocr.read_text(img, roi=b.bbox, upscale=1.8))
                if use_whitelist:
                    if not self.ctx.guard.is_safe_generic_claim(lbl, extra_blacklist=extra_blacklist):
                        continue
                else:
                    if any(bk in lbl for bk in (("doi", "trao doi", "rut", "quay", "den", "mua", "fxu", "nap", "phat", "tu bo") + extra_blacklist)):
                        continue
                self.tap(b.x, b.y, label=f"Claim ({lbl or 'btn'})", delay=0.8)
                after = self.cap()
                spend_prompt = self.ctx.guard.post_click_spend_prompt(after, self.ctx.navigator.is_reward_overlay)
                if spend_prompt:
                    self.log.warning("[SAFETY][%s] Post-click phát hiện hộp thoại phí %r -> dừng!", self.name, spend_prompt)
                    self.ctx.navigator.dismiss_popups(max_steps=3)
                    return claimed
                self.ctx.navigator.dismiss_popups(max_steps=2)
                claimed += 1
                clicked = True
                break
            if not clicked:
                break
        return claimed

    def execute(self) -> None:
        raise NotImplementedError

    def run(self) -> bool:
        """Run module wrapped inside full double-read Diamond Ledger verification."""
        if self.ctx.state.is_module_locked_today(self.name):
            self.log.warning("[%s] Đang bị khóa hôm nay do cảnh báo KC trước đó -> bỏ qua.", self.name)
            return True

        if self.ctx.dry_run:
            self.log.info("[DRY-RUN][%s] Bắt đầu kiểm tra module...", self.name)
            self.ctx.watchdog.set_mode(WatchdogMode.ACTIVE)
            try:
                self.execute()
            finally:
                self.ctx.watchdog.set_mode(WatchdogMode.ACTIVE)
                gc.collect()
            self.log.info("[DRY-RUN][%s] Hoàn tất kiểm tra.", self.name)
            return True

        self.ctx.watchdog.set_mode(WatchdogMode.ACTIVE)
        self.ctx.navigator.go_home()
        rois = self.ctx.bot_cfg.regions.get("rois", {})
        t_start = time.monotonic()
        before_val, before_raw = self.ctx.guard.read_diamonds_stable(self.cap, rois=rois)
        self.log.info("[%s] Bắt đầu (KC=%s)", self.name, before_raw or before_val)

        try:
            self.execute()
        finally:
            self.ctx.watchdog.set_mode(WatchdogMode.ACTIVE)
            try:
                self.ctx.navigator.go_home()
            except Exception as exc:
                self.log.warning("[%s] Lỗi go_home trong cleanup: %s", self.name, exc)
                gc.collect()

        after_img = self.cap()
        after_val, after_raw = self.ctx.guard.read_diamonds_stable(lambda: after_img, rois=rois, max_tries=2)
        ok = self.ctx.guard.verify_module_spend(
            module_name=self.name,
            before_val=before_val,
            before_raw=before_raw,
            after_val=after_val,
            after_raw=after_raw,
            evidence_img=after_img,
            allowed_kc=self.allowed_diamond_spend(),
        )
        self.log.info(
            "[%s] Hoàn tất trong %.1fs (KC: %s -> %s, ok=%s)",
            self.name,
            time.monotonic() - t_start,
            before_raw or before_val,
            after_raw or after_val,
            ok,
        )
        gc.collect()
        return ok
