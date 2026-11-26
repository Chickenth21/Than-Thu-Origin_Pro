import logging
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

import cv2
import numpy as np

logger = logging.getLogger(__name__)

ROI = Tuple[int, int, int, int]  # (x1, y1, x2, y2)


@dataclass
class Match:
    x: int
    y: int
    score: float
    bbox: Tuple[int, int, int, int]


def load_image(path: str | Path) -> np.ndarray:
    """Unicode-safe image loader (required for paths like d:\\Thần Thú Origin)."""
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


def crop_template(src_path: str | Path, dst_path: str | Path, bbox: ROI) -> None:
    img = load_image(src_path)
    x1, y1, x2, y2 = bbox
    save_image(dst_path, img[y1:y2, x1:x2])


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
    candidates = sorted(
        [(float(res[y, x]), int(x), int(y)) for y, x in zip(ys, xs)],
        reverse=True,
    )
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
    """Detect circular red notification badges inside an ROI."""
    sub, ox, oy = _apply_roi(img, roi)
    hsv = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)
    mask1 = cv2.inRange(hsv, np.array([0, 165, 140]), np.array([8, 255, 255]))
    mask2 = cv2.inRange(hsv, np.array([170, 165, 140]), np.array([180, 255, 255]))
    mask = cv2.bitwise_or(mask1, mask2)
    kernel = np.ones((3, 3), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    dots: List[Tuple[int, int]] = []
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if area < min_area or area > max_area:
            continue
        x, y, w, h = cv2.boundingRect(cnt)
        ratio = w / max(1, h)
        if 0.65 <= ratio <= 1.45:
            dots.append((ox + x + w // 2, oy + y + h // 2))
    dots.sort(key=lambda pt: (pt[1], pt[0]))
    return dots


def has_diamond_cost_prompt(
    img: np.ndarray,
    diamond_tmpl: Optional[np.ndarray],
    threshold: float = 0.76,
    roi: ROI = (220, 140, 1060, 680),
) -> bool:
    """
    Safety guard: check whether a dialog or action button contains the blue Diamond icon
    to prevent accidental Diamond spending.
    """
    if diamond_tmpl is not None:
        m = find_template(img, diamond_tmpl, threshold=threshold, roi=roi)
        if m is not None:
            logger.warning("[SAFETY] Phát hiện biểu tượng Kim Cương tại (%d, %d) score=%.3f", m.x, m.y, m.score)
            return True
    return False


def is_stone_enough_in_source(
    img: np.ndarray,
    roi: ROI = (340, 200, 490, 248),
) -> bool:
    """
    In 'Nhận (Cách nhận)' popup, 'Có: X/185' turns GREEN when X >= required,
    and stays RED when X < required. Return True when GREEN dominates RED.
    """
    sub, _, _ = _apply_roi(img, roi)
    hsv = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)
    green_mask = cv2.inRange(hsv, np.array([38, 120, 100]), np.array([85, 255, 255]))
    red_mask1 = cv2.inRange(hsv, np.array([0, 140, 120]), np.array([10, 255, 255]))
    red_mask2 = cv2.inRange(hsv, np.array([168, 140, 120]), np.array([180, 255, 255]))
    green_cnt = int(cv2.countNonZero(green_mask))
    red_cnt = int(cv2.countNonZero(cv2.bitwise_or(red_mask1, red_mask2)))
    logger.debug("Kiểm tra đủ đá: green=%d, red=%d", green_cnt, red_cnt)
    return green_cnt >= 25 and green_cnt > red_cnt * 2


def evaluate_nurture_result(
    img: np.ndarray,
    roi: ROI = (735, 195, 815, 490),
) -> bool:
    """
    In Pocket -> Bồi dưỡng (Thường), positive deltas (+N) render in bright GREEN,
    negative deltas (-N) render in RED inside the stat-text rows above each orange bar.
    Only approve 'Lưu' when green_cnt > red_cnt * 1.2 (net positive roll).
    """
    row_ys = [(200, 226), (265, 291), (330, 356), (395, 421), (460, 486)]
    green_cnt = 0
    red_cnt = 0
    x1, _, x2, _ = roi
    for y1, y2 in row_ys:
        strip = img[y1:y2, x1:x2]
        hsv = cv2.cvtColor(strip, cv2.COLOR_BGR2HSV)
        g = cv2.inRange(hsv, np.array([40, 120, 100]), np.array([85, 255, 255]))
        r1 = cv2.inRange(hsv, np.array([0, 150, 130]), np.array([8, 255, 255]))
        r2 = cv2.inRange(hsv, np.array([170, 150, 130]), np.array([180, 255, 255]))
        green_cnt += int(cv2.countNonZero(g))
        red_cnt += int(cv2.countNonZero(cv2.bitwise_or(r1, r2)))
    keep = green_cnt >= 20 and green_cnt >= red_cnt * 1.2
    logger.info("Đánh giá Bồi dưỡng: green=%d, red=%d -> %s", green_cnt, red_cnt, "LƯU" if keep else "HỦY")
    return keep


def is_orange_btn(img: np.ndarray, x: int, y: int) -> bool:
    """Return True when (x, y) sits inside an active orange/coral action button."""
    patch = img[max(0, y - 16):min(720, y + 16), max(0, x - 45):min(1280, x + 45)]
    if patch.size == 0:
        return False
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    orange = ((hsv[:, :, 0] <= 20) | (hsv[:, :, 0] >= 170)) & (hsv[:, :, 1] >= 120) & (hsv[:, :, 2] >= 160)
    return int(np.count_nonzero(orange)) > 550


def is_green_btn(img: np.ndarray, x: int, y: int) -> bool:
    """Return True when (x, y) sits inside an active green/teal button."""
    patch = img[max(0, y - 16):min(720, y + 16), max(0, x - 45):min(1280, x + 45)]
    if patch.size == 0:
        return False
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    green = (hsv[:, :, 0] >= 35) & (hsv[:, :, 0] <= 88) & (hsv[:, :, 1] >= 90) & (hsv[:, :, 2] >= 100)
    return int(np.count_nonzero(green)) > 500


def is_grey_btn(img: np.ndarray, x: int, y: int) -> bool:
    """Return True when (x, y) is a disabled/already-claimed grey button."""
    patch = img[max(0, y - 16):min(720, y + 16), max(0, x - 45):min(1280, x + 45)]
    if patch.size == 0:
        return False
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    grey = (hsv[:, :, 1] <= 45) & (hsv[:, :, 2] >= 90) & (hsv[:, :, 2] <= 215)
    return int(np.count_nonzero(grey)) > 1200


def find_orange_buttons(
    img: np.ndarray,
    roi: Optional[ROI] = None,
    min_area: int = 1200,
) -> List[Match]:
    """Detect active orange button blobs inside ROI, sorted top-to-bottom, left-to-right."""
    sub, ox, oy = _apply_roi(img, roi)
    if sub.size == 0:
        return []
    hsv = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)
    mask = (
        ((hsv[:, :, 0] >= 3) & (hsv[:, :, 0] <= 20))
        & (hsv[:, :, 1] >= 120)
        & (hsv[:, :, 2] >= 175)
    ).astype(np.uint8)
    kernel = np.ones((3, 3), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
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


def is_paid_prompt(
    img: np.ndarray,
    diamond_tmpls: List[Optional[np.ndarray]],
    ocr=None,
    roi: ROI = (220, 140, 1060, 680),
    thresh: float = 0.75,
) -> bool:
    """Combine Diamond icon template matching with optional OCR paid-keyword check."""
    for tmpl in diamond_tmpls:
        if has_diamond_cost_prompt(img, tmpl, threshold=thresh, roi=roi):
            return True
    if ocr is not None:
        txt = ocr.read_text(img, roi=roi, upscale=1.8)
        if ocr.has_paid_keyword(txt):
            logger.warning("[SAFETY] OCR phát hiện từ khóa trả phí trong vùng %s: %r", roi, txt)
            return True
    return False

