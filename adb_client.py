import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")

import logging
import random
import struct
import subprocess
import time
from pathlib import Path
from typing import Optional, Tuple

import cv2
import numpy as np

cv2.setNumThreads(1)

logger = logging.getLogger(__name__)


class AdbClient:
    """Wrapper around ADB for LDPlayer control and fast raw/PNG binary screencap."""

    def __init__(
        self,
        adb_path: str,
        serial: str = "",
        package_name: str = "com.fungames.thanthu",
        tap_jitter: int = 3,
    ) -> None:
        self.adb_path = adb_path
        self.serial = serial
        self.package_name = package_name
        self.tap_jitter = tap_jitter
        self._use_raw_screencap: Optional[bool] = None

    def _run(self, args: list[str], timeout: float = 15.0) -> subprocess.CompletedProcess:
        cmd = [self.adb_path]
        if self.serial:
            cmd.extend(["-s", self.serial])
        cmd.extend(args)
        return subprocess.run(cmd, capture_output=True, timeout=timeout)

    def ensure_connected(self) -> str:
        """Verify target device is online, or auto-detect the first online device."""
        res = subprocess.run([self.adb_path, "devices"], capture_output=True, text=True, timeout=10)
        lines = [ln.strip() for ln in res.stdout.splitlines()[1:] if ln.strip()]
        online = [ln.split()[0] for ln in lines if ln.endswith("\tdevice") or " device" in ln]
        if self.serial and self.serial in online:
            return self.serial
        if not self.serial and online:
            self.serial = online[0]
            logger.info("Tự động chọn thiết bị ADB: %s", self.serial)
            return self.serial
        raise RuntimeError(f"Không tìm thấy thiết bị ADB online (serial={self.serial!r}, online={online})")

    def _screencap_raw_bgr(self) -> Optional[np.ndarray]:
        res = self._run(["exec-out", "screencap"], timeout=10.0)
        raw = res.stdout
        if res.returncode != 0 or len(raw) < 16:
            return None
        w, h, fmt = struct.unpack_from("<III", raw, 0)
        if w <= 0 or h <= 0 or w > 4096 or h > 4096 or fmt != 1:
            return None
        expected = w * h * 4
        hdr_len = len(raw) - expected
        if hdr_len not in (12, 16):
            return None
        rgba = np.frombuffer(raw, dtype=np.uint8, offset=hdr_len).reshape((h, w, 4))
        return cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGR)

    def screencap_bytes(self) -> bytes:
        last_err: Optional[Exception] = None
        for attempt in range(3):
            res = self._run(["exec-out", "screencap", "-p"], timeout=10.0)
            if res.returncode == 0 and res.stdout.startswith(b"\x89PNG"):
                return res.stdout
            last_err = RuntimeError(f"screencap thất bại: code={res.returncode}, len={len(res.stdout)}")
            if attempt < 2:
                time.sleep(0.4)
        raise last_err if last_err is not None else RuntimeError("screencap thất bại")

    def screencap_bgr(self) -> np.ndarray:
        if self._use_raw_screencap is not False:
            try:
                img = self._screencap_raw_bgr()
                if img is not None:
                    self._use_raw_screencap = True
                    return img
            except Exception:
                pass
            if self._use_raw_screencap is None:
                logger.info("Raw screencap không khả dụng, tự động chuyển fallback screencap -p.")
                self._use_raw_screencap = False

        raw = self.screencap_bytes()
        arr = np.frombuffer(raw, np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            raise RuntimeError("Không giải mã được ảnh PNG từ screencap")
        return img

    def save_screenshot(self, path: str | Path) -> np.ndarray:
        img = self.screencap_bgr()
        out_path = Path(path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        ok, buf = cv2.imencode(".png", img)
        if not ok:
            raise RuntimeError("Không encode được PNG")
        buf.tofile(str(out_path))
        return img

    def tap(self, x: int, y: int, jitter: Optional[int] = None, delay: float = 0.6) -> Tuple[int, int]:
        j = self.tap_jitter if jitter is None else jitter
        tx = int(x) + (random.randint(-j, j) if j > 0 else 0)
        ty = int(y) + (random.randint(-j, j) if j > 0 else 0)
        self._run(["shell", "input", "tap", str(tx), str(ty)], timeout=8.0)
        if delay > 0:
            time.sleep(delay)
        return tx, ty

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 350, delay: float = 0.6) -> None:
        self._run(
            ["shell", "input", "swipe", str(int(x1)), str(int(y1)), str(int(x2)), str(int(y2)), str(int(duration_ms))],
            timeout=10.0,
        )
        if delay > 0:
            time.sleep(delay)

    def key_back(self, delay: float = 0.8) -> None:
        self._run(["shell", "input", "keyevent", "KEYCODE_BACK"], timeout=8.0)
        if delay > 0:
            time.sleep(delay)

    def is_game_foreground(self) -> bool:
        res = self._run(["shell", "dumpsys", "activity", "activities"], timeout=10.0)
        text = res.stdout.decode("utf-8", errors="ignore")
        for line in text.splitlines():
            if "ResumedActivity" in line and self.package_name in line:
                return True
        return False

    def launch_game(self, wait_seconds: float = 8.0) -> None:
        logger.info("Đang khởi chạy %s ...", self.package_name)
        self._run(
            ["shell", "monkey", "-p", self.package_name, "-c", "android.intent.category.LAUNCHER", "1"],
            timeout=15.0,
        )
        time.sleep(wait_seconds)
