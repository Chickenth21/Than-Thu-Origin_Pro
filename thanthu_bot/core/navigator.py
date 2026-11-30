from __future__ import annotations

import logging
from enum import Enum
from typing import Any, Dict, Optional, Tuple

import cv2
import numpy as np

from .adb_client import AdbClient
from .capture import ScreenCapture
from .humanizer import Humanizer
from .ocr_engine import RapidOcrPool
from .vision import ROI, TemplateLibrary, find_template, is_screen_dimmed

logger = logging.getLogger(__name__)


class ScreenState(str, Enum):
    HOME = "HOME"
    COMBAT = "COMBAT"
    RESULT = "RESULT"
    MENU = "MENU"
    EXIT_CONFIRM = "EXIT_CONFIRM"
    DISCONNECTED = "DISCONNECTED"
    LOGIN = "LOGIN"
    UNKNOWN = "UNKNOWN"


class Navigator:
    """
    Day/Night-safe UI State Machine & `go_home()` navigator:
    - Uses Day/Night Home templates + relative top-bar peak-luminance check (not fooled by Night lobby).
    - `go_home()` runs up to 18 steps, handles reward cards/overlays, UI Back (66, 42),
      close X/Pokeball variants, and detects/cancels Android exit confirmation dialogs.
    """

    def __init__(
        self,
        adb: AdbClient,
        capture: ScreenCapture,
        templates: TemplateLibrary,
        ocr: RapidOcrPool,
        humanizer: Humanizer,
        regions: Dict[str, Any],
        dry_run: bool = False,
    ) -> None:
        self.adb = adb
        self.capture = capture
        self.templates = templates
        self.ocr = ocr
        self.humanizer = humanizer
        self.regions = regions
        self.dry_run = dry_run
        rois = regions.get("rois", {})
        self._lum_roi: ROI = tuple(rois.get("top_bar_luminance", (735, 10, 1225, 52)))
        self._base_v: float = float(rois.get("top_bar_baseline_peak_v", 238.0))
        self._dim_ratio: float = float(rois.get("top_bar_dim_ratio", 0.65))
        self._tham_hiem_roi: ROI = tuple(rois.get("lobby_tham_hiem_roi", (760, 220, 1040, 580)))
        self._right_banners_roi: ROI = tuple(rois.get("lobby_right_banners_roi", (1000, 385, 1240, 565)))
        self._fallbacks: Tuple[Tuple[int, int], ...] = tuple(
            (int(p[0]), int(p[1])) for p in regions.get("modal_close_fallbacks", [[1243, 185], [1096, 181], [1203, 98]])
        )

    def _tap(self, x: int, y: int, delay: Optional[float] = None, fast: Optional[bool] = None) -> None:
        if self.dry_run:
            return
        tx, ty = self.humanizer.jitter_point(x, y, fast_mode=fast)
        self.adb.tap(tx, ty)
        self.humanizer.sleep(base_delay=delay, fast_mode=fast)

    def is_home(self, img: Optional[np.ndarray] = None) -> bool:
        if img is None:
            img = self.capture.grab()
        if is_screen_dimmed(img, baseline_v=self._base_v, ratio_thresh=self._dim_ratio, roi=self._lum_roi):
            return False
        for tmpl in self.templates.get_variants("lobby_tham_hiem"):
            if find_template(img, tmpl, threshold=0.72, roi=self._tham_hiem_roi) is not None:
                return True
        txt = self.ocr.normalize_vn(self.ocr.read_text(img, roi=self._right_banners_roi, upscale=1.5))
        return ("dau truong" in txt) or ("phieu luu" in txt)

    def is_reward_overlay(self, img: np.ndarray) -> bool:
        for tname in ("txt_tap_to_close", "txt_congrats_reward"):
            tmpl = self.templates.get(tname)
            if tmpl is not None and find_template(img, tmpl, threshold=0.70, roi=(340, 100, 940, 660)) is not None:
                return True
        top_txt = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(350, 0, 930, 90), upscale=2.0))
        if "chi tiet" in top_txt or "tiet tran" in top_txt:
            return True
        bot_txt = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(320, 615, 960, 715), upscale=2.0))
        return any(k in bot_txt for k in ("vung trong", "bat ky", "khoang trong", "de quay lai", "de dong", "tiep tuc"))

    def is_pick_reward_cards(self, img: np.ndarray) -> bool:
        bot_txt = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(360, 610, 920, 700), upscale=2.0))
        if any(k in bot_txt for k in ("vung trong", "bat ky", "de dong", "de quay lai", "tiep tuc")):
            return False
        if "chon phan" in bot_txt or "de chon" in bot_txt:
            return True
        hdr = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(340, 75, 940, 185), upscale=1.8))
        return "phan thuong" in hdr and "chien dau" in hdr

    def is_exit_confirm(self, img: np.ndarray) -> bool:
        txt = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(320, 200, 960, 500), upscale=1.6))
        return "thoat game" in txt or "thoat tro choi" in txt

    def is_disconnected(self, img: np.ndarray) -> bool:
        txt = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(320, 220, 960, 520), upscale=1.6))
        return "mat ket noi" in txt or "ket noi lai" in txt or "kiem tra mang" in txt

    def detect_state(self, img: Optional[np.ndarray] = None) -> ScreenState:
        if img is None:
            img = self.capture.grab()
        if self.is_home(img):
            return ScreenState.HOME
        if self.is_exit_confirm(img):
            return ScreenState.EXIT_CONFIRM
        if self.is_disconnected(img):
            return ScreenState.DISCONNECTED
        vao_tmpl = self.templates.get("btn_vao_game")
        if vao_tmpl is not None and find_template(img, vao_tmpl, 0.75, roi=(400, 480, 880, 680)) is not None:
            return ScreenState.LOGIN
        if self.is_reward_overlay(img) or self.is_pick_reward_cards(img):
            return ScreenState.RESULT
        bq_tmpl = self.templates.get("btn_bo_qua")
        if bq_tmpl is not None and find_template(img, bq_tmpl, 0.85, roi=(0, 280, 220, 480)) is not None:
            return ScreenState.COMBAT
        if not is_screen_dimmed(img, baseline_v=self._base_v, ratio_thresh=self._dim_ratio, roi=self._lum_roi):
            return ScreenState.MENU
        return ScreenState.UNKNOWN

    def dismiss_popups(self, max_steps: int = 4) -> None:
        if self.dry_run:
            return
        with self.humanizer.fast_section():
            for _ in range(max_steps):
                img = self.capture.grab()
                if self.is_pick_reward_cards(img):
                    self._tap(640, 420, delay=0.8)
                    continue
                if self.is_reward_overlay(img):
                    self._tap(640, 675, delay=0.55)
                    continue
                break

    @staticmethod
    def _has_bright_ui_back(img: np.ndarray) -> bool:
        ring = img[18:78, 32:94]
        hsv = cv2.cvtColor(ring, cv2.COLOR_BGR2HSV)
        px = int(np.count_nonzero(((hsv[:, :, 0] <= 22) | (hsv[:, :, 0] >= 165)) & (hsv[:, :, 1] >= 120) & (hsv[:, :, 2] >= 195)))
        return px > 420

    def go_home(self, max_steps: int = 18) -> bool:
        """Navigate cleanly back to idle Home across up to 18 nested modals/overlays."""
        if self.dry_run:
            return self.is_home(self.capture.grab())
        if not self.adb.is_game_foreground():
            self.adb.launch_game(wait_seconds=8.0)

        for step in range(max_steps):
            img = self.capture.grab()
            if self.is_home(img):
                return True

            if self.is_exit_confirm(img):
                cancel = self.templates.get("btn_huy_bo")
                if cancel is not None:
                    m = find_template(img, cancel, 0.72, roi=(320, 400, 660, 580))
                    if m is not None:
                        self._tap(m.x, m.y, delay=0.7)
                        continue
                self._tap(480, 490, delay=0.7)
                continue

            if self.is_disconnected(img):
                self._tap(640, 470, delay=2.0)
                continue

            vao_tmpl = self.templates.get("btn_vao_game")
            if vao_tmpl is not None and find_template(img, vao_tmpl, 0.75, roi=(400, 480, 880, 680)) is not None:
                self._tap(640, 580, delay=5.0)
                continue

            if self.is_pick_reward_cards(img):
                self._tap(640, 420, delay=0.9, fast=True)
                continue

            if self.is_reward_overlay(img):
                self._tap(640, 665, delay=0.65, fast=True)
                continue

            btn_mid_home = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(550, 520, 730, 580), upscale=1.8))
            if "giao dien" in btn_mid_home or "tro ve" in btn_mid_home:
                self._tap(640, 502, delay=1.1, fast=True)
                continue

            btn_home_txt = self.ocr.normalize_vn(self.ocr.read_text(img, roi=(160, 610, 405, 690), upscale=1.8))
            if "giao dien" in btn_home_txt or "tro ve" in btn_home_txt:
                self._tap(278, 648, delay=1.1, fast=True)
                continue

            handled = False
            for name, thresh, roi in (
                ("btn_bo_qua", 0.85, (0, 280, 220, 480)),
                ("btn_tro_ve", 0.75, (0, 0, 240, 140)),
                ("btn_tro_ve", 0.75, (420, 520, 860, 700)),
                ("btn_modal_cancel_x", 0.78, (150, 280, 320, 440)),
                ("btn_close_modal_pb", 0.72, (680, 40, 1265, 450)),
                ("btn_close_orange_x", 0.62, (700, 35, 1265, 280)),
                ("btn_close_circle_x", 0.72, (680, 40, 1265, 450)),
                ("btn_close_pokeball", 0.70, (680, 40, 1265, 450)),
                ("btn_back_orange", 0.72, (0, 0, 260, 140)),
            ):
                tmpl = self.templates.get(name)
                if tmpl is None:
                    continue
                m = find_template(img, tmpl, thresh, roi=roi)
                if m is not None:
                    self._tap(m.x, m.y, delay=0.7)
                    handled = True
                    break
            if handled:
                continue

            if self._has_bright_ui_back(img):
                self._tap(66, 42, delay=0.75)
                continue

            if step >= 2 and self._fallbacks:
                cx, cy = self._fallbacks[(step - 2) % len(self._fallbacks)]
                self._tap(cx, cy, delay=0.55, fast=True)

        return self.is_home(self.capture.grab())
