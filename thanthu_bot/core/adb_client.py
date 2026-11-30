from __future__ import annotations

import atexit
import logging
import re
import subprocess
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional, Tuple

logger = logging.getLogger(__name__)


@dataclass
class TouchCapabilities:
    """Hardware/driver capabilities probed from `adb shell getevent -lp`."""

    device_path: str = "/dev/input/event2"
    max_x: int = 1279
    max_y: int = 719
    protocol: str = "B"  # "B" (ABS_MT_SLOT + TRACKING_ID) or "A" (SYN_MT_REPORT)
    has_btn_touch: bool = True
    slot_max: int = 15
    has_pressure: bool = False
    has_tool_finger: bool = False


class AdbClient:
    """
    Locked-ADB & LDConsole client for a single emulator instance:
    - Uses LDPlayer's bundled adb.exe exclusively (prevents server mismatch).
    - Probes touch device path, coordinate range, and MT Protocol A/B via getevent -lp.
    - Guarantees touch release via `hold_touch()` / `finally` cleanup.
    - Supports game restart (`am force-stop` / `am start`) and emulator reboot (`ldconsole reboot`).
    """

    def __init__(
        self,
        adb_path: str,
        device_id: str,
        ld_index: Optional[int] = None,
        ldconsole_path: Optional[str] = None,
        package_name: str = "com.fungames.thanthu",
        activity_name: str = "org.cocos2dx.lua.AppActivity",
        screen_w: int = 1280,
        screen_h: int = 720,
    ) -> None:
        self.adb_path = str(adb_path)
        self.device_id = str(device_id)
        self.ld_index = ld_index
        self.ldconsole_path = str(ldconsole_path) if ldconsole_path else ""
        self.package_name = package_name
        self.activity_name = activity_name
        self.screen_w = screen_w
        self.screen_h = screen_h
        self._touch_caps: Optional[TouchCapabilities] = None
        self._touch_proc: Optional[subprocess.Popen] = None
        self._holding: bool = False
        self._tracking_id: int = 0
        atexit.register(self.close_touch_shell)

    def run_cmd(self, args: list[str], timeout: float = 15.0) -> subprocess.CompletedProcess:
        """Execute an ADB subcommand with binary stdout/stderr (no shell=True)."""
        cmd = [self.adb_path]
        if self.device_id:
            cmd.extend(["-s", self.device_id])
        cmd.extend(args)
        return subprocess.run(cmd, capture_output=True, timeout=timeout)

    def run_text(self, args: list[str], timeout: float = 15.0) -> subprocess.CompletedProcess:
        cmd = [self.adb_path]
        if self.device_id:
            cmd.extend(["-s", self.device_id])
        cmd.extend(args)
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)

    def ensure_connected(self) -> str:
        """Verify target emulator is online; attempt localhost ADB connect on mismatch."""
        res = subprocess.run([self.adb_path, "devices"], capture_output=True, text=True, timeout=10)
        online = [
            ln.split()[0]
            for ln in res.stdout.splitlines()[1:]
            if ln.strip() and ("\tdevice" in ln or ln.strip().endswith("device"))
        ]
        if self.device_id in online:
            return self.device_id

        # Try standard LDPlayer TCP ports derived from emulator-5554 -> 5555, emulator-5556 -> 5557, etc.
        m = re.match(r"emulator-(\d+)$", self.device_id)
        if m:
            port = int(m.group(1)) + 1
            subprocess.run([self.adb_path, "connect", f"127.0.0.1:{port}"], capture_output=True, text=True, timeout=5)
            time.sleep(0.5)
            res2 = subprocess.run([self.adb_path, "devices"], capture_output=True, text=True, timeout=10)
            online = [
                ln.split()[0]
                for ln in res2.stdout.splitlines()[1:]
                if ln.strip() and ("\tdevice" in ln or ln.strip().endswith("device"))
            ]
            if self.device_id in online or f"127.0.0.1:{port}" in online:
                return self.device_id
        raise RuntimeError(f"[{self.device_id}] Thiết bị ADB offline (online={online})")

    def probe_touch_device(self, force: bool = False) -> TouchCapabilities:
        """Parse `getevent -lp` to detect input device path, max_x/max_y, and MT Protocol A/B."""
        if self._touch_caps is not None and not force:
            return self._touch_caps

        try:
            res = self.run_text(["shell", "getevent", "-lp"], timeout=10.0)
            blocks = re.split(r"(?=add device \d+:)", res.stdout)
            for blk in blocks:
                if "ABS_MT_POSITION_X" not in blk or "ABS_MT_POSITION_Y" not in blk:
                    continue
                m_dev = re.search(r"add device \d+:\s*(/dev/input/event\d+)", blk)
                m_x = re.search(r"ABS_MT_POSITION_X\s*:[^\n]*?max\s+(\d+)", blk)
                m_y = re.search(r"ABS_MT_POSITION_Y\s*:[^\n]*?max\s+(\d+)", blk)
                m_slot = re.search(r"ABS_MT_SLOT\s*:[^\n]*?max\s+(\d+)", blk)
                has_slot = "ABS_MT_SLOT" in blk
                has_tracking = "ABS_MT_TRACKING_ID" in blk
                caps = TouchCapabilities(
                    device_path=m_dev.group(1) if m_dev else "/dev/input/event2",
                    max_x=int(m_x.group(1)) if m_x else 1279,
                    max_y=int(m_y.group(1)) if m_y else 719,
                    protocol="B" if (has_slot or has_tracking) else "A",
                    has_btn_touch=("BTN_TOUCH" in blk),
                    slot_max=int(m_slot.group(1)) if m_slot else 15,
                    has_pressure=("ABS_MT_PRESSURE" in blk),
                    has_tool_finger=("BTN_TOOL_FINGER" in blk),
                )
                self._touch_caps = caps
                logger.info(
                    "[%s] Touch probe: %s max=(%d,%d) protocol=%s btn_touch=%s pressure=%s finger=%s",
                    self.device_id,
                    caps.device_path,
                    caps.max_x,
                    caps.max_y,
                    caps.protocol,
                    caps.has_btn_touch,
                    caps.has_pressure,
                    caps.has_tool_finger,
                )
                return caps
        except Exception as exc:
            logger.warning("[%s] Không đọc được getevent -lp (%s), dùng mặc định event2.", self.device_id, exc)

        self._touch_caps = TouchCapabilities()
        return self._touch_caps

    def _to_raw_xy(self, x: int, y: int) -> Tuple[int, int]:
        caps = self._touch_caps or TouchCapabilities()
        cx = max(0, min(self.screen_w - 1, int(x)))
        cy = max(0, min(self.screen_h - 1, int(y)))
        rx = round(cx * caps.max_x / max(1, self.screen_w - 1))
        ry = round(cy * caps.max_y / max(1, self.screen_h - 1))
        return int(rx), int(ry)

    def _ensure_touch_shell(self) -> subprocess.Popen:
        if self._touch_caps is None:
            self.probe_touch_device()
        if self._touch_proc is None or self._touch_proc.poll() is not None:
            cmd = [self.adb_path]
            if self.device_id:
                cmd.extend(["-s", self.device_id])
            cmd.append("shell")
            self._touch_proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                text=True,
            )
        return self._touch_proc

    def touch_down(self, x: int, y: int) -> None:
        """Press and hold continuous contact using probed MT Protocol A/B."""
        proc = self._ensure_touch_shell()
        caps = self._touch_caps or TouchCapabilities()
        rx, ry = self._to_raw_xy(x, y)
        dev = caps.device_path
        lines = []
        if caps.protocol == "B":
            self._tracking_id = (self._tracking_id % 65000) + 1
            lines.extend(
                [
                    f"sendevent {dev} 3 47 0",
                    f"sendevent {dev} 3 57 {self._tracking_id}",
                    f"sendevent {dev} 3 53 {rx}",
                    f"sendevent {dev} 3 54 {ry}",
                ]
            )
            if caps.has_pressure:
                lines.append(f"sendevent {dev} 3 58 1")
            if caps.has_btn_touch:
                lines.append(f"sendevent {dev} 1 330 1")
            if caps.has_tool_finger:
                lines.append(f"sendevent {dev} 1 325 1")
            lines.append(f"sendevent {dev} 0 0 0")
        else:
            lines.extend(
                [
                    f"sendevent {dev} 3 53 {rx}",
                    f"sendevent {dev} 3 54 {ry}",
                ]
            )
            if caps.has_btn_touch:
                lines.append(f"sendevent {dev} 1 330 1")
            lines.extend(
                [
                    f"sendevent {dev} 0 2 0",
                    f"sendevent {dev} 0 0 0",
                ]
            )
        assert proc.stdin is not None
        proc.stdin.write("\n".join(lines) + "\n")
        proc.stdin.flush()
        self._holding = True

    def touch_up(self) -> None:
        """Release held touch cleanly so the emulator never gets stuck holding."""
        if not self._holding and (self._touch_proc is None or self._touch_proc.poll() is not None):
            return
        if self._touch_proc is not None and self._touch_proc.poll() is None:
            caps = self._touch_caps or TouchCapabilities()
            dev = caps.device_path
            lines = []
            if caps.protocol == "B":
                lines.append(f"sendevent {dev} 3 47 0")
                if caps.has_pressure:
                    lines.append(f"sendevent {dev} 3 58 0")
                lines.append(f"sendevent {dev} 3 57 -1")
                if caps.has_tool_finger:
                    lines.append(f"sendevent {dev} 1 325 0")
                if caps.has_btn_touch:
                    lines.append(f"sendevent {dev} 1 330 0")
                lines.append(f"sendevent {dev} 0 0 0")
            else:
                if caps.has_btn_touch:
                    lines.append(f"sendevent {dev} 1 330 0")
                lines.extend(
                    [
                        f"sendevent {dev} 0 2 0",
                        f"sendevent {dev} 0 0 0",
                    ]
                )
            try:
                assert self._touch_proc.stdin is not None
                self._touch_proc.stdin.write("\n".join(lines) + "\n")
                self._touch_proc.stdin.flush()
            except Exception as exc:
                logger.warning("[%s] Lỗi gửi touch_up: %s", self.device_id, exc)
        self._holding = False

    @contextmanager
    def hold_touch(self, x: int, y: int) -> Iterator[None]:
        """Context manager guaranteeing `touch_up()` runs in `finally` even on exception."""
        self.touch_down(x, y)
        try:
            yield
        finally:
            self.touch_up()

    def close_touch_shell(self) -> None:
        if self._holding:
            self.touch_up()
        if self._touch_proc is not None:
            try:
                if self._touch_proc.poll() is None and self._touch_proc.stdin is not None:
                    self._touch_proc.stdin.write("exit\n")
                    self._touch_proc.stdin.flush()
                self._touch_proc.wait(timeout=1.5)
            except Exception:
                try:
                    self._touch_proc.kill()
                except Exception:
                    pass
            self._touch_proc = None

    def tap(self, x: int, y: int) -> None:
        self.run_cmd(["shell", "input", "tap", str(int(x)), str(int(y))], timeout=10.0)

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 350) -> None:
        self.run_cmd(
            ["shell", "input", "swipe", str(int(x1)), str(int(y1)), str(int(x2)), str(int(y2)), str(int(duration_ms))],
            timeout=10.0,
        )

    def is_game_foreground(self) -> bool:
        res = self.run_text(["shell", "dumpsys", "window", "windows"], timeout=10.0)
        if res.returncode != 0:
            return False
        for ln in res.stdout.splitlines():
            if ("mCurrentFocus" in ln or "mFocusedApp" in ln) and self.package_name in ln:
                return True
        return False

    def force_stop_game(self) -> None:
        self.close_touch_shell()
        self.run_cmd(["shell", "am", "force-stop", self.package_name], timeout=10.0)

    def launch_game(self, wait_seconds: float = 8.0) -> None:
        comp = f"{self.package_name}/{self.activity_name}" if self.activity_name else self.package_name
        res = self.run_cmd(["shell", "am", "start", "-n", comp], timeout=12.0)
        if res.returncode != 0:
            self.run_cmd(["shell", "monkey", "-p", self.package_name, "-c", "android.intent.category.LAUNCHER", "1"], timeout=12.0)
        time.sleep(wait_seconds)

    def restart_game(self, wait_seconds: float = 8.0) -> None:
        logger.warning("[%s] Khởi động lại app %s", self.device_id, self.package_name)
        self.force_stop_game()
        time.sleep(1.0)
        self.launch_game(wait_seconds=wait_seconds)

    def reboot_emulator(self, wait_seconds: float = 45.0) -> bool:
        """Full VM process restart (`quit` -> wait stop -> `launch` -> wait boot) to reclaim LDPlayer host RAM."""
        self.close_touch_shell()
        if not self.ldconsole_path or self.ld_index is None:
            logger.error("[%s] Chưa cấu hình ldconsole_path/ld_index để reboot.", self.device_id)
            return False
        ldc = Path(self.ldconsole_path)
        if not ldc.exists():
            logger.error("[%s] Không tìm thấy ldconsole.exe tại %s", self.device_id, ldc)
            return False

        idx = str(self.ld_index)
        logger.error("[%s] Đang dừng hẳn LDPlayer --index %s (`quit` -> `launch`) để giải phóng RAM...", self.device_id, idx)
        subprocess.run([str(ldc), "quit", "--index", idx], capture_output=True, timeout=20.0)
        stopped = False
        for _ in range(15):
            time.sleep(1.0)
            st = subprocess.run([str(ldc), "isrunning", "--index", idx], capture_output=True, text=True, timeout=10.0)
            if "stop" in (st.stdout or "").strip().lower():
                stopped = True
                break
        if not stopped:
            time.sleep(5.0)

        try:
            chk = self.run_cmd(["shell", "echo", "ok"], timeout=4.0)
            if chk.returncode == 0:
                logger.warning("[%s] VM vẫn còn sống sau ldconsole quit -> gọi adb reboot để reset Android/SurfaceFlinger.", self.device_id)
                self.run_cmd(["reboot"], timeout=10.0)
            else:
                subprocess.run([str(ldc), "launch", "--index", idx], capture_output=True, timeout=20.0)
        except Exception:
            subprocess.run([str(ldc), "launch", "--index", idx], capture_output=True, timeout=20.0)
        if wait_seconds > 0:
            time.sleep(8.0)
            deadline = time.monotonic() + float(wait_seconds)
            while time.monotonic() < deadline:
                try:
                    res = self.run_text(["shell", "getprop", "sys.boot_completed"], timeout=6.0)
                    if res.returncode == 0 and res.stdout.strip() == "1":
                        break
                except Exception:
                    pass
                time.sleep(2.0)
            time.sleep(3.0)
        return True
