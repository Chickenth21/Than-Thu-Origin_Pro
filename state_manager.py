import datetime as dt
import json
import logging
from pathlib import Path
from typing import Any, Dict, Optional

import numpy as np

from vision import save_image

logger = logging.getLogger(__name__)


class StateManager:
    """Tracks daily completion flags (resetting at 05:00 local time), interval tasks, and Diamond ledger checks."""

    def __init__(self, state_path: Path, reset_hour: int = 5) -> None:
        self.state_path = state_path
        self.reset_hour = reset_hour
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.data: Dict[str, Any] = self._load()
        self._roll_day_if_needed()

    def _logical_day(self, now: Optional[dt.datetime] = None) -> str:
        cur = now or dt.datetime.now()
        if cur.hour < self.reset_hour:
            cur = cur - dt.timedelta(days=1)
        return cur.strftime("%Y-%m-%d")

    def _default_state(self, day_key: str) -> Dict[str, Any]:
        return {
            "logical_day": day_key,
            "daily_done": {},
            "intervals": {},
            "diamond_ledger": {
                "last_known": None,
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
                    loaded.setdefault("intervals", {})
                    loaded.setdefault("diamond_ledger", {"last_known": None, "incidents": []})
                    loaded.setdefault("logical_day", day_key)
                    return loaded
            except Exception as exc:
                logger.warning("Lỗi đọc %s (%s) -> tạo mới.", self.state_path, exc)
        return self._default_state(day_key)

    def save(self) -> None:
        self.state_path.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")

    def _roll_day_if_needed(self) -> None:
        today = self._logical_day()
        if self.data.get("logical_day") != today:
            logger.info("Sang ngày mới theo chu kỳ game %02d:00 (%s -> %s) -> reset trạng thái ngày.", self.reset_hour, self.data.get("logical_day"), today)
            last_diam = self.data.get("diamond_ledger", {}).get("last_known")
            self.data = self._default_state(today)
            self.data["diamond_ledger"]["last_known"] = last_diam
            self.save()

    def reset_today(self) -> None:
        today = self._logical_day()
        last_diam = self.data.get("diamond_ledger", {}).get("last_known")
        self.data = self._default_state(today)
        self.data["diamond_ledger"]["last_known"] = last_diam
        self.save()

    def is_done_today(self, key: str) -> bool:
        self._roll_day_if_needed()
        return bool(self.data.get("daily_done", {}).get(key, False))

    def mark_done_today(self, key: str, done: bool = True) -> None:
        self._roll_day_if_needed()
        self.data.setdefault("daily_done", {})[key] = bool(done)
        self.save()

    def should_run_interval(self, key: str, interval_minutes: int) -> bool:
        self._roll_day_if_needed()
        last_iso = self.data.get("intervals", {}).get(key)
        if not last_iso:
            return True
        try:
            last_dt = dt.datetime.fromisoformat(last_iso)
            elapsed = (dt.datetime.now() - last_dt).total_seconds() / 60.0
            return elapsed >= float(interval_minutes)
        except Exception:
            return True

    def mark_ran(self, key: str) -> None:
        self._roll_day_if_needed()
        self.data.setdefault("intervals", {})[key] = dt.datetime.now().isoformat(timespec="seconds")
        self.save()

    def record_diamond_check(
        self,
        module: str,
        before: Optional[float],
        after: Optional[float],
        img: Optional[np.ndarray] = None,
        incidents_dir: Optional[Path] = None,
        allowed_spend: float = 0.0,
    ) -> bool:
        """
        Verify Diamonds did not drop unexpectedly.
        Returns True if safe, False if an unapproved drop occurred.
        """
        ledger = self.data.setdefault("diamond_ledger", {"last_known": None, "incidents": []})
        if after is not None:
            ledger["last_known"] = after

        # Compact UI uses K (e.g. 98.57K -> rounding step = 10 KC), so allow small display rounding tolerance
        tolerance = max(15.0, float(allowed_spend) + 15.0)
        if before is not None and after is not None and after < (before - tolerance):
            drop = before - after
            ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
            img_path_str = ""
            if img is not None and incidents_dir is not None:
                incidents_dir.mkdir(parents=True, exist_ok=True)
                out = incidents_dir / f"incident_{module}_{ts}.png"
                save_image(out, img)
                img_path_str = str(out)
            incident = {
                "timestamp": ts,
                "module": module,
                "before": before,
                "after": after,
                "drop": drop,
                "allowed_spend": allowed_spend,
                "screenshot": img_path_str,
            }
            ledger.setdefault("incidents", []).append(incident)
            self.save()
            logger.error(
                "[LEDGER ALERT] Module '%s' làm giảm Kim Cương bất thường: %.1f -> %.1f (giảm %.1f, cho phép %.1f)!",
                module, before, after, drop, allowed_spend,
            )
            return False

        self.save()
        return True
