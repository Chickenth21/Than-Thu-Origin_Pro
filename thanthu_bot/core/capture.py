from __future__ import annotations

import logging
import struct
import time
from typing import Optional

import cv2
import numpy as np

from .adb_client import AdbClient

logger = logging.getLogger(__name__)


class ScreenCapture:
    """
    Fast binary RAM screen capture with dynamic header & format validation:
    - Primary: `adb exec-out screencap` (`text=False`), unpacks `(w, h, fmt)` from first 12 bytes.
      Accepts `fmt in (1, 2)` (4-byte RGBA/RGBX), `w > h` matching landscape 1280x720, `hdr_len in (12, 16)`.
    - Fallback: `adb exec-out screencap -p` decoded from PNG bytes in memory.
    """

    def __init__(self, adb: AdbClient, expected_w: int = 1280, expected_h: int = 720) -> None:
        self.adb = adb
        self.expected_w = expected_w
        self.expected_h = expected_h
        self._prefer_raw: Optional[bool] = None
        self.last_mode: str = "init"
        self.last_latency_ms: float = 0.0

    def _try_grab_raw(self) -> Optional[np.ndarray]:
        res = self.adb.run_cmd(["exec-out", "screencap"], timeout=10.0)
        raw = res.stdout
        if res.returncode != 0 or len(raw) < 16:
            return None
        w, h, fmt = struct.unpack_from("<III", raw, 0)
        if fmt not in (1, 2) or w <= h or w != self.expected_w or h != self.expected_h:
            return None
        expected_bytes = w * h * 4
        hdr_len = len(raw) - expected_bytes
        if hdr_len not in (12, 16):
            return None
        rgba = np.frombuffer(raw, dtype=np.uint8, offset=hdr_len).reshape((h, w, 4))
        return cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGR)

    def _grab_png(self) -> np.ndarray:
        last_err: Optional[Exception] = None
        for attempt in range(3):
            res = self.adb.run_cmd(["exec-out", "screencap", "-p"], timeout=10.0)
            if res.returncode == 0 and res.stdout.startswith(b"\x89PNG"):
                arr = np.frombuffer(res.stdout, np.uint8)
                img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                if img is not None:
                    return img
            last_err = RuntimeError(f"screencap -p thất bại (code={res.returncode}, len={len(res.stdout)})")
            if attempt < 2:
                time.sleep(0.35)
        raise last_err if last_err is not None else RuntimeError("screencap -p thất bại")

    def grab(self) -> np.ndarray:
        """Capture latest 1280x720 BGR frame into RAM."""
        t0 = time.perf_counter()
        if self._prefer_raw is not False:
            try:
                img = self._try_grab_raw()
                if img is not None:
                    self._prefer_raw = True
                    self.last_mode = "raw"
                    self.last_latency_ms = (time.perf_counter() - t0) * 1000.0
                    return img
            except Exception as exc:
                logger.debug("[%s] Raw screencap lỗi (%s)", self.adb.device_id, exc)
            if self._prefer_raw is None:
                logger.info("[%s] Raw screencap không khả dụng -> fallback PNG -p.", self.adb.device_id)
                self._prefer_raw = False

        img = self._grab_png()
        self.last_mode = "png"
        self.last_latency_ms = (time.perf_counter() - t0) * 1000.0
        return img
