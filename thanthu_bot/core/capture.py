from __future__ import annotations

import gc
import logging
import socket
import struct
import subprocess
import time
from typing import Optional

import cv2
import numpy as np

from .adb_client import AdbClient

logger = logging.getLogger(__name__)


class ScreenCapture:
    """
    Fast binary RAM screen capture with dynamic header & format validation:
    - Primary: zero-alloc ADB TCP socket (`127.0.0.1:5037` -> `exec:screencap`) reusing a preallocated buffer.
    - Secondary: `adb exec-out screencap` (`text=False`), unpacks `(w, h, fmt)` from first 12 bytes.
    - Fallback: `adb exec-out screencap -p` decoded from PNG bytes in memory.
    """

    def __init__(self, adb: AdbClient, expected_w: int = 1280, expected_h: int = 720) -> None:
        self.adb = adb
        self.expected_w = expected_w
        self.expected_h = expected_h
        self._raw_buf = bytearray(expected_w * expected_h * 4 + 32)
        self._raw_mv = memoryview(self._raw_buf)
        self._prefer_socket: Optional[bool] = None
        self._prefer_raw: Optional[bool] = None
        self.last_mode: str = "init"
        self.last_latency_ms: float = 0.0
        self.consecutive_failures: int = 0

    def _decode_raw_buffer(self, buf: memoryview | bytes | bytearray, nbytes: int) -> Optional[np.ndarray]:
        if nbytes < 16:
            return None
        w, h, fmt = struct.unpack_from("<III", buf, 0)
        if fmt not in (1, 2) or w <= h or w != self.expected_w or h != self.expected_h:
            return None
        expected_bytes = w * h * 4
        hdr_len = nbytes - expected_bytes
        if hdr_len not in (12, 16):
            return None
        rgba = np.frombuffer(buf, dtype=np.uint8, count=expected_bytes, offset=hdr_len).reshape((h, w, 4))
        return cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGR)

    @staticmethod
    def _adb_send(sock: socket.socket, msg: str) -> None:
        payload = msg.encode("ascii")
        sock.sendall(f"{len(payload):04x}".encode("ascii") + payload)
        status = b""
        while len(status) < 4:
            chunk = sock.recv(4 - len(status))
            if not chunk:
                raise OSError("ADB socket closed")
            status += chunk
        if status != b"OKAY":
            raise OSError(f"ADB socket err on {msg!r}: {status!r}")

    def _try_grab_socket(self, timeout: float = 6.0) -> Optional[np.ndarray]:
        if not isinstance(self.adb, AdbClient):
            return None
        try:
            with socket.create_connection(("127.0.0.1", 5037), timeout=timeout) as sock:
                sock.settimeout(timeout)
                self._adb_send(sock, f"host:transport:{self.adb.device_id}")
                self._adb_send(sock, "exec:screencap")
                n = 0
                buf_len = len(self._raw_buf)
                while n < buf_len:
                    r = sock.recv_into(self._raw_mv[n:])
                    if r == 0:
                        break
                    n += r
            return self._decode_raw_buffer(self._raw_mv, n)
        except (TimeoutError, socket.timeout) as exc:
            raise TimeoutError(f"ADB socket screencap timed out ({self.adb.device_id})") from exc
        except (ConnectionRefusedError, OSError) as exc:
            logger.debug("[%s] ADB socket screencap không khả dụng (%s) -> fallback CLI.", self.adb.device_id, exc)
            self._prefer_socket = False
            return None

    def _try_grab_raw(self) -> Optional[np.ndarray]:
        res = self.adb.run_cmd(["exec-out", "screencap"], timeout=10.0)
        raw = res.stdout
        if res.returncode != 0 or len(raw) < 16:
            return None
        return self._decode_raw_buffer(raw, len(raw))

    def _grab_png(self) -> np.ndarray:
        last_err: Optional[Exception] = None
        for attempt in range(3):
            try:
                res = self.adb.run_cmd(["exec-out", "screencap", "-p"], timeout=10.0)
            except subprocess.TimeoutExpired as exc:
                last_err = TimeoutError(f"adb exec-out screencap -p timed out ({self.adb.device_id})")
                last_err.__cause__ = exc
                if attempt < 2:
                    time.sleep(0.5)
                continue
            if res.returncode == 0 and res.stdout.startswith(b"\x89PNG"):
                arr = np.frombuffer(res.stdout, np.uint8)
                img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                if img is not None:
                    return img
            last_err = RuntimeError(f"screencap -p thất bại (code={res.returncode}, len={len(res.stdout)})")
            if attempt < 2:
                time.sleep(0.5)
        raise last_err if last_err is not None else RuntimeError("screencap -p thất bại")

    def grab(self) -> np.ndarray:
        """Capture latest 1280x720 BGR frame into RAM."""
        t0 = time.perf_counter()
        if self._prefer_socket is not False and isinstance(self.adb, AdbClient):
            try:
                img = self._try_grab_socket()
                if img is not None:
                    self._prefer_socket = True
                    self.last_mode = "raw_sock"
                    self.consecutive_failures = 0
                    self.last_latency_ms = (time.perf_counter() - t0) * 1000.0
                    return img
            except TimeoutError:
                self.consecutive_failures += 1
                raise

        if self._prefer_raw is not False:
            try:
                img = self._try_grab_raw()
                if img is not None:
                    self._prefer_raw = True
                    self.last_mode = "raw"
                    self.consecutive_failures = 0
                    self.last_latency_ms = (time.perf_counter() - t0) * 1000.0
                    return img
            except (subprocess.TimeoutExpired, TimeoutError) as exc:
                self.consecutive_failures += 1
                raise TimeoutError(f"adb exec-out screencap timed out ({self.adb.device_id})") from exc
            except MemoryError as exc:
                logger.warning("[%s] Raw screencap MemoryError (%s) -> gc & fallback PNG.", self.adb.device_id, exc)
                gc.collect()
                time.sleep(0.25)
            except Exception as exc:
                logger.debug("[%s] Raw screencap lỗi (%s)", self.adb.device_id, exc)
            if self._prefer_raw is None:
                logger.info("[%s] Raw screencap không khả dụng -> fallback PNG -p.", self.adb.device_id)
                self._prefer_raw = False

        try:
            img = self._grab_png()
        except MemoryError:
            gc.collect()
            time.sleep(0.3)
            try:
                img = self._grab_png()
            except Exception:
                self.consecutive_failures += 1
                raise
        except Exception:
            self.consecutive_failures += 1
            raise
        self.last_mode = "png"
        self.consecutive_failures = 0
        self.last_latency_ms = (time.perf_counter() - t0) * 1000.0
        return img
