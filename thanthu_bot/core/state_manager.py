from __future__ import annotations

import datetime as dt
import json
import logging
import os
import threading
from pathlib import Path
from typing import Any, Dict, Optional

import numpy as np

from .vision import save_image

logger = logging.getLogger(__name__)


class StateManager:
    """
    Thread-safe, atomic-write per-device state manager (`state_<device_id>.json`):
    - Resets daily completion & module lock flags at `reset_hour` (05:00 local).
    - Tracks periodic re-check timers (e.g., Elemental Trial room waiting for teammates).
    - Persists via temporary file + `os.replace()` to prevent JSON corruption on crash/power loss.
    """

    def __init__(self, state_path: Path, reset_hour: int = 5, dry_run: bool = False) -> None:
        self.state_path = state_path
        self.reset_hour = reset_hour
        self.dry_run = dry_run
        self._lock = threading.RLock()
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.data: Dict[str, Any] = self._load()
        self._roll_day_if_needed()

    def _logical_day(self, now: Optional[dt.datetime] = None) -> str:
        cur = now or dt.datetime.now()
        if cur.hour < self.reset_hour:
            cur = cur - dt.timedelta(days=1)
        return cur.strftime("%Y-%m-%d")

    @staticmethod
    def _default_state(day_key: str) -> Dict[str, Any]:
        return {
            "logical_day": day_key,
            "daily_done": {},
            "locked_modules": {},
            "intervals": {},
            "elemental_room": None,
            "diamond_ledger": {
                "last_known": None,
                "last_raw": "",
                "incidents": [],
            },
        }

    def _load(self) -> Dict[str, Any]:
        day_key = self._logical_day()
        if self.state_path.exists():
            try:
                loaded = json.loads(self.state_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    loaded.setdefault("daily_done", {})
                    loaded.setdefault("locked_modules", {})
                    loaded.setdefault("intervals", {})
                    loaded.setdefault("elemental_room", None)
                    loaded.setdefault("diamond_ledger", {"last_known": None, "last_raw": "", "incidents": []})
                    loaded.setdefault("logical_day", day_key)
                    return loaded
            except Exception as exc:
                logger.warning("Lỗi đọc %s (%s) -> tạo state mới.", self.state_path, exc)
        return self._default_state(day_key)

    def save(self) -> None:
        if self.dry_run:
            return
        with self._lock:
            tmp_path = self.state_path.with_suffix(f"{self.state_path.suffix}.tmp")
            payload = json.dumps(self.data, ensure_ascii=False, indent=2)
            tmp_path.write_text(payload, encoding="utf-8")
            os.replace(tmp_path, self.state_path)

    def _roll_day_if_needed(self) -> None:
        with self._lock:
            today = self._logical_day()
            if self.data.get("logical_day") != today:
                logger.info(
                    "Sang chu kỳ mới %02d:00 (%s -> %s) -> reset trạng thái ngày.",
                    self.reset_hour,
                    self.data.get("logical_day"),
                    today,
                )
                last_diam = self.data.get("diamond_ledger", {}).get("last_known")
                last_raw = self.data.get("diamond_ledger", {}).get("last_raw", "")
                self.data = self._default_state(today)
                self.data["diamond_ledger"]["last_known"] = last_diam
                self.data["diamond_ledger"]["last_raw"] = last_raw
                self.save()

    def reset_today(self) -> None:
        with self._lock:
            today = self._logical_day()
            last_diam = self.data.get("diamond_ledger", {}).get("last_known")
            last_raw = self.data.get("diamond_ledger", {}).get("last_raw", "")
            self.data = self._default_state(today)
            self.data["diamond_ledger"]["last_known"] = last_diam
            self.data["diamond_ledger"]["last_raw"] = last_raw
            self.save()

    def is_done_today(self, key: str) -> bool:
        with self._lock:
            self._roll_day_if_needed()
            return bool(self.data.get("daily_done", {}).get(key, False))

    def mark_done_today(self, key: str, done: bool = True) -> None:
        if self.dry_run:
            return
        with self._lock:
            self._roll_day_if_needed()
            self.data.setdefault("daily_done", {})[key] = bool(done)
            self.save()

    def is_module_locked_today(self, module: str) -> bool:
        with self._lock:
            self._roll_day_if_needed()
            return bool(self.data.get("locked_modules", {}).get(module, False))

    def lock_module_today(self, module: str, reason: str = "") -> None:
        if self.dry_run:
            return
        with self._lock:
            self._roll_day_if_needed()
            self.data.setdefault("locked_modules", {})[module] = reason or "locked"
            self.save()

    def should_run_interval(self, key: str, interval_minutes: float) -> bool:
        with self._lock:
            self._roll_day_if_needed()
            last_iso = self.data.get("intervals", {}).get(key)
            if not last_iso:
                return True
            try:
                elapsed_min = (dt.datetime.now() - dt.datetime.fromisoformat(last_iso)).total_seconds() / 60.0
                return elapsed_min >= float(interval_minutes)
            except Exception:
                return True

    def mark_ran(self, key: str) -> None:
        if self.dry_run:
            return
        with self._lock:
            self._roll_day_if_needed()
            self.data.setdefault("intervals", {})[key] = dt.datetime.now().isoformat(timespec="seconds")
            self.save()

    def update_elemental_room(
        self,
        element_name: str,
        boss_tier: str,
        expires_at_iso: str,
        remaining_attempts: int,
    ) -> None:
        """Persist active Elemental Trial room awaiting teammates (never abandon early)."""
        if self.dry_run:
            return
        with self._lock:
            self._roll_day_if_needed()
            self.data["elemental_room"] = {
                "element": element_name,
                "boss_tier": boss_tier,
                "expires_at": expires_at_iso,
                "remaining_attempts": int(remaining_attempts),
                "last_checked": dt.datetime.now().isoformat(timespec="seconds"),
            }
            self.save()

    def clear_elemental_room(self) -> None:
        if self.dry_run:
            return
        with self._lock:
            self.data["elemental_room"] = None
            self.save()

    def is_elemental_recheck_due(self, recheck_minutes: float = 12.0) -> bool:
        with self._lock:
            self._roll_day_if_needed()
            room = self.data.get("elemental_room")
            if not room or int(room.get("remaining_attempts", 0)) <= 0:
                return False
            try:
                now = dt.datetime.now()
                exp = dt.datetime.fromisoformat(str(room["expires_at"]))
                if now >= exp:
                    self.clear_elemental_room()
                    return False
                last_chk = dt.datetime.fromisoformat(str(room["last_checked"]))
                return (now - last_chk).total_seconds() >= recheck_minutes * 60.0
            except Exception:
                return False

    def update_last_known_diamonds(self, value: Optional[float], raw_str: str = "") -> None:
        if self.dry_run or value is None:
            return
        with self._lock:
            ledger = self.data.setdefault("diamond_ledger", {"last_known": None, "last_raw": "", "incidents": []})
            ledger["last_known"] = float(value)
            ledger["last_raw"] = raw_str
            self.save()

    def record_diamond_incident(
        self,
        module: str,
        before: Optional[float],
        after: Optional[float],
        allowed_spend: float,
        img: Optional[np.ndarray],
        incidents_dir: Path,
        raw_before: str = "",
        raw_after: str = "",
    ) -> str:
        with self._lock:
            ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
            img_path = ""
            if img is not None:
                incidents_dir.mkdir(parents=True, exist_ok=True)
                out = incidents_dir / f"incident_{module}_{ts}.png"
                save_image(out, img)
                img_path = str(out)
            incident = {
                "timestamp": ts,
                "module": module,
                "before": before,
                "after": after,
                "raw_before": raw_before,
                "raw_after": raw_after,
                "allowed_spend": allowed_spend,
                "screenshot": img_path,
            }
            ledger = self.data.setdefault("diamond_ledger", {"last_known": after, "last_raw": raw_after, "incidents": []})
            ledger.setdefault("incidents", []).append(incident)
            ledger["last_known"] = after
            ledger["last_raw"] = raw_after
            self.save()
            return img_path

    def record_context(self, snapshot_dict: Dict[str, Any], plan_dict: Dict[str, Any]) -> None:
        if self.dry_run:
            return
        with self._lock:
            self._roll_day_if_needed()
            self.data["last_context"] = {"snapshot": snapshot_dict, "flex_plan": plan_dict}
            self.save()
