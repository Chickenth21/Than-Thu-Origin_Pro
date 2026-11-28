from __future__ import annotations

import datetime as dt
import io
import logging
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

BOT_ROOT = Path(__file__).resolve().parents[1]
if str(BOT_ROOT) not in sys.path:
    sys.path.insert(0, str(BOT_ROOT))

from core.adb_client import AdbClient, TouchCapabilities
from core.base_task import DeviceLoggerAdapter, TaskContext
from core.config_loader import DeviceConfig, load_bot_config
from core.context_engine import ContextEngine
from core.diamond_guard import DiamondGuard
from core.humanizer import Humanizer
from core.navigator import Navigator, ScreenState
from core.ocr_engine import RapidOcrPool
from core.state_manager import StateManager
from core.vision import TemplateLibrary, is_screen_dimmed
from core.watchdog import Watchdog, WatchdogMode
from main import DeviceRunner
from modules.aether_paradise import AetherParadiseTask
from modules.elemental_trial import ElementalTrialTask, parse_reset_timer_seconds, score_element_node
from modules.events_plugins import load_enabled_plugins
from modules.events_plugins.pocket_search import plan_lucky_flip_next_cells
from modules.fishing import FishingTask
from utils.telegram_bot import TelegramNotifier


class _DummyCapture:
    def grab(self) -> np.ndarray:
        return np.zeros((720, 1280, 3), dtype=np.uint8)


class _DummyStdin(io.StringIO):
    def flush(self) -> None:
        return None


class _DummyProc:
    def __init__(self) -> None:
        self.stdin = _DummyStdin()

    def poll(self):
        return None


class AllStagesAcceptanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cfg = load_bot_config(BOT_ROOT)
        cls.ocr = RapidOcrPool(num_workers=1)
        cls.templates = TemplateLibrary(BOT_ROOT / "templates")

    def _make_ctx(self, tmp_dir: Path, device_id: str = "emulator-5556", alerts: list | None = None) -> TaskContext:
        dev = DeviceConfig(name=f"Tab-{device_id}", device_id=device_id, ld_index=1, account_name="TestAcc", enabled=True)
        adb = AdbClient("D:\\LDPlayer\\LDPlayer9\\adb.exe", device_id=device_id, ld_index=1)
        cap = _DummyCapture()
        hum = Humanizer(offset_px=2, delay_min_sec=0.0, delay_max_sec=0.0)
        state = StateManager(tmp_dir / f"state_{device_id}.json", reset_hour=5, dry_run=False)
        notifier = TelegramNotifier(enabled=False)

        def _alert(msg: str, img_path: str | None = None) -> None:
            if alerts is not None:
                alerts.append((msg, img_path))

        guard = DiamondGuard(
            templates=self.templates,
            ocr=self.ocr,
            state=state,
            spend_policy=self.cfg.spend_policy,
            events_registry=self.cfg.events_registry,
            incidents_dir=tmp_dir / f"incidents_{device_id}",
            on_alert=_alert,
        )
        nav = Navigator(adb=adb, capture=cap, templates=self.templates, ocr=self.ocr, humanizer=hum, regions=self.cfg.regions, dry_run=True)
        wd = Watchdog(adb=adb, errors_dir=tmp_dir / f"errors_{device_id}", on_alert=_alert)
        ce = ContextEngine(self.ocr, self.cfg.schedule, self.cfg.regions)
        log = DeviceLoggerAdapter(logging.getLogger(f"test.{device_id}"), {"device_id": device_id, "account": "TestAcc"})
        return TaskContext(
            bot_cfg=self.cfg,
            device_cfg=dev,
            adb=adb,
            capture=cap,  # type: ignore[arg-type]
            templates=self.templates,
            ocr=self.ocr,
            humanizer=hum,
            state=state,
            guard=guard,
            navigator=nav,
            watchdog=wd,
            context_engine=ce,
            log=log,
            dry_run=True,
            notifier=notifier,
        )

    # Test 1: 1-KC sub-10k leak detection & Layer 1 paid button traps
    def test_1_diamond_1kc_leak_and_paid_traps(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            alerts: list = []
            ctx = self._make_ctx(Path(td), alerts=alerts)
            ev_img = np.zeros((720, 1280, 3), dtype=np.uint8)

            # Even 1 KC drop under 10,000 must trigger leak lock & save evidence
            ok = ctx.guard.verify_module_spend(
                module_name="adventure_road",
                before_val=9500.0,
                before_raw="9500",
                after_val=9499.0,
                after_raw="9499",
                evidence_img=ev_img,
                allowed_kc=0.0,
            )
            self.assertFalse(ok)
            self.assertTrue(ctx.state.is_module_locked_today("adventure_road"))
            self.assertEqual(len(alerts), 1)
            self.assertTrue(Path(alerts[0][1]).exists())

            # Compact K rounding tolerance: 100.44K -> 100.43K allowed within display step
            ok_compact = ctx.guard.verify_module_spend(
                module_name="guild",
                before_val=100440.0,
                before_raw="100.44K",
                after_val=100430.0,
                after_raw="100.43K",
                evidence_img=ev_img,
                allowed_kc=0.0,
            )
            self.assertTrue(ok_compact)

            # Layer 1 blue pixel diamond detection strictly inside ROI
            paid_frame = np.zeros((720, 1280, 3), dtype=np.uint8)
            paid_frame[300:340, 500:560] = (230, 180, 20)  # Blue/cyan HSV ~ 97
            self.assertTrue(ctx.guard.has_paid_marker(paid_frame, (490, 290, 580, 350), check_ocr=False))
            self.assertFalse(ctx.guard.has_paid_marker(paid_frame, (100, 100, 200, 200), check_ocr=False))

    # Test 2: False-positive / Reverse trap (free claims allowed, spend prompts blocked)
    def test_2_reverse_trap_whitelist_and_post_click(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td))
            for free_lbl in ("Nhận", "Nhận tất cả", "Nhận nhanh", "Miễn phí", "Điểm danh", "Mở"):
                self.assertTrue(ctx.guard.is_safe_generic_claim(free_lbl), msg=free_lbl)
            for paid_lbl in ("Đổi", "Trao đổi", "Rút 1 lần", "Quay", "Mua ngay", "10 FXu", "Phát lì xì", "Từ bỏ"):
                self.assertFalse(ctx.guard.is_safe_generic_claim(paid_lbl), msg=paid_lbl)

            blank = np.zeros((720, 1280, 3), dtype=np.uint8)
            # Reward overlay suppresses post-click false abort
            self.assertIsNone(ctx.guard.post_click_spend_prompt(blank, lambda _: True))

            # Stamina quest description containing "tieu hao 300 the luc" must NOT trigger false Diamond abort
            stamina_quest_img = np.full((720, 1280, 3), 240, dtype=np.uint8)
            cv2.putText(
                stamina_quest_img,
                "1386/300 tieu hao 300 the luc",
                (380, 330),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.85,
                (20, 20, 20),
                2,
            )
            self.assertIsNone(ctx.guard.post_click_spend_prompt(stamina_quest_img, lambda _: False))

            # Real Diamond spend dialog MUST still trigger abort immediately
            real_spend_img = np.full((720, 1280, 3), 240, dtype=np.uint8)
            cv2.putText(
                real_spend_img,
                "Xac nhan tieu hao 50 KC mua?",
                (370, 330),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.85,
                (20, 20, 20),
                2,
            )
            self.assertIsNotNone(ctx.guard.post_click_spend_prompt(real_spend_img, lambda _: False))

    # Test 3: Day/Night lobby peak luminance & EXIT_CONFIRM detection
    def test_3_day_night_luminance_and_exit_confirm(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td))
            bright_lobby = np.zeros((720, 1280, 3), dtype=np.uint8)
            bright_lobby[15:48, 740:1220] = (240, 240, 240)
            self.assertFalse(is_screen_dimmed(bright_lobby, baseline_v=238.0, ratio_thresh=0.65))

            night_lobby = np.zeros((720, 1280, 3), dtype=np.uint8)
            night_lobby[:, :] = (20, 20, 45)  # Dark night background
            night_lobby[18:45, 760:1200] = (238, 238, 238)  # Bright resource text stays invariant
            self.assertFalse(is_screen_dimmed(night_lobby, baseline_v=238.0, ratio_thresh=0.65))
            self.assertEqual(ctx.navigator.detect_state(night_lobby), ScreenState.MENU)

            dimmed_modal = np.zeros((720, 1280, 3), dtype=np.uint8)
            dimmed_modal[18:45, 760:1200] = (115, 115, 115)  # Dimmed by modal backdrop
            self.assertTrue(is_screen_dimmed(dimmed_modal, baseline_v=238.0, ratio_thresh=0.65))
            self.assertEqual(ctx.navigator.detect_state(dimmed_modal), ScreenState.UNKNOWN)

            exit_dialog = np.full((720, 1280, 3), 240, dtype=np.uint8)
            cv2.putText(exit_dialog, "Thoat game?", (430, 350), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (20, 20, 20), 3)
            self.assertEqual(ctx.navigator.detect_state(exit_dialog), ScreenState.EXIT_CONFIRM)

    # Test 4: Watchdog 3-state + reboot, Atomic State reset 05:00 & Elemental Boss S Keep-Room
    def test_4_watchdog_atomic_state_and_elemental_keep_room(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td))
            wd = ctx.watchdog
            blank = np.zeros((720, 1280, 3), dtype=np.uint8)
            wd.set_mode(WatchdogMode.PAUSED)
            self.assertEqual(wd.check(blank, now_ts=1000.0), "paused")
            wd.set_mode(WatchdogMode.IN_BATTLE)
            self.assertEqual(wd.current_timeout(), 300.0)
            wd.set_mode(WatchdogMode.ACTIVE)
            self.assertEqual(wd.current_timeout(), 180.0)

            restarted = {"count": 0}
            rebooted = {"count": 0}
            wd.adb.restart_game = lambda wait_seconds=8.0: restarted.__setitem__("count", restarted["count"] + 1)  # type: ignore[method-assign]
            wd.adb.reboot_emulator = lambda wait_seconds=35.0: rebooted.__setitem__("count", rebooted["count"] + 1) or True  # type: ignore[method-assign]
            # Prime frame at t=100, then trigger 2 restarts and 1 reboot at 200s intervals
            self.assertEqual(wd.check(blank, now_ts=100.0), "ok")
            self.assertEqual(wd.check(blank, now_ts=300.0), "restarted_game")
            self.assertEqual(wd.check(blank, now_ts=310.0), "ok")
            self.assertEqual(wd.check(blank, now_ts=510.0), "restarted_game")
            self.assertEqual(wd.check(blank, now_ts=520.0), "ok")
            self.assertEqual(wd.check(blank, now_ts=720.0), "rebooted_emulator")
            self.assertEqual(restarted["count"], 2)
            self.assertEqual(rebooted["count"], 1)

            # Elemental Trial Boss S priority + timer parsing + 12-min periodic recheck
            s_score, s_tier, s_name = score_element_node("Rồng", "Bậc S", has_gold_s_badge=True)
            a_score, a_tier, _ = score_element_node("Băng", "Bậc A", has_gold_s_badge=False)
            self.assertEqual(s_tier, "S")
            self.assertEqual(a_tier, "A")
            self.assertEqual(s_name, "Rồng")
            self.assertGreater(s_score, a_score)
            self.assertEqual(parse_reset_timer_seconds("Đặt lại trong: 01:25:30"), 5130)
            self.assertEqual(parse_reset_timer_seconds("12:05"), 725)

            exp_future = (dt.datetime.now() + dt.timedelta(minutes=45)).isoformat(timespec="seconds")
            ctx.state.update_elemental_room("Rồng", "S", exp_future, 2)
            ctx.state.data["elemental_room"]["last_checked"] = (dt.datetime.now() - dt.timedelta(minutes=13)).isoformat(timespec="seconds")
            self.assertTrue(ctx.state.is_elemental_recheck_due(recheck_minutes=12.0))
            _ = ElementalTrialTask(ctx)

    # Test 5: Fishing hold_touch finally release + Fishing Bar + Aether 4-card split
    def test_5_fishing_touch_safety_bar_and_aether_cards(self) -> None:
        for proto in ("B", "A"):
            adb = AdbClient("D:\\LDPlayer\\LDPlayer9\\adb.exe", device_id="emulator-5556")
            adb._touch_caps = TouchCapabilities(device_path="/dev/input/event2", max_x=1279, max_y=719, protocol=proto)
            proc = _DummyProc()
            adb._touch_proc = proc  # type: ignore[assignment]

            with self.assertRaises(RuntimeError):
                with adb.hold_touch(1160, 565):
                    raise RuntimeError("Simulated crash while holding bar")

            sent = proc.stdin.getvalue()
            self.assertFalse(adb._holding)
            if proto == "B":
                self.assertIn("sendevent /dev/input/event2 3 57 1", sent)
                self.assertIn("sendevent /dev/input/event2 3 57 -1", sent)
            else:
                self.assertIn("sendevent /dev/input/event2 1 330 1", sent)
                self.assertIn("sendevent /dev/input/event2 1 330 0", sent)

        # Synthetic fishing bar detection
        bar_img = np.zeros((720, 1280, 3), dtype=np.uint8)
        bar_img[125:150, 675:700] = (0, 0, 255)  # Bright red cap
        bar_img[160:570, 670:705] = (180, 180, 180)
        bar_img[245:255, 672:700] = (255, 255, 255)  # White fish icon around y=250
        bar_img[340:356, 672:700] = (30, 30, 30)     # Dark hook bar around y=348
        active, fish_y, hook_y, _ = FishingTask.detect_fishing_bar(bar_img)
        self.assertTrue(active)
        self.assertIsNotNone(fish_y)
        self.assertIsNotNone(hook_y)
        self.assertAlmostEqual(fish_y or 0, 250, delta=6)
        self.assertAlmostEqual(hook_y or 0, 348, delta=6)

        # Synthetic Aether wide cyan merged band (width ~1100px -> split into 4 cards)
        aether_img = np.zeros((720, 1280, 3), dtype=np.uint8)
        aether_img[200:245, 70:1190] = (230, 210, 40)  # Cyan BGR
        cards = AetherParadiseTask.scan_card_band(aether_img, 195, 248, 175, 255)
        self.assertEqual(len(cards), 4)

        with tempfile.TemporaryDirectory() as td:
            atask = AetherParadiseTask(self._make_ctx(Path(td)))
            kind, sc = atask.score_card("Buff", "Rồng tăng +30% tốc độ, hồi máu khi hạ gục")
            self.assertEqual(kind, "buff")
            self.assertGreater(sc, 300.0)

    # Test 6: Multi-instance concurrency + 4 hot plugins + DeviceRunner 11 modules
    def test_6_multi_instance_plugins_and_runner_registry(self) -> None:
        plugins = load_enabled_plugins(self.cfg.events_registry)
        self.assertEqual([p.name for p in plugins], ["lucky_box", "carnival", "mystery_explore", "pocket_search"])
        self.assertEqual(plan_lucky_flip_next_cells([(2, 0)], {(0, 0), (1, 0), (2, 0)}), [(2, 1), (2, 2), (2, 3), (2, 4)])

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ctxs = [self._make_ctx(root, device_id=f"emulator-{p}") for p in (5556, 5558, 5560)]

            def _worker(c: TaskContext) -> tuple[str, int]:
                runner = DeviceRunner(c)
                c.state.mark_done_today(f"done_{c.device_cfg.device_id}")
                txt = c.ocr.normalize_vn("Thiên đường Aether")
                self.assertIn("aether", txt)
                return c.device_cfg.device_id, len(runner.tasks)

            with ThreadPoolExecutor(max_workers=3) as pool:
                results = list(pool.map(_worker, ctxs))

            self.assertEqual(len(results), 3)
            for dev_id, count in results:
                self.assertEqual(count, 11)
                self.assertTrue((root / f"state_{dev_id}.json").exists())

            self.assertEqual(len(DeviceRunner.modules_for_stage("1")), 6)
            self.assertEqual(len(DeviceRunner.modules_for_stage("2")), 4)
            self.assertEqual(len(DeviceRunner.modules_for_stage("3")), 1)
            self.assertEqual(len(DeviceRunner.modules_for_stage("all")), 11)


if __name__ == "__main__":
    unittest.main()
