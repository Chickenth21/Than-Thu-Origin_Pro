from __future__ import annotations

import datetime as dt
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List

import numpy as np

from .ocr_engine import RapidOcrPool
from .state_manager import StateManager


@dataclass
class AccountSnapshot:
    timestamp: str
    hour: int
    minute: int
    gold: float | None
    diamonds: float | None
    stamina_cur: float | None
    stamina_max: float | None
    gold_raw: str = ""
    diamonds_raw: str = ""
    stamina_raw: str = ""

    @property
    def stamina_pct(self) -> float:
        if self.stamina_cur is not None and self.stamina_max and self.stamina_max > 0:
            return self.stamina_cur / self.stamina_max
        return 0.0

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["stamina_pct"] = round(self.stamina_pct, 3)
        return d


@dataclass
class ContextPlan:
    drain_stamina_now: bool = False
    in_reset_cooldown: bool = False
    arena_snipe_window: bool = False
    elemental_recheck_due: bool = False
    active_feast_windows: List[str] = field(default_factory=list)
    stamina_target_floor: int = 20

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class ContextEngine:
    """Computes live account telemetry & dynamic scheduling priorities (Context-Aware v3.2)."""

    def __init__(self, ocr: RapidOcrPool, schedule_cfg: Dict[str, Any], regions_cfg: Dict[str, Any]) -> None:
        self.ocr = ocr
        self.schedule = schedule_cfg
        self.rois = regions_cfg.get("rois", {})

    def sense_lobby(self, img: np.ndarray, now: dt.datetime | None = None) -> AccountSnapshot:
        cur = now or dt.datetime.now()
        res = self.ocr.read_top_resources(img, rois=self.rois)
        return AccountSnapshot(
            timestamp=cur.isoformat(timespec="seconds"),
            hour=cur.hour,
            minute=cur.minute,
            gold=float(res["gold"]) if isinstance(res["gold"], (int, float)) else None,
            diamonds=float(res["diamonds"]) if isinstance(res["diamonds"], (int, float)) else None,
            stamina_cur=float(res["stamina_cur"]) if isinstance(res["stamina_cur"], (int, float)) else None,
            stamina_max=float(res["stamina_max"]) if isinstance(res["stamina_max"], (int, float)) else None,
            gold_raw=str(res.get("gold_raw", "")),
            diamonds_raw=str(res.get("diamonds_raw", "")),
            stamina_raw=str(res.get("stamina_raw", "")),
        )

    def build_plan(self, snap: AccountSnapshot, state: StateManager) -> ContextPlan:
        reset_h = int(self.schedule.get("reset_hour", 5))
        cooldown_m = int(self.schedule.get("reset_cooldown_minutes", 15))
        in_cooldown = snap.hour == reset_h and snap.minute < cooldown_m

        overflow_pct = float(self.schedule.get("overflow_stamina_pct", 0.85))
        sleep_h = int(self.schedule.get("sleep_drain_start_hour", 22))
        drain_now = (snap.stamina_pct >= overflow_pct) or (snap.hour >= sleep_h)

        snipe_h = int(self.schedule.get("arena_snipe_hour", 21))
        arena_snipe = snap.hour == snipe_h and snap.minute <= 25

        feast_active: List[str] = []
        for win in self.schedule.get("poke_feast_windows", []):
            if int(win["start_hour"]) <= snap.hour < int(win["end_hour"]):
                feast_active.append(str(win["name"]))

        recheck_min = float(self.schedule.get("elemental_recheck_minutes", 12))
        elem_due = state.is_elemental_recheck_due(recheck_minutes=recheck_min)

        return ContextPlan(
            drain_stamina_now=drain_now,
            in_reset_cooldown=in_cooldown,
            arena_snipe_window=arena_snipe,
            elemental_recheck_due=elem_due,
            active_feast_windows=feast_active,
            stamina_target_floor=15 if snap.stamina_pct >= 0.95 else 20,
        )
