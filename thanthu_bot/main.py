from __future__ import annotations

import argparse
import datetime as dt
import gc
import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List, Optional, Tuple

BOT_ROOT = Path(__file__).resolve().parent
if str(BOT_ROOT) not in sys.path:
    sys.path.insert(0, str(BOT_ROOT))

from core.adb_client import AdbClient  # noqa: E402
from core.base_task import BaseTask, DeviceLoggerAdapter, TaskContext  # noqa: E402
from core.capture import ScreenCapture  # noqa: E402
from core.config_loader import BotConfig, DeviceConfig, load_bot_config  # noqa: E402
from core.context_engine import ContextEngine, ContextPlan  # noqa: E402
from core.diamond_guard import DiamondGuard  # noqa: E402
from core.humanizer import Humanizer  # noqa: E402
from core.navigator import Navigator  # noqa: E402
from core.ocr_engine import RapidOcrPool  # noqa: E402
from core.state_manager import StateManager  # noqa: E402
from core.vision import TemplateLibrary, measure_topbar_peak_v  # noqa: E402
from core.watchdog import Watchdog, WatchdogMode, get_available_virtual_mb  # noqa: E402
from modules.adventure_daily import AdventureDailyTask  # noqa: E402
from modules.adventure_road import AdventureRoadTask  # noqa: E402
from modules.aether_paradise import AetherParadiseTask  # noqa: E402
from modules.arena_indigo import ArenaIndigoTask  # noqa: E402
from modules.daily_basic import DailyBasicTask  # noqa: E402
from modules.economy_free import EconomyFreeTask  # noqa: E402
from modules.elemental_trial import ElementalTrialTask  # noqa: E402
from modules.events_scanner import EventsScannerTask  # noqa: E402
from modules.fishing import FishingTask  # noqa: E402
from modules.guild import GuildTask  # noqa: E402
from modules.pocket_power import PocketPowerTask  # noqa: E402
from modules.stamina import StaminaDrainTask  # noqa: E402
from modules.town import TownTask  # noqa: E402
from modules.training import TrainingTask  # noqa: E402
from utils.telegram_bot import TelegramNotifier  # noqa: E402


def setup_logging(logs_dir: Path) -> None:
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = logs_dir / "thanthu_v32.log"
    fmt = "%(asctime)s [%(levelname)s] %(message)s"
    logging.basicConfig(
        level=logging.INFO,
        format=fmt,
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(log_file, encoding="utf-8"),
        ],
    )


def build_device_context(
    cfg: BotConfig,
    dev: DeviceConfig,
    ocr_pool: RapidOcrPool,
    templates: TemplateLibrary,
    notifier: TelegramNotifier,
    dry_run: bool = False,
) -> TaskContext:
    g = cfg.global_cfg
    w, h = int(g.get("resolution", [1280, 720])[0]), int(g.get("resolution", [1280, 720])[1])
    adb = AdbClient(
        adb_path=str(g["adb_path"]),
        device_id=dev.device_id,
        ld_index=dev.ld_index,
        ldconsole_path=str(g.get("ldconsole_path", "")),
        package_name=str(g.get("package_name", "com.fungames.thanthu")),
        activity_name=str(g.get("activity_name", "org.cocos2dx.lua.AppActivity")),
        screen_w=w,
        screen_h=h,
    )
    capture = ScreenCapture(adb, expected_w=w, expected_h=h)
    hum_cfg = cfg.schedule.get("humanizer", {})
    humanizer = Humanizer(
        offset_px=int(hum_cfg.get("offset_px", 5)),
        delay_min_sec=float(hum_cfg.get("delay_min_sec", 0.8)),
        delay_max_sec=float(hum_cfg.get("delay_max_sec", 2.0)),
    )
    safe_serial = dev.device_id.replace(":", "_")
    reset_h = int(cfg.schedule.get("reset_hour", 5))
    state = StateManager(cfg.root / "data" / f"state_{safe_serial}.json", reset_hour=reset_h, dry_run=dry_run)
    guard = DiamondGuard(
        templates=templates,
        ocr=ocr_pool,
        state=state,
        spend_policy=cfg.spend_policy,
        events_registry=cfg.events_registry,
        incidents_dir=cfg.root / "logs" / f"incidents_{safe_serial}",
        on_alert=notifier.send_alert,
    )
    navigator = Navigator(
        adb=adb,
        capture=capture,
        templates=templates,
        ocr=ocr_pool,
        humanizer=humanizer,
        regions=cfg.regions,
        dry_run=dry_run,
    )
    wd_cfg = cfg.schedule.get("watchdog", {})
    watchdog = Watchdog(
        adb=adb,
        active_timeout_sec=float(wd_cfg.get("active_timeout_sec", 180)),
        battle_timeout_sec=float(wd_cfg.get("battle_timeout_sec", 300)),
        max_restarts_before_reboot=int(wd_cfg.get("max_restarts_before_reboot", 3)),
        restart_window_minutes=float(wd_cfg.get("restart_window_minutes", 15)),
        similarity_threshold=float(wd_cfg.get("similarity_threshold", 0.99)),
        errors_dir=cfg.root / "logs" / f"errors_{safe_serial}",
        on_alert=notifier.send_alert,
    )
    ctx_engine = ContextEngine(ocr_pool, cfg.schedule, cfg.regions)
    base_logger = logging.getLogger(f"thanthu.{dev.name}")
    adapter = DeviceLoggerAdapter(base_logger, {"device_id": dev.device_id, "account": dev.account_name})
    return TaskContext(
        bot_cfg=cfg,
        device_cfg=dev,
        adb=adb,
        capture=capture,
        templates=templates,
        ocr=ocr_pool,
        humanizer=humanizer,
        state=state,
        guard=guard,
        navigator=navigator,
        watchdog=watchdog,
        context_engine=ctx_engine,
        log=adapter,
        dry_run=dry_run,
        notifier=notifier,
    )


class DeviceRunner:
    """Multi-account per-device 3-Stage orchestrator with context-aware scheduler & PAUSED Watchdog."""

    STAGE1_ORDER: Tuple[str, ...] = (
        "daily_basic",
        "town",
        "economy_free",
        "adventure_daily",
        "guild",
        "arena_indigo",
        "training",
        "stamina",
    )
    STAGE2_ORDER: Tuple[str, ...] = (
        "adventure_road",
        "elemental_trial",
        "aether_paradise",
        "events_scanner",
        "pocket_power",
    )
    STAGE3_ORDER: Tuple[str, ...] = ("fishing",)
    FULL_ORDER: Tuple[str, ...] = STAGE1_ORDER + STAGE2_ORDER + STAGE3_ORDER

    def __init__(self, ctx: TaskContext) -> None:
        self.ctx = ctx
        self.tasks: Dict[str, BaseTask] = {
            "daily_basic": DailyBasicTask(ctx),
            "town": TownTask(ctx),
            "economy_free": EconomyFreeTask(ctx),
            "adventure_daily": AdventureDailyTask(ctx),
            "guild": GuildTask(ctx),
            "arena_indigo": ArenaIndigoTask(ctx),
            "training": TrainingTask(ctx),
            "stamina": StaminaDrainTask(ctx),
            "adventure_road": AdventureRoadTask(ctx),
            "elemental_trial": ElementalTrialTask(ctx),
            "aether_paradise": AetherParadiseTask(ctx),
            "events_scanner": EventsScannerTask(ctx),
            "pocket_power": PocketPowerTask(ctx),
            "fishing": FishingTask(ctx),
        }
        self._last_break_ts = time.monotonic()
        self._last_ram_reboot_ts = 0.0

    @classmethod
    def modules_for_stage(cls, stage: str = "all") -> Tuple[str, ...]:
        s = (stage or "all").lower()
        if s == "1":
            return cls.STAGE1_ORDER
        if s == "2":
            return cls.STAGE2_ORDER
        if s == "3":
            return cls.STAGE3_ORDER
        return cls.FULL_ORDER

    def refresh_context(self, ensure_home: bool = True) -> tuple[dict, ContextPlan]:
        if ensure_home and not self.ctx.dry_run:
            self.ctx.navigator.go_home()
        frame = self.ctx.capture.grab()
        self.ctx.watchdog.beat(frame)
        snap = self.ctx.context_engine.sense_lobby(frame)
        plan = self.ctx.context_engine.build_plan(snap, self.ctx.state)
        for task in self.tasks.values():
            task.set_flex_plan(plan)
        self.ctx.state.record_context(snap.to_dict(), plan.to_dict())
        self.ctx.log.info(
            "Snapshot: Gold=%s KC=%s Stam=%s | drain_now=%s elem_due=%s feast=%s snipe=%s",
            snap.gold_raw,
            snap.diamonds_raw,
            snap.stamina_raw,
            plan.drain_stamina_now,
            plan.elemental_recheck_due,
            plan.active_feast_windows,
            plan.arena_snipe_window,
        )
        return snap.to_dict(), plan

    def _refresh_time_flags(self, plan: ContextPlan) -> None:
        """Keep time-sensitive flags fresh during long multi-module runs without extra screencaps."""
        now = dt.datetime.now()
        sched = self.ctx.bot_cfg.schedule
        reset_h = int(sched.get("reset_hour", 5))
        cooldown_m = int(sched.get("reset_cooldown_minutes", 15))
        plan.in_reset_cooldown = (now.hour == reset_h and now.minute < cooldown_m)
        snipe_h = int(sched.get("arena_snipe_hour", 21))
        plan.arena_snipe_window = (now.hour == snipe_h and now.minute <= 25)
        plan.active_feast_windows = [
            str(win["name"])
            for win in sched.get("poke_feast_windows", [])
            if int(win["start_hour"]) <= now.hour < int(win["end_hour"])
        ]

    def run_once(self, only_module: Optional[str] = None, stage: str = "all") -> bool:
        self.ctx.adb.ensure_connected()
        self.ctx.adb.probe_touch_device()
        self.ctx.watchdog.set_mode(WatchdogMode.ACTIVE)
        if self.ctx.dry_run and not self.ctx.adb.is_game_foreground():
            self.ctx.log.warning(
                "Game %s chưa mở trên màn hình (đang ở Launcher/app khác) -> dry-run sẽ chỉ kiểm tra luồng an toàn.",
                self.ctx.adb.package_name,
            )
        _, plan = self.refresh_context(ensure_home=(only_module is None))

        if only_module:
            task = self.tasks.get(only_module)
            if task is None:
                raise ValueError(f"Module không tồn tại: {only_module}")
            return task.run()

        order = list(self.modules_for_stage(stage))
        if plan.drain_stamina_now and "stamina" in order:
            order.remove("stamina")
            order.insert(0, "stamina")
            self.ctx.log.info("Auto-Flex: Thể lực >=85%% -> ưu tiên chạy `stamina` trước.")

        for name in order:
            self._refresh_time_flags(plan)
            self.tasks[name].set_flex_plan(plan)
            ok = self.tasks[name].run()
            if not ok:
                self.ctx.log.error("Dừng pipeline tại `%s` do cảnh báo Kim Cương!", name)
                return False

        if stage == "all" and not self.ctx.dry_run:
            snap_post, plan_post = self.refresh_context(ensure_home=False)
            if plan_post.drain_stamina_now:
                self.ctx.log.info(
                    "[Auto-Flex] Thể lực sau sự kiện đạt %s -> xả thể lực trước khi chốt nhiệm vụ.",
                    snap_post.get("stamina_raw"),
                )
                self.tasks["stamina"].run()
            self._refresh_time_flags(plan)
            db = self.tasks.get("daily_basic")
            if isinstance(db, DailyBasicTask):
                db.claim_final_quests_only()
        return True

    def _send_daily_report(self, snap_d: dict, stage: str) -> None:
        if self.ctx.dry_run or self.ctx.notifier is None:
            return
        if self.ctx.state.is_done_today("daily_report_sent"):
            return
        done_keys = [k for k, v in self.ctx.state.data.get("daily_done", {}).items() if v]
        lines = [
            f"Pipeline Chặng `{stage}` hoàn tất an toàn.",
            f"Tài nguyên cuối phiên: Gold={snap_d.get('gold_raw')} | KC={snap_d.get('diamonds_raw')} | Thể lực={snap_d.get('stamina_raw')}",
            f"Mục hoàn thành hôm nay ({len(done_keys)}): {', '.join(sorted(done_keys))}",
        ]
        self.ctx.notifier.send_daily_summary(
            self.ctx.device_cfg.name,
            self.ctx.device_cfg.account_name,
            lines,
        )
        self.ctx.state.mark_done_today("daily_report_sent")

    def run_scheduled_cycle(self, stage: str = "all") -> None:
        self.ctx.adb.ensure_connected()
        if not self.ctx.dry_run and not self.ctx.adb.is_game_foreground():
            self.ctx.log.warning("Game %s không ở foreground -> khởi chạy lại & về Sảnh.", self.ctx.adb.package_name)
            self.ctx.adb.launch_game(wait_seconds=8.0)
            self.ctx.navigator.go_home()
        snap_d, plan = self.refresh_context(ensure_home=False)
        if plan.in_reset_cooldown:
            self.ctx.log.info("Đang trong reset cooldown -> bỏ qua chu kỳ này.")
            return

        if not self.ctx.state.is_done_today("daily_full_pipeline"):
            if self.run_once(stage=stage) and not self.ctx.dry_run:
                self.ctx.state.mark_done_today("daily_full_pipeline")
                end_snap, _ = self.refresh_context(ensure_home=False)
                self._send_daily_report(end_snap, stage=stage)
            return

        if plan.drain_stamina_now:
            self.ctx.log.info("Thể lực tràn (%s) -> chạy xả thể lực ngay.", snap_d.get("stamina_raw"))
            self.tasks["stamina"].run()

        if plan.elemental_recheck_due and not self.ctx.state.is_done_today("elemental_trial"):
            self.ctx.log.info("Đến hạn kiểm tra lại phòng Nguyên tố đang giữ -> kiểm tra đồng đội.")
            self.tasks["elemental_trial"].run()

        for win in plan.active_feast_windows:
            key = f"feast_{win}"
            if not self.ctx.state.is_done_today(key):
                if self.tasks["daily_basic"].run() and not self.ctx.dry_run:
                    self.ctx.state.mark_done_today(key)

        if plan.arena_snipe_window and not self.ctx.state.is_done_today("arena_snipe_21h"):
            if self.tasks["arena_indigo"].run() and not self.ctx.dry_run:
                self.ctx.state.mark_done_today("arena_snipe_21h")

        grid_interval = float(self.ctx.bot_cfg.schedule.get("row2_full_grid_scan_interval_minutes", 360))
        if self.ctx.state.should_run_interval("periodic_events_scan", grid_interval):
            if self.tasks["events_scanner"].run() and not self.ctx.dry_run:
                self.ctx.state.mark_ran("periodic_events_scan")

    def _check_host_memory_guard(self, min_free_mb: float, cooldown_sec: float = 900.0) -> bool:
        """Proactively restart LDPlayer when Windows available commit memory drops below threshold."""
        if self.ctx.dry_run or min_free_mb <= 0:
            return False
        now = time.monotonic()
        if self._last_ram_reboot_ts > 0.0 and (now - self._last_ram_reboot_ts) < cooldown_sec:
            return False
        avail_mb = get_available_virtual_mb()
        if avail_mb is not None and avail_mb < min_free_mb:
            self._last_ram_reboot_ts = now
            self.ctx.log.warning(
                "[RAM Guard] FreeVirtualMemory thấp (%.0f MB < %.0f MB) -> chủ động quit+launch LDPlayer để giải phóng RAM!",
                avail_mb,
                min_free_mb,
            )
            self.ctx.adb.reboot_emulator()
            self.ctx.capture._prefer_socket = None
            self.ctx.capture._prefer_raw = None
            try:
                self.ctx.adb.ensure_connected()
                self.ctx.adb.launch_game(wait_seconds=12.0)
                self.ctx.navigator.go_home()
            except Exception as exc:
                self.ctx.log.warning("[RAM Guard] Khởi chạy lại game sau reboot chưa hoàn tất: %s", exc)
            return True
        return False

    def loop_forever(self, stage: str = "all") -> None:
        sched = self.ctx.bot_cfg.schedule
        interval = int(sched.get("loop_interval_seconds", 60))
        min_free_virtual_mb = float(sched.get("min_free_virtual_mb", 512))
        rest_cfg = sched.get("rest_break", {})
        rest_enabled = bool(rest_cfg.get("enabled", False))
        every_sec = float(rest_cfg.get("every_minutes", 120)) * 60.0
        rest_sec = float(rest_cfg.get("duration_minutes", 15)) * 60.0

        while True:
            try:
                self._check_host_memory_guard(min_free_virtual_mb)
                self.ctx.watchdog.set_mode(WatchdogMode.ACTIVE)
                self.run_scheduled_cycle(stage=stage)
            except KeyboardInterrupt:
                self.ctx.log.info("Nhận tín hiệu dừng (KeyboardInterrupt) -> thoát loop an toàn.")
                break
            except Exception as exc:
                self.ctx.log.exception("Lỗi chu kỳ loop: %s", exc)
            finally:
                try:
                    self.ctx.adb.touch_up()
                except Exception:
                    pass
                self.ctx.watchdog.set_mode(WatchdogMode.PAUSED)
                gc.collect()

            try:
                if rest_enabled and (time.monotonic() - self._last_break_ts) >= every_sec:
                    self.ctx.log.info("Nghỉ giải lao %.0f phút (Watchdog PAUSED)...", rest_sec / 60.0)
                    time.sleep(rest_sec)
                    self._last_break_ts = time.monotonic()
                else:
                    self.ctx.log.info("Ngủ %d giây chờ chu kỳ tiếp (Watchdog PAUSED)...", interval)
                    time.sleep(interval)
            except KeyboardInterrupt:
                self.ctx.log.info("Nhận tín hiệu dừng trong lúc ngủ -> thoát loop an toàn.")
                break

        try:
            self.ctx.adb.close_touch_shell()
        finally:
            self.ctx.watchdog.set_mode(WatchdogMode.PAUSED)


def check_core_for_device(ctx: TaskContext) -> str:
    ctx.adb.ensure_connected()
    caps = ctx.adb.probe_touch_device()
    game_fg = ctx.adb.is_game_foreground()
    if not game_fg:
        ctx.log.warning(
            "Game %s chưa chạy foreground (đang ở Launcher/app khác) -> hãy mở game vào Sảnh chính trước khi chạy bot.",
            ctx.adb.package_name,
        )
    latencies: List[float] = []
    frame = None
    for _ in range(5):
        frame = ctx.capture.grab()
        latencies.append(ctx.capture.last_latency_ms)
    assert frame is not None
    avg_ms = sum(latencies) / len(latencies)
    rois = ctx.bot_cfg.regions.get("rois", {})
    peak_v = measure_topbar_peak_v(frame, roi=tuple(rois.get("top_bar_luminance", (735, 10, 1225, 52))))
    scr_state = ctx.navigator.detect_state(frame)
    snap = ctx.context_engine.sense_lobby(frame)
    plan = ctx.context_engine.build_plan(snap, ctx.state)
    d_val, d_raw = ctx.guard.read_diamonds_stable(ctx.capture.grab, rois=rois, delay_sec=0.15, max_tries=2)
    row2_dots = ctx.ocr.scan_strip_red_dots_first(
        frame,
        red_dot_roi=tuple(rois.get("row2_red_dot_roi", (180, 140, 1265, 220))),
        label_y_band=(212, 275),
        icon_y=int(rois.get("row2_icon_y", 185)),
    )
    wd_status = ctx.watchdog.check(frame)
    ctx.state.record_context(snap.to_dict(), plan.to_dict())
    summary = (
        f"[{ctx.device_cfg.name} | {ctx.adb.device_id}] "
        f"game_fg={game_fg} capture={ctx.capture.last_mode} avg={avg_ms:.1f}ms | "
        f"touch={caps.device_path}(proto={caps.protocol}, max={caps.max_x}x{caps.max_y}) | "
        f"state={scr_state.value} peakV={peak_v:.1f} | "
        f"res=(Gold={snap.gold_raw}, KC={d_raw}[{d_val}], Stam={snap.stamina_raw} drain={plan.drain_stamina_now}) | "
        f"row2_dots={len(row2_dots)} watchdog={wd_status}"
    )
    ctx.log.info("CORE CHECK OK: %s", summary)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Thần Thú Origin Bot v3.2 (Multi-Account 3 Stages)")
    parser.add_argument("--list-devices", action="store_true", help="Liệt kê các giả lập cấu hình")
    parser.add_argument("--list-modules", action="store_true", help="Liệt kê các module theo Chặng")
    parser.add_argument("--check-core", action="store_true", help="Kiểm tra nhanh toàn bộ tầng Core")
    parser.add_argument("--once", action="store_true", help="Chạy 1 chu kỳ trên các device đang bật")
    parser.add_argument("--loop", action="store_true", help="Chạy treo máy liên tục theo lịch")
    parser.add_argument("--module", default=None, help="Chạy riêng 1 module cụ thể")
    parser.add_argument("--stage", choices=["1", "2", "3", "all"], default="all", help="Chọn Chặng chạy (1, 2, 3 hoặc all)")
    parser.add_argument("--device", default=None, help="Chỉ chạy 1 device_id cụ thể (vd: emulator-5556)")
    parser.add_argument("--max-workers", type=int, default=None, help="Số tab chạy song song tối đa")
    parser.add_argument("--dry-run", action="store_true", help="Chạy thử không chạm màn hình / không ghi state")
    args = parser.parse_args()

    setup_logging(BOT_ROOT / "logs")
    cfg = load_bot_config(BOT_ROOT)

    if args.list_devices:
        for d in cfg.devices:
            print(f"- {d.name} | device_id={d.device_id} | ld_index={d.ld_index} | account={d.account_name} | {'ENABLED' if d.enabled else 'DISABLED'}")
        return 0

    if args.list_modules:
        for m in DeviceRunner.modules_for_stage(args.stage):
            print(f"- {m}")
        return 0

    enabled = [d for d in cfg.devices if d.enabled and (args.device is None or d.device_id == args.device)]
    if not enabled:
        logging.error("Không có device phù hợp đang bật trong config/devices.yaml.")
        return 1

    per_tabs = max(1, int(cfg.global_cfg.get("ocr_workers_per_tabs", 3)))
    ocr_pool = RapidOcrPool(num_workers=max(1, (len(enabled) + per_tabs - 1) // per_tabs))
    templates = TemplateLibrary(cfg.root / "templates")
    tg_cfg = cfg.telegram
    notifier = TelegramNotifier(
        enabled=bool(tg_cfg.get("enabled", False)),
        bot_token=str(tg_cfg.get("bot_token", "")),
        chat_id=str(tg_cfg.get("chat_id", "")),
    )
    contexts = [build_device_context(cfg, dev, ocr_pool, templates, notifier, dry_run=args.dry_run) for dev in enabled]
    cfg_parallel = int(cfg.global_cfg.get("max_parallel_devices", 2))
    req_parallel = args.max_workers if (args.max_workers is not None and args.max_workers > 0) else cfg_parallel
    max_workers = min(len(contexts), max(1, req_parallel))

    if args.check_core:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            for fut in as_completed([pool.submit(check_core_for_device, c) for c in contexts]):
                print(fut.result())
        return 0

    runners = [DeviceRunner(c) for c in contexts]
    if args.once or args.module:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futs = {pool.submit(r.run_once, args.module, args.stage): r.ctx.device_cfg.name for r in runners}
            for fut in as_completed(futs):
                ok = fut.result()
                print(f"[{futs[fut]}] run_once(stage={args.stage}, module={args.module or 'ALL'}) -> {'OK' if ok else 'HALTED_BY_GUARD'}")
        return 0

    if args.loop:
        if len(runners) == 1:
            runners[0].loop_forever(stage=args.stage)
        else:
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                futs = [pool.submit(r.loop_forever, args.stage) for r in runners]
                for fut in as_completed(futs):
                    fut.result()
        return 0

    print("Dùng --list-devices, --list-modules, --check-core, --once [--stage 1|2|3|all], --module <tên> hoặc --loop.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
