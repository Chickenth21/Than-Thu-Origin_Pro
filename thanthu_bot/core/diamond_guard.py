from __future__ import annotations

import logging
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

import cv2
import numpy as np

from .ocr_engine import RapidOcrPool
from .state_manager import StateManager
from .vision import ROI, TemplateLibrary, find_template

logger = logging.getLogger(__name__)


class DiamondGuard:
    """
    3-Layer Diamond, FXu, and Event-Ticket Protection:
    - Layer 1 (Pre-click): inspects ONLY inside button bbox + 40px header strip above button
      (never bleeds left into reward columns).
    - Whitelist/Blacklist: Generic Red-Dot Claimer only approves safe free claim labels
      and hard-blocks ticket/exchange labels (`doi`, `quay`, `rut`, `mua`, `fxu`, `phat`).
    - Layer 2 (Post-click): ignores free reward overlays (`Nhấp vùng trống`); stops immediately
      only when an actual spend/purchase confirmation dialog opens.
    - Layer 3 (Ledger): double-read Diamond check at idle Home with `K`-tier rounding awareness
      (`0 KC` tolerance on sub-10k full-digit accounts -> true 1-KC leak detection).
    """

    def __init__(
        self,
        templates: TemplateLibrary,
        ocr: RapidOcrPool,
        state: StateManager,
        spend_policy: Dict[str, Any],
        events_registry: Dict[str, Any],
        incidents_dir: Path,
        match_thresh: float = 0.75,
        on_alert: Optional[Callable[[str, Optional[str]], None]] = None,
    ) -> None:
        self.templates = templates
        self.ocr = ocr
        self.state = state
        self.spend_policy = spend_policy
        self.events_registry = events_registry
        self.incidents_dir = incidents_dir
        self.match_thresh = match_thresh
        self.on_alert = on_alert

        self.whitelist = tuple(events_registry.get("generic_whitelist", ("nhan", "nhan tat", "nhan nhanh", "dung", "mo")))
        self.blacklist = tuple(events_registry.get("generic_blacklist", ("doi", "trao doi", "rut", "quay", "den", "mua", "fxu", "nap", "phat")))
        self.post_spend_kws = tuple(
            events_registry.get(
                "post_click_spend_keywords",
                ("tieu hao", "xac nhan mua", "khong du", "nap them", "fxu", "vnd", "mo khoa", "gia han"),
            )
        )

    def _diamond_tmpls(self) -> list[np.ndarray]:
        out: list[np.ndarray] = []
        for k in ("icon_diamond_cost", "icon_diamond_top", "icon_diamond_aether"):
            t = self.templates.get(k)
            if t is not None:
                out.append(t)
        return out

    @staticmethod
    def _has_blue_diamond_hsv(patch: np.ndarray) -> bool:
        if patch.size == 0:
            return False
        hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
        blue_px = int(
            np.count_nonzero((hsv[:, :, 0] >= 86) & (hsv[:, :, 0] <= 132) & (hsv[:, :, 1] >= 75) & (hsv[:, :, 2] >= 110))
        )
        return blue_px >= 12

    def has_paid_keyword_in_cost_area(self, text: str) -> bool:
        norm = self.ocr.normalize_vn(text)
        if not norm:
            return False
        if re.search(r"\b\d+\s*(kc|fxu|vnd)\b", norm):
            return True
        return any(kw in norm for kw in ("fxu", "vnd", "tieu hao", "nap", "mua", "mo khoa", "gia han", "phat", "kc"))

    def has_diamond_or_fxu_only(self, text: str) -> bool:
        """Check strictly for Diamond/FXu/real-money indicators without rejecting the generic word 'mua' (e.g., Gold buy modals)."""
        norm = self.ocr.normalize_vn(text)
        if not norm:
            return False
        if re.search(r"\b\d+\s*(kc|fxu|vnd)\b", norm):
            return True
        if re.search(r"\bkc\b", norm):
            return True
        return any(kw in norm for kw in ("fxu", "vnd", "kim cuong", "nap", "mo khoa", "gia han"))

    def is_paid_button(self, img: np.ndarray, bbox: ROI) -> bool:
        """Layer 1: localized check inside button pill + 40px header strip above it."""
        bx1, by1, bx2, by2 = bbox
        btn_roi = (max(0, bx1 - 6), max(0, by1 - 6), min(1280, bx2 + 6), min(720, by2 + 6))
        above_y1 = max(0, by1 - 40)
        # On Formation screens, the blue '18+' rating badge sits at (1085, 515, 1245, 582) above Thử thách
        if bx1 >= 1000 and by1 >= 580:
            above_y1 = max(586, by1 - 24)
        above_roi = (max(0, bx1 - 4), above_y1, min(1280, bx2 + 4), min(720, by1 + 2))

        for roi in (btn_roi, above_roi):
            for tmpl in self._diamond_tmpls():
                if find_template(img, tmpl, threshold=self.match_thresh, roi=roi) is not None:
                    return True
            patch = img[roi[1]:roi[3], roi[0]:roi[2]]
            if self._has_blue_diamond_hsv(patch):
                return True
            txt = self.ocr.read_text(img, roi=roi, upscale=1.8)
            if self.has_paid_keyword_in_cost_area(txt):
                return True
        return False

    def has_paid_marker(
        self,
        img: np.ndarray,
        roi: ROI,
        check_ocr: bool = True,
        check_blue_hsv: bool = True,
    ) -> bool:
        """Localized strict check inside `roi`. Blue HSV only runs on small button-sized ROIs (<=240x120)."""
        x1, y1, x2, y2 = roi
        bounded: ROI = (max(0, x1), max(0, y1), min(1280, x2), min(720, y2))
        if bounded[2] <= bounded[0] or bounded[3] <= bounded[1]:
            return False
        for tmpl in self._diamond_tmpls():
            if find_template(img, tmpl, threshold=self.match_thresh, roi=bounded) is not None:
                return True
        rw, rh = bounded[2] - bounded[0], bounded[3] - bounded[1]
        if check_blue_hsv and rw <= 240 and rh <= 120:
            patch = img[bounded[1]:bounded[3], bounded[0]:bounded[2]]
            if self._has_blue_diamond_hsv(patch):
                return True
        if check_ocr:
            txt = self.ocr.read_text(img, roi=bounded, upscale=1.7)
            if self.has_paid_keyword_in_cost_area(txt):
                return True
        return False

    def is_safe_generic_claim(self, button_label: str, extra_blacklist: Tuple[str, ...] = ()) -> bool:
        """Whitelist guard for Generic Red-Dot Claimer so free claims run while Đổi/Quay/Mua stay blocked."""
        norm = self.ocr.normalize_vn(button_label)
        if not norm:
            return False
        blocked = self.blacklist + tuple(extra_blacklist)
        if any(bk in norm for bk in blocked):
            return False
        return any(wk in norm for wk in self.whitelist)

    def post_click_spend_prompt(
        self,
        img: np.ndarray,
        is_reward_overlay_fn: Callable[[np.ndarray], bool],
        modal_roi: ROI = (340, 210, 940, 520),
    ) -> Optional[str]:
        """Layer 2: skip reward overlays & quest text ('tieu hao 300 the luc'); return trigger text only on real spend dialogs."""
        if is_reward_overlay_fn(img):
            return None
        modal_txt = self.ocr.normalize_vn(self.ocr.read_text(img, roi=modal_roi, upscale=1.6))
        if not modal_txt:
            return None
        cleaned_txt = re.sub(
            r"tieu\s*hao[^.,;\n]{0,25}(?:the\s*luc|nang\s*luong|vang)",
            "",
            modal_txt,
        ).strip()
        hard_kws = tuple(pk for pk in self.post_spend_kws if pk != "tieu hao")
        if any(pk in cleaned_txt for pk in hard_kws):
            return modal_txt
        if "tieu hao" in cleaned_txt:
            has_currency_or_confirm = any(
                k in cleaned_txt for k in ("kc", "kim cuong", "xac nhan", "mua", "dong y")
            )
            if has_currency_or_confirm or self.has_paid_marker(img, modal_roi, check_ocr=False):
                return modal_txt
        return None

    def read_diamonds_stable(
        self,
        capture_fn: Callable[[], np.ndarray],
        rois: Optional[Dict[str, list[int]]] = None,
        delay_sec: float = 0.3,
        max_tries: int = 4,
    ) -> Tuple[Optional[float], str]:
        """Layer 3 helper: double-read Diamonds at Home until two consecutive reads match."""
        prev_val: Optional[float] = None
        prev_raw = ""
        for _ in range(max_tries):
            res = self.ocr.read_top_resources(capture_fn(), rois=rois)
            cur_val = res.get("diamonds")
            cur_raw = str(res.get("diamonds_raw", ""))
            v_num = float(cur_val) if isinstance(cur_val, (int, float)) else None
            if prev_val is not None and v_num is not None and abs(prev_val - v_num) <= 1.0:
                return v_num, cur_raw
            prev_val, prev_raw = v_num, cur_raw
            time.sleep(delay_sec)
        return prev_val, prev_raw

    @staticmethod
    def display_rounding_tolerance(value: Optional[float], raw_str: str) -> float:
        """
        Sub-10,000 KC displays exact units (`0.0` tolerance -> detects 1-KC leaks!).
        Compact `K` displays step by `10` (`xx.xxK` -> tolerance `15.0`) or `100` (`xx.xK` -> tolerance `105.0`).
        """
        raw_l = (raw_str or "").lower()
        if "k" in raw_l:
            if re.search(r"\.\d\s*k", raw_l):
                return 105.0
            return 15.0
        if "m" in raw_l:
            return 10_050.0
        if value is not None and value < 10_000:
            return 0.0
        return 15.0

    def module_allowed_limit(self, module_name: str, override_allowed: Optional[float] = None) -> float:
        if override_allowed is not None:
            return float(override_allowed)
        limits = self.spend_policy.get("module_limits_kc", {})
        if module_name in limits:
            return float(limits[module_name])
        return float(self.spend_policy.get("default_module_max_kc", 0.0))

    def verify_module_spend(
        self,
        module_name: str,
        before_val: Optional[float],
        before_raw: str,
        after_val: Optional[float],
        after_raw: str,
        evidence_img: Optional[np.ndarray],
        allowed_kc: Optional[float] = None,
    ) -> bool:
        """
        Compare before/after Diamonds against policy limit + display rounding step.
        On breach: saves screenshot, locks module for today, and emits alert.
        """
        if after_val is not None:
            self.state.update_last_known_diamonds(after_val, after_raw)

        if before_val is None or after_val is None:
            return True

        limit = self.module_allowed_limit(module_name, override_allowed=allowed_kc)
        rounding = max(
            self.display_rounding_tolerance(before_val, before_raw),
            self.display_rounding_tolerance(after_val, after_raw),
        )
        max_drop = limit + rounding
        actual_drop = before_val - after_val
        if actual_drop > max_drop:
            img_path = self.state.record_diamond_incident(
                module=module_name,
                before=before_val,
                after=after_val,
                allowed_spend=limit,
                img=evidence_img,
                incidents_dir=self.incidents_dir,
                raw_before=before_raw,
                raw_after=after_raw,
            )
            self.state.lock_module_today(module_name, reason=f"diamond_drop_{actual_drop:.1f}_limit_{limit:.1f}")
            msg = (
                f"[DIAMOND ALERT][{module_name}] KC giảm {actual_drop:.0f} "
                f"({before_raw or before_val} -> {after_raw or after_val}, giới hạn {limit:.0f} KC). Đã khóa module trong ngày."
            )
            logger.error(msg)
            if self.on_alert is not None:
                self.on_alert(msg, img_path or None)
            return False
        return True
