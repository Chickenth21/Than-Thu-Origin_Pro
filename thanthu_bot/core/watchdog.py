from __future__ import annotations

import ctypes
import logging
import sys
import time
from collections import deque
from enum import Enum
from pathlib import Path
from typing import Callable, Deque, Optional

import numpy as np

from .adb_client import AdbClient
from .vision import frame_similarity, save_image

logger = logging.getLogger(__name__)


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def get_available_virtual_mb() -> Optional[float]:
    """Return available Windows commit memory (MB), or None on non-Windows/failure."""
    if sys.platform != "win32":
        return None
    try:
        stat = _MemoryStatusEx()
        stat.dwLength = ctypes.sizeof(_MemoryStatusEx)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):  # type: ignore[attr-defined]
            return float(stat.ullAvailPageFile) / (1024.0 * 1024.0)
    except Exception:
        return None
    return None


class WatchdogMode(str, Enum):
    ACTIVE = "ACTIVE"        # Normal menu/task execution (default 180s freeze timeout)
    IN_BATTLE = "IN_BATTLE"  # Active combat (extended 300s timeout, NEVER disabled)
    PAUSED = "PAUSED"        # Deliberate inter-cycle sleep / rest break


class Watchdog:
    """
    Freeze & crash recovery watchdog:
    - Normal menu/task execution: restarts game after `active_timeout_sec` (180s) of frozen frames.
    - Inside battles (`IN_BATTLE`): keeps monitoring with `battle_timeout_sec` (300s).
    - During sleep breaks (`PAUSED`): resets timer and skips freeze checks cleanly.
    - 3 game restarts within `restart_window_minutes` (15m) -> triggers `ldconsole.exe reboot`.
    """

    def __init__(
        self,
        adb: AdbClient,
        active_timeout_sec: float = 180.0,
        battle_timeout_sec: float = 300.0,
        max_restarts_before_reboot: int = 3,
        restart_window_minutes: float = 15.0,
        similarity_threshold: float = 0.99,
        capture_fail_reboot_threshold: int = 3,
        errors_dir: Optional[Path] = None,
        on_alert: Optional[Callable[[str, Optional[str]], None]] = None,
    ) -> None:
        self.adb = adb
        self.active_timeout_sec = float(active_timeout_sec)
        self.battle_timeout_sec = float(battle_timeout_sec)
        self.max_restarts = int(max_restarts_before_reboot)
        self.window_sec = float(restart_window_minutes) * 60.0
        self.similarity_threshold = float(similarity_threshold)
        self._capture_fail_threshold = max(1, int(capture_fail_reboot_threshold))
        self.errors_dir = errors_dir
        self.on_alert = on_alert

        self.mode: WatchdogMode = WatchdogMode.ACTIVE
        self._last_change_ts: float = time.monotonic()
        self._last_observe_ts: float = 0.0
        self._capture_failures: int = 0
        self._last_frame: Optional[np.ndarray] = None
        self._restart_times: Deque[float] = deque()

    def report_capture_ok(self) -> None:
        """Reset consecutive capture failure counter after a valid frame grab."""
        self._capture_failures = 0

    def report_capture_failure(self, reason: str = "") -> str:
        """Track consecutive screencap timeouts/errors and reboot LDPlayer once threshold hits."""
        self._capture_failures += 1
        if self._capture_failures < self._capture_fail_threshold:
            logger.warning(
                "[%s] Watchdog: Lỗi chụp màn hình (%d/%d): %s",
                self.adb.device_id,
                self._capture_failures,
                self._capture_fail_threshold,
                reason,
            )
            return "retry"

        self._capture_failures = 0
        self._last_frame = None
        self._last_change_ts = time.monotonic()
        msg = f"[{self.adb.device_id}] Watchdog: Lỗi chụp màn hình liên tiếp ({reason}) -> gọi ldconsole reboot!"
        logger.error(msg)
        self.adb.reboot_emulator()
        try:
            self.adb.ensure_connected()
            self.adb.launch_game(wait_seconds=10.0)
        except Exception as exc:
            logger.warning("[%s] Khởi chạy lại game sau reboot chưa hoàn tất: %s", self.adb.device_id, exc)
        if self.on_alert is not None:
            self.on_alert(msg, None)
        return "rebooted_emulator"

    def set_mode(self, mode: WatchdogMode) -> None:
        self.mode = mode
        if mode == WatchdogMode.PAUSED:
            self._last_frame = None
        self._last_change_ts = time.monotonic()

    def beat(self, frame: Optional[np.ndarray] = None) -> None:
        """Record forward progress / user action."""
        self._last_change_ts = time.monotonic()
        if frame is not None:
            self._last_frame = frame

    def observe(self, frame: np.ndarray, min_interval_sec: float = 2.0, now_ts: Optional[float] = None) -> str:
        """Throttled non-resetting frame observation for automatic freeze detection during cap()."""
        if self.mode == WatchdogMode.PAUSED:
            return "paused"
        now = now_ts if now_ts is not None else time.monotonic()
        if self._last_frame is not None and (now - self._last_observe_ts) < min_interval_sec:
            return "ok"
        self._last_observe_ts = now
        return self.check(frame, now_ts=now)

    def current_timeout(self) -> float:
        if self.mode == WatchdogMode.IN_BATTLE:
            return self.battle_timeout_sec
        return self.active_timeout_sec

    def _save_freeze_evidence(self, frame: np.ndarray) -> Optional[str]:
        if self.errors_dir is None:
            return None
        self.errors_dir.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y%m%d_%H%M%S")
        out = self.errors_dir / f"freeze_{self.adb.device_id}_{ts}.png"
        save_image(out, frame)
        return str(out)

    def check(self, frame: np.ndarray, now_ts: Optional[float] = None) -> str:
        """
        Inspect latest frame against freeze timeout.
        Returns one of: 'paused', 'ok', 'restarted_game', 'rebooted_emulator'.
        """
        if self.mode == WatchdogMode.PAUSED:
            return "paused"

        now = now_ts if now_ts is not None else time.monotonic()
        if self._last_frame is None:
            self._last_frame = frame
            self._last_change_ts = now
            return "ok"

        sim = frame_similarity(self._last_frame, frame)
        if sim < self.similarity_threshold:
            self._last_frame = frame
            self._last_change_ts = now
            return "ok"

        elapsed = now - self._last_change_ts
        if elapsed < self.current_timeout():
            return "ok"

        evidence = self._save_freeze_evidence(frame)
        while self._restart_times and (now - self._restart_times[0]) > self.window_sec:
            self._restart_times.popleft()
        self._restart_times.append(now)

        if len(self._restart_times) >= self.max_restarts:
            self._restart_times.clear()
            self._last_frame = None
            self._last_change_ts = now
            msg = f"[{self.adb.device_id}] Watchdog: Treo lặp lại {self.max_restarts} lần -> gọi ldconsole reboot!"
            logger.error(msg)
            self.adb.reboot_emulator()
            if self.on_alert is not None:
                self.on_alert(msg, evidence)
            return "rebooted_emulator"

        self._last_frame = None
        self._last_change_ts = now
        msg = f"[{self.adb.device_id}] Watchdog ({self.mode.value}): Đứng hình {elapsed:.0f}s -> khởi động lại game."
        logger.warning(msg)
        self.adb.restart_game()
        if self.on_alert is not None:
            self.on_alert(msg, evidence)
        return "restarted_game"
