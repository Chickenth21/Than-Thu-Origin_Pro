from __future__ import annotations

import gc
import logging
import queue
import re
import unicodedata
from contextlib import contextmanager
from typing import Dict, Iterator, List, Optional, Tuple

import cv2
import numpy as np

from .vision import find_red_dots

logger = logging.getLogger(__name__)

ROI = Tuple[int, int, int, int]


class RapidOcrPool:
    """
    Bounded pool of 1-thread low-mem RapidOCR ONNX engines for Multi-Instance safety:
    - Holds `num_workers` independent RapidOCR sessions inside a Queue.
    - Callers acquire a worker ONLY for a single inference (`with self._acquire() as engine:`),
      never locking across full horizontal scan loops.
    """

    def __init__(self, num_workers: int = 1) -> None:
        self.num_workers = max(1, int(num_workers))
        self._pool: queue.Queue = queue.Queue(maxsize=self.num_workers)
        self._init_workers()

    def _init_workers(self) -> None:
        import onnxruntime as ort  # type: ignore
        import rapidocr_onnxruntime.utils as ru  # type: ignore
        from rapidocr_onnxruntime import RapidOCR  # type: ignore

        _orig_so = ort.SessionOptions

        def _low_mem_so():
            s = _orig_so()
            s.intra_op_num_threads = 1
            s.inter_op_num_threads = 1
            s.enable_mem_pattern = False
            s.enable_cpu_mem_arena = False
            return s

        try:
            ort.SessionOptions = _low_mem_so  # type: ignore[misc]
            ru.SessionOptions = _low_mem_so  # type: ignore[attr-defined]
            for _ in range(self.num_workers):
                engine = RapidOCR(
                    use_cls=False,
                    det_model_path="",
                    det_limit_type="max",
                    det_limit_side_len=640,
                )
                self._pool.put(engine)
        finally:
            ort.SessionOptions = _orig_so  # type: ignore[misc]
            ru.SessionOptions = _orig_so  # type: ignore[attr-defined]

        logger.info("RapidOcrPool khởi tạo %d worker(s) (1-thread ONNX, det_limit_type=max).", self.num_workers)

    @contextmanager
    def _acquire(self) -> Iterator[object]:
        engine = self._pool.get()
        try:
            yield engine
        finally:
            self._pool.put(engine)

    @staticmethod
    def normalize_vn(text: str) -> str:
        if not text:
            return ""
        text = text.replace("đ", "d").replace("Đ", "D")
        decomposed = unicodedata.normalize("NFKD", text)
        stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
        return re.sub(r"\s+", " ", stripped).strip().lower()

    @staticmethod
    def _crop(img: np.ndarray, roi: Optional[ROI], upscale: float = 2.0) -> np.ndarray:
        if roi is not None:
            x1, y1, x2, y2 = roi
            h, w = img.shape[:2]
            sub = img[max(0, y1):min(h, y2), max(0, x1):min(w, x2)]
        else:
            sub = img
        if sub.size == 0:
            return sub
        if upscale and upscale > 1.05:
            max_dim = max(sub.shape[0], sub.shape[1])
            eff_scale = min(float(upscale), 960.0 / float(max(1, max_dim)))
            if eff_scale > 1.05:
                sub = cv2.resize(sub, None, fx=eff_scale, fy=eff_scale, interpolation=cv2.INTER_CUBIC)
        return sub

    def read_lines(self, img: np.ndarray, roi: Optional[ROI] = None, upscale: float = 2.0) -> List[str]:
        crop = self._crop(img, roi, upscale=upscale)
        if crop.size == 0:
            return []
        try:
            with self._acquire() as engine:
                res, _ = engine(crop, use_cls=False)
            if not res:
                return []
            return [str(item[1]).strip() for item in res if len(item) >= 2 and item[1]]
        except (Exception, MemoryError) as exc:
            logger.warning("RapidOCR lỗi trên crop: %s", exc)
            gc.collect()
            return []

    def read_text(self, img: np.ndarray, roi: Optional[ROI] = None, upscale: float = 2.0) -> str:
        return " ".join(self.read_lines(img, roi=roi, upscale=upscale)).strip()

    @staticmethod
    def parse_compact_number(text: str) -> Optional[float]:
        if not text:
            return None
        s = text.strip().replace(",", "").replace(" ", "")
        s = re.sub(r"\.+", ".", s)
        if "/" in s:
            s = s.split("/", 1)[0]
        m = re.search(r"(\d+(?:\.\d+)?)([kKmMbB]?)", s)
        if not m:
            return None
        val = float(m.group(1))
        unit = m.group(2).lower()
        if unit == "k":
            val *= 1_000.0
        elif unit == "m":
            val *= 1_000_000.0
        elif unit == "b":
            val *= 1_000_000_000.0
        return val

    @staticmethod
    def parse_fraction(text: str) -> Tuple[Optional[int], Optional[int]]:
        if not text:
            return None, None
        s = text.strip().replace(",", "").replace(" ", "")
        m = re.search(r"(\d+)[/\\|]+(\d+)", s)
        if not m:
            return None, None
        return int(m.group(1)), int(m.group(2))

    def read_top_resources(self, img: np.ndarray, rois: Optional[Dict[str, List[int]]] = None) -> Dict[str, Optional[float] | str]:
        """Read Gold, Diamonds, and Stamina from top resource bar with multi-scale retry for K/M."""
        g_roi = tuple(rois["top_bar_gold"]) if rois and "top_bar_gold" in rois else (730, 10, 852, 52)
        d_roi = tuple(rois["top_bar_diamonds"]) if rois and "top_bar_diamonds" in rois else (910, 10, 1038, 52)
        s_roi = tuple(rois["top_bar_stamina"]) if rois and "top_bar_stamina" in rois else (1115, 10, 1222, 52)

        gold_txt = self.read_text(img, roi=g_roi, upscale=2.5)
        diam_txt = self.read_text(img, roi=d_roi, upscale=2.0)
        stam_txt = self.read_text(img, roi=s_roi, upscale=2.5)
        gold_val = self.parse_compact_number(gold_txt)
        diam_val = self.parse_compact_number(diam_txt)

        if gold_val is not None and gold_val < 1000:
            rg_roi = (max(0, g_roi[0] - 5), max(0, g_roi[1] - 2), g_roi[2] + 4, g_roi[3] + 2)
            rg_txt = self.read_text(img, roi=rg_roi, upscale=3.0)
            rg_val = self.parse_compact_number(rg_txt)
            if rg_val is not None and rg_val > gold_val:
                gold_txt, gold_val = rg_txt, rg_val

        if diam_val is None or diam_val < 500:
            for retry_roi, retry_up in ((d_roi, 1.0), (d_roi, 3.0), ((d_roi[0] - 5, d_roi[1] - 2, d_roi[2] + 4, d_roi[3] + 2), 1.5)):
                rd_txt = self.read_text(img, roi=retry_roi, upscale=retry_up)
                rd_val = self.parse_compact_number(rd_txt)
                if rd_val is not None and (diam_val is None or rd_val > diam_val):
                    diam_txt, diam_val = rd_txt, rd_val
                    if diam_val >= 500:
                        break

        if diam_val is not None and "." in diam_txt and not any(u in diam_txt.lower() for u in ("k", "m", "b")):
            diam_val *= 1_000.0
        if gold_val is not None and "." in gold_txt and not any(u in gold_txt.lower() for u in ("k", "m", "b")):
            gold_val *= 1_000_000.0

        st_cur, st_max = self.parse_fraction(stam_txt)
        return {
            "gold": gold_val,
            "diamonds": diam_val,
            "stamina_cur": float(st_cur) if st_cur is not None else None,
            "stamina_max": float(st_max) if st_max is not None else None,
            "gold_raw": gold_txt,
            "diamonds_raw": diam_txt,
            "stamina_raw": stam_txt,
        }

    def scan_strip_chunks(
        self,
        img: np.ndarray,
        strip_roi: ROI,
        icon_y: int,
        keywords: Tuple[str, ...],
        chunk_w: int = 135,
        step: int = 72,
    ) -> Optional[Tuple[int, int, str]]:
        """
        Scan wide horizontal icon label strips (Row 1 / Row 2) in overlapping `135px` chunks
        so RapidOCR `det_limit_side_len=640` never downscales long strips into empty output.
        Releases the OCR worker lock between each chunk.
        """
        x1, y1, x2, y2 = strip_roi
        scale = 1.8
        for x0 in range(x1, max(x1 + 1, x2 - 50), step):
            wx2 = min(x2, x0 + chunk_w)
            crop = self._crop(img, (x0, y1, wx2, y2), upscale=scale)
            if crop.size == 0:
                continue
            try:
                with self._acquire() as engine:
                    res, _ = engine(crop, use_cls=False)
            except Exception:
                continue
            for item in res or []:
                if len(item) < 2:
                    continue
                box, text = item[0], self.normalize_vn(str(item[1]))
                text_compact = text.replace(" ", "")
                if any(kw in text or kw.replace(" ", "") in text_compact for kw in keywords):
                    cx = int(x0 + ((box[0][0] + box[2][0]) / 2.0) / scale)
                    return (cx, icon_y, text)
        return None

    def scan_strip_red_dots_first(
        self,
        img: np.ndarray,
        red_dot_roi: ROI,
        label_y_band: Tuple[int, int],
        icon_y: int,
    ) -> List[Tuple[int, int, str]]:
        """
        HSV pre-filter: detect red badges first and OCR only the tile labels underneath them
        (reduces ~15 chunk OCR calls down to 2-4 calls for fast multi-instance loops).
        """
        dots = find_red_dots(img, roi=red_dot_roi)
        ly1, ly2 = label_y_band
        seen_buckets: set[int] = set()
        results: List[Tuple[int, int, str]] = []
        for dx, _ in dots:
            ix = max(red_dot_roi[0], dx - 30)
            bucket = ix // 50
            if bucket in seen_buckets:
                continue
            seen_buckets.add(bucket)
            lbl = self.normalize_vn(
                self.read_text(img, roi=(max(0, ix - 46), ly1, min(1280, ix + 46), ly2), upscale=2.0)
            )
            results.append((ix, icon_y, lbl))
        return results
