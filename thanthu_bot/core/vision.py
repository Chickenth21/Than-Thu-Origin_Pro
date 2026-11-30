from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

logger = logging.getLogger(__name__)

ROI = Tuple[int, int, int, int]  # (x1, y1, x2, y2)


@dataclass
class Match:
    x: int
    y: int
    score: float
    bbox: ROI


def load_image(path: str | Path) -> np.ndarray:
    """Unicode-safe image loader (mandatory for paths with Vietnamese characters)."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Không tìm thấy file ảnh: {p}")
    data = np.fromfile(str(p), np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"Không thể decode ảnh: {p}")
    return img


def save_image(path: str | Path, img: np.ndarray) -> None:
    """Unicode-safe image saver."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        raise ValueError(f"Không thể encode PNG cho: {p}")
    buf.tofile(str(p))


class TemplateLibrary:
    """Loads PNG templates organized under `templates/common`, `templates/day`, and `templates/night`."""

    def __init__(self, templates_root: Path) -> None:
        self.root = templates_root
        self.common: Dict[str, np.ndarray] = self._load_dir(templates_root / "common")
        self.day: Dict[str, np.ndarray] = self._load_dir(templates_root / "day")
        self.night: Dict[str, np.ndarray] = self._load_dir(templates_root / "night")
        logger.info(
            "TemplateLibrary nạp %d common, %d day, %d night.",
            len(self.common),
            len(self.day),
            len(self.night),
        )

    @staticmethod
    def _load_dir(folder: Path) -> Dict[str, np.ndarray]:
        items: Dict[str, np.ndarray] = {}
        if not folder.exists():
            return items
        for p in sorted(folder.glob("*.png")):
            try:
                items[p.stem] = load_image(p)
            except Exception as exc:
                logger.warning("Bỏ qua template lỗi %s: %s", p, exc)
        return items

    def get(self, name: str) -> Optional[np.ndarray]:
        for store in (self.common, self.day, self.night):
            tmpl = store.get(name)
            if tmpl is not None:
                return tmpl
        return None

    def get_variants(self, name: str) -> List[np.ndarray]:
        out: List[np.ndarray] = []
        for store in (self.common, self.day, self.night):
            if name in store:
                out.append(store[name])
        return out


def _apply_roi(img: np.ndarray, roi: Optional[ROI]) -> Tuple[np.ndarray, int, int]:
    if roi is None:
        return img, 0, 0
    x1, y1, x2, y2 = roi
    h, w = img.shape[:2]
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(w, x2), min(h, y2)
    return img[y1:y2, x1:x2], x1, y1


def find_template(
    img: np.ndarray,
    tmpl: np.ndarray,
    threshold: float = 0.80,
    roi: Optional[ROI] = None,
) -> Optional[Match]:
    sub, ox, oy = _apply_roi(img, roi)
    th, tw = tmpl.shape[:2]
    sh, sw = sub.shape[:2]
    if sh < th or sw < tw:
        return None
    res = cv2.matchTemplate(sub, tmpl, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, max_loc = cv2.minMaxLoc(res)
    if max_val < threshold:
        return None
    x1 = ox + max_loc[0]
    y1 = oy + max_loc[1]
    return Match(
        x=x1 + tw // 2,
        y=y1 + th // 2,
        score=float(max_val),
        bbox=(x1, y1, x1 + tw, y1 + th),
    )


def find_all_templates(
    img: np.ndarray,
    tmpl: np.ndarray,
    threshold: float = 0.80,
    roi: Optional[ROI] = None,
    min_dist: int = 24,
) -> List[Match]:
    sub, ox, oy = _apply_roi(img, roi)
    th, tw = tmpl.shape[:2]
    sh, sw = sub.shape[:2]
    if sh < th or sw < tw:
        return []
    res = cv2.matchTemplate(sub, tmpl, cv2.TM_CCOEFF_NORMED)
    ys, xs = np.where(res >= threshold)
    candidates = sorted([(float(res[y, x]), int(x), int(y)) for y, x in zip(ys, xs)], reverse=True)
    matches: List[Match] = []
    for score, lx, ly in candidates:
        cx = ox + lx + tw // 2
        cy = oy + ly + th // 2
        if any(abs(cx - m.x) < min_dist and abs(cy - m.y) < min_dist for m in matches):
            continue
        matches.append(Match(x=cx, y=cy, score=score, bbox=(ox + lx, oy + ly, ox + lx + tw, oy + ly + th)))
    return matches


def find_red_dots(
    img: np.ndarray,
    roi: Optional[ROI] = None,
    min_area: int = 45,
    max_area: int = 650,
) -> List[Tuple[int, int]]:
    sub, ox, oy = _apply_roi(img, roi)
    if sub.size == 0:
        return []
    hsv = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)
    mask1 = cv2.inRange(hsv, np.array([0, 165, 140]), np.array([8, 255, 255]))
    mask2 = cv2.inRange(hsv, np.array([170, 165, 140]), np.array([180, 255, 255]))
    mask = cv2.bitwise_or(mask1, mask2)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    dots: List[Tuple[int, int]] = []
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if area < min_area or area > max_area:
            continue
        x, y, w, h = cv2.boundingRect(cnt)
        if 0.65 <= (w / max(1, h)) <= 1.45:
            dots.append((ox + x + w // 2, oy + y + h // 2))
    dots.sort(key=lambda pt: (pt[1], pt[0]))
    return dots


def find_orange_buttons(
    img: np.ndarray,
    roi: Optional[ROI] = None,
    min_area: int = 900,
) -> List[Match]:
    sub, ox, oy = _apply_roi(img, roi)
    if sub.size == 0:
        return []
    hsv = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)
    mask = (
        ((hsv[:, :, 0] >= 3) & (hsv[:, :, 0] <= 20))
        & (hsv[:, :, 1] >= 120)
        & (hsv[:, :, 2] >= 175)
    ).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, _, stats, centroids = cv2.connectedComponentsWithStats(mask)
    matches: List[Match] = []
    for i in range(1, n):
        area = int(stats[i, cv2.CC_STAT_AREA])
        if area < min_area:
            continue
        x = ox + int(stats[i, cv2.CC_STAT_LEFT])
        y = oy + int(stats[i, cv2.CC_STAT_TOP])
        w = int(stats[i, cv2.CC_STAT_WIDTH])
        h = int(stats[i, cv2.CC_STAT_HEIGHT])
        cx = ox + int(centroids[i][0])
        cy = oy + int(centroids[i][1])
        matches.append(Match(x=cx, y=cy, score=float(area), bbox=(x, y, x + w, y + h)))
    matches.sort(key=lambda m: (m.y // 25, m.x))
    return matches


def find_claim_buttons(
    img: np.ndarray,
    roi: Optional[ROI] = None,
    min_area: int = 900,
    include_yellow: bool = True,
    include_green: bool = True,
) -> List[Match]:
    """Detect active orange, yellow/gold, and green claim buttons inside ROI."""
    sub, ox, oy = _apply_roi(img, roi)
    if sub.size == 0:
        return []
    hsv = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)
    mask = (((hsv[:, :, 0] <= 22) | (hsv[:, :, 0] >= 170)) & (hsv[:, :, 1] >= 115) & (hsv[:, :, 2] >= 165))
    if include_yellow:
        mask = mask | ((hsv[:, :, 0] >= 20) & (hsv[:, :, 0] <= 38) & (hsv[:, :, 1] >= 130) & (hsv[:, :, 2] >= 180))
    if include_green:
        mask = mask | ((hsv[:, :, 0] >= 38) & (hsv[:, :, 0] <= 86) & (hsv[:, :, 1] >= 95) & (hsv[:, :, 2] >= 130))

    bin_mask = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, _, stats, centroids = cv2.connectedComponentsWithStats(bin_mask)
    raw: List[Match] = []
    for i in range(1, n):
        area = int(stats[i, cv2.CC_STAT_AREA])
        if area < min_area:
            continue
        x = ox + int(stats[i, cv2.CC_STAT_LEFT])
        y = oy + int(stats[i, cv2.CC_STAT_TOP])
        w = int(stats[i, cv2.CC_STAT_WIDTH])
        h = int(stats[i, cv2.CC_STAT_HEIGHT])
        cx = ox + int(centroids[i][0])
        cy = oy + int(centroids[i][1])
        raw.append(Match(x=cx, y=cy, score=float(area), bbox=(x, y, x + w, y + h)))
    raw.sort(key=lambda m: -m.score)
    deduped: List[Match] = []
    for m in raw:
        if any(abs(m.x - kept.x) < 28 and abs(m.y - kept.y) < 28 for kept in deduped):
            continue
        deduped.append(m)
    deduped.sort(key=lambda m: (m.y // 25, m.x))
    return deduped


def is_orange_btn(img: np.ndarray, x: int, y: int) -> bool:
    patch = img[max(0, y - 16):min(720, y + 16), max(0, x - 45):min(1280, x + 45)]
    if patch.size == 0:
        return False
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    orange = ((hsv[:, :, 0] <= 20) | (hsv[:, :, 0] >= 170)) & (hsv[:, :, 1] >= 120) & (hsv[:, :, 2] >= 160)
    return int(np.count_nonzero(orange)) > 550


def is_green_btn(img: np.ndarray, x: int, y: int) -> bool:
    patch = img[max(0, y - 16):min(720, y + 16), max(0, x - 45):min(1280, x + 45)]
    if patch.size == 0:
        return False
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    green = (hsv[:, :, 0] >= 35) & (hsv[:, :, 0] <= 88) & (hsv[:, :, 1] >= 90) & (hsv[:, :, 2] >= 100)
    return int(np.count_nonzero(green)) > 500


def measure_topbar_peak_v(img: np.ndarray, roi: ROI = (735, 10, 1225, 52)) -> float:
    """
    Measure 90th-percentile Value (brightness) on the top-bar resource text/icons.
    Invariant across Day and Night lobbies (~235-245), dropping sharply (~115-130) when a modal dims the screen.
    """
    sub, _, _ = _apply_roi(img, roi)
    if sub.size == 0:
        return 0.0
    hsv = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)
    return float(np.percentile(hsv[:, :, 2], 90))


def is_screen_dimmed(
    img: np.ndarray,
    baseline_v: float = 238.0,
    ratio_thresh: float = 0.65,
    roi: ROI = (735, 10, 1225, 52),
) -> bool:
    peak_v = measure_topbar_peak_v(img, roi=roi)
    return (peak_v / max(1.0, baseline_v)) < ratio_thresh


def frame_similarity(img_a: np.ndarray, img_b: np.ndarray) -> float:
    """Fast structural similarity [0..1] on downscaled grayscale thumbnails for Watchdog freeze checks."""
    ga = cv2.cvtColor(cv2.resize(img_a, (160, 90)), cv2.COLOR_BGR2GRAY)
    gb = cv2.cvtColor(cv2.resize(img_b, (160, 90)), cv2.COLOR_BGR2GRAY)
    diff = float(np.mean(np.abs(ga.astype(np.float32) - gb.astype(np.float32))))
    return max(0.0, 1.0 - diff / 255.0)


def is_stone_enough_in_source(
    img: np.ndarray,
    roi: ROI = (340, 200, 490, 248),
) -> bool:
    """
    In breakthrough source popup ('Có: X/185'), text turns GREEN when X >= required
    and stays RED while below threshold.
    """
    sub, _, _ = _apply_roi(img, roi)
    if sub.size == 0:
        return False
    hsv = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)
    green_mask = cv2.inRange(hsv, np.array([38, 120, 100]), np.array([85, 255, 255]))
    red_mask1 = cv2.inRange(hsv, np.array([0, 140, 120]), np.array([10, 255, 255]))
    red_mask2 = cv2.inRange(hsv, np.array([168, 140, 120]), np.array([180, 255, 255]))
    green_cnt = int(cv2.countNonZero(green_mask))
    red_cnt = int(cv2.countNonZero(cv2.bitwise_or(red_mask1, red_mask2)))
    return green_cnt >= 25 and green_cnt > red_cnt * 2


def evaluate_nurture_result(img: np.ndarray, roi: ROI = (680, 210, 1130, 565)) -> bool:
    """
    Evaluate Bồi dưỡng stat delta table: return True when net green (+) gains
    outweigh/match red (-) losses.
    """
    sub, _, _ = _apply_roi(img, roi)
    if sub.size == 0:
        return False
    hsv = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)
    green_mask = cv2.inRange(hsv, np.array([38, 110, 100]), np.array([85, 255, 255]))
    red1 = cv2.inRange(hsv, np.array([0, 130, 110]), np.array([10, 255, 255]))
    red2 = cv2.inRange(hsv, np.array([168, 130, 110]), np.array([180, 255, 255]))
    green_cnt = int(cv2.countNonZero(green_mask))
    red_cnt = int(cv2.countNonZero(cv2.bitwise_or(red1, red2)))
    return green_cnt >= 20 and green_cnt >= red_cnt


def classify_lucky_flip_tile(
    img: np.ndarray,
    cx: int,
    cy: int,
    half_w: int = 44,
    half_h: int = 44,
) -> str:
    """
    Classify a Lucky Flip (Lật May Mắn) 4x4 tile by brightness & gold glow:
    - 'prize_hit': bright glowing reward border/icon (`bright_gold_px >= 90`)
    - 'empty': darkened empty flipped slot (`mean_v < 75`)
    - 'unflipped': covered uniform mystery card back
    """
    sub, _, _ = _apply_roi(img, (cx - half_w, cy - half_h, cx + half_w, cy + half_h))
    if sub.size == 0:
        return "unflipped"
    hsv = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)
    mean_v = float(np.mean(hsv[:, :, 2]))
    bright_gold_px = int(
        np.count_nonzero(
            (hsv[:, :, 0] >= 15) & (hsv[:, :, 0] <= 36) & (hsv[:, :, 1] >= 120) & (hsv[:, :, 2] >= 185)
        )
    )
    if bright_gold_px >= 90:
        return "prize_hit"
    if mean_v < 75.0:
        return "empty"
    return "unflipped"
