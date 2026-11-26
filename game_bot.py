import gc
import json
import logging
import time
from pathlib import Path
from typing import Dict, List, Optional

import cv2
import numpy as np

from adb_client import AdbClient
from vision import (
    ROI,
    evaluate_nurture_result,
    find_all_templates,
    find_red_dots,
    find_template,
    has_diamond_cost_prompt,
    is_stone_enough_in_source,
    load_image,
)

logger = logging.getLogger(__name__)


class ThanthuBot:
    """
    Automation bot for Thần Thú Origin (1280x720):
    1) Phase 1: Daily quests first (Mail, Friends, Town, Free Tu Bao, Guild Mid Donate 5/5,
       Free Diamond Gacha + Gold Gacha FULL, All Adventure modes, Arena, Training red dots, Quests).
    2) Phase 2: Buy full daily Stamina.
    3) Phase 3: Farm missing breakthrough stones (stops immediately when GREEN enough) ->
       Breakthrough -> Upgrade Core Team + Smart Nurture (Normal mode only).
    """

    def __init__(self, config_path: Path, dry_run: bool = False) -> None:
        self.root = config_path.parent
        self.cfg = json.loads(config_path.read_text(encoding="utf-8"))
        self.dry_run = dry_run
        self.adb = AdbClient(
            adb_path=self.cfg["adb_path"],
            serial=self.cfg.get("device_serial", ""),
            package_name=self.cfg.get("package_name", "com.fungames.thanthu"),
            tap_jitter=int(self.cfg.get("tap_jitter", 3)),
        )
        self.coords: Dict[str, List[int]] = self.cfg["lobby_coords"]
        self.diamond_cfg = self.cfg.get("diamond_guard", {})
        self.diamond_thresh = float(self.diamond_cfg.get("match_threshold", 0.75))
        self.templates = self._load_templates()

    def _load_templates(self) -> Dict[str, np.ndarray]:
        tdir = self.root / "templates"
        loaded: Dict[str, np.ndarray] = {}
        if not tdir.exists():
            return loaded
        for p in sorted(tdir.glob("*.png")):
            loaded[p.stem] = load_image(p)
        logger.info("Đã nạp %d ảnh mẫu từ %s", len(loaded), tdir)
        return loaded

    def _t(self, name: str) -> Optional[np.ndarray]:
        return self.templates.get(name)

    def _tap(self, x: int, y: int, label: str = "", delay: float = 0.8) -> None:
        if self.dry_run:
            logger.info("[DRY-RUN] Sẽ chạm (%d, %d) %s", x, y, label)
            return
        if label:
            logger.debug("Chạm (%d, %d) - %s", x, y, label)
        self.adb.tap(x, y, delay=delay)

    def _has_diamond_in(self, img: np.ndarray, roi: ROI = (220, 140, 1060, 680)) -> bool:
        for tmpl_name in ("icon_diamond_cost", "icon_diamond_top", "icon_diamond_aether"):
            tmpl = self._t(tmpl_name)
            if has_diamond_cost_prompt(img, tmpl, threshold=self.diamond_thresh, roi=roi):
                return True
        return False

    def _safe_tap_no_diamond(
        self,
        x: int,
        y: int,
        label: str = "",
        roi: ROI = (220, 140, 1060, 680),
        delay: float = 1.0,
    ) -> bool:
        """Strictly refuse to tap if any Diamond icon appears inside roi."""
        img = self.adb.screencap_bgr()
        if self._has_diamond_in(img, roi=roi):
            logger.warning("[SAFETY] Chặn thao tác '%s' tại (%d, %d) để bảo toàn Kim Cương!", label, x, y)
            return False
        self._tap(x, y, label=label, delay=delay)
        return True

    @staticmethod
    def _is_top_left_back_circle(img: np.ndarray) -> bool:
        ring = img[18:78, 32:94]
        hsv = cv2.cvtColor(ring, cv2.COLOR_BGR2HSV)
        mask = ((hsv[:, :, 0] <= 22) | (hsv[:, :, 0] >= 165)) & (hsv[:, :, 1] >= 80) & (hsv[:, :, 2] >= 140)
        return int(np.count_nonzero(mask)) > 150

    @staticmethod
    def _is_pink_close_808_190(img: np.ndarray) -> bool:
        patch = img[172:208, 790:826]
        hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
        pink = ((hsv[:, :, 0] >= 150) | (hsv[:, :, 0] <= 12)) & (hsv[:, :, 1] >= 100) & (hsv[:, :, 2] >= 150)
        center = hsv[10:26, 10:26]
        white_x = (center[:, :, 1] <= 55) & (center[:, :, 2] >= 220)
        return int(np.count_nonzero(pink)) > 150 and int(np.count_nonzero(white_x)) >= 25

    @staticmethod
    def _is_coral_x(img: np.ndarray, cx: int, cy: int) -> bool:
        patch = img[max(0, cy - 22):min(720, cy + 22), max(0, cx - 22):min(1280, cx + 22)]
        hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
        ox = ((hsv[:, :, 0] <= 20) | (hsv[:, :, 0] >= 165)) & (hsv[:, :, 1] >= 100) & (hsv[:, :, 2] >= 150)
        return int(np.count_nonzero(ox)) > 140

    @staticmethod
    def _is_orange_btn(img: np.ndarray, x: int, y: int) -> bool:
        patch = img[max(0, y - 16):min(720, y + 16), max(0, x - 45):min(1280, x + 45)]
        hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
        orange = ((hsv[:, :, 0] <= 20) | (hsv[:, :, 0] >= 170)) & (hsv[:, :, 1] >= 120) & (hsv[:, :, 2] >= 160)
        return int(np.count_nonzero(orange)) > 550

    @staticmethod
    def _is_aether_free_chest_green(img: np.ndarray) -> bool:
        patch = img[550:585, 855:955]
        hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
        green = (hsv[:, :, 0] >= 35) & (hsv[:, :, 0] <= 85) & (hsv[:, :, 1] >= 90) & (hsv[:, :, 2] >= 90)
        return int(np.count_nonzero(green)) > 20

    def _dismiss_popups(self, max_steps: int = 5) -> None:
        for _ in range(max_steps):
            img = self.adb.screencap_bgr()
            if self.is_in_lobby(img):
                return
            for name, thresh, roi in (
                ("btn_sweep_xac_nhan", 0.85, (300, 550, 500, 670)),
                ("btn_treasure_xac_nhan", 0.85, (310, 600, 520, 690)),
                ("btn_gacha_xac_nhan", 0.85, (750, 600, 990, 695)),
                ("btn_modal_cancel_x", 0.78, (150, 280, 320, 440)),
                ("btn_close_modal_pb", 0.70, (680, 40, 1265, 450)),
                ("btn_close_orange_x", 0.62, (700, 35, 1265, 250)),
                ("btn_close_circle_x", 0.70, (680, 40, 1265, 450)),
                ("btn_close_pokeball", 0.64, (680, 40, 1265, 450)),
            ):
                tmpl = self._t(name)
                if tmpl is not None:
                    m = find_template(img, tmpl, thresh, roi=roi)
                    if m is not None:
                        self._tap(m.x, m.y, label=f"Đóng {name}", delay=0.9)
                        break
            else:
                for reward_name in ("txt_tap_to_close", "txt_congrats_reward"):
                    tmpl = self._t(reward_name)
                    if tmpl is not None and find_template(img, tmpl, 0.72, roi=(280, 40, 1000, 700)):
                        self._tap(640, 660, label="Đóng bảng phần thưởng", delay=0.9)
                        break
                else:
                    return

    def is_in_lobby(self, img: Optional[np.ndarray] = None) -> bool:
        if img is None:
            img = self.adb.screencap_bgr()
        for name, thresh, roi in (
            ("btn_close_modal_pb", 0.78, (680, 40, 1265, 450)),
            ("btn_close_circle_x", 0.78, (680, 40, 1265, 450)),
            ("btn_close_pokeball", 0.78, (680, 40, 1265, 450)),
            ("btn_close_orange_x", 0.70, (700, 35, 1265, 250)),
        ):
            tmpl = self._t(name)
            if tmpl is not None and find_template(img, tmpl, thresh, roi=roi) is not None:
                return False
        if float(img[635:685, 1000:1055].mean()) < 95.0:
            return False
        for anchor, roi in (
            ("lobby_nhiem_vu", (0, 500, 1280, 720)),
            ("lobby_pocket", (0, 500, 1280, 720)),
            ("lobby_tham_hiem", (760, 220, 1040, 580)),
        ):
            tmpl = self._t(anchor)
            if tmpl is not None and find_template(img, tmpl, 0.78, roi=roi) is not None:
                return True
        return False

    def ensure_in_lobby(self, max_attempts: int = 16) -> bool:
        if self.cfg.get("modules", {}).get("auto_relaunch", True) and not self.adb.is_game_foreground():
            if self.dry_run:
                logger.info("[DRY-RUN] Game chưa ở foreground, sẽ khởi chạy %s", self.adb.package_name)
            else:
                self.adb.launch_game(wait_seconds=8.0)

        for step in range(max_attempts):
            img = self.adb.screencap_bgr()
            if self.is_in_lobby(img):
                logger.info("Đã ở sảnh chính.")
                return True

            vao_tmpl = self._t("btn_vao_game")
            if vao_tmpl is not None:
                m = find_template(img, vao_tmpl, 0.75, roi=(400, 480, 880, 680))
                if m is not None:
                    self._tap(m.x, m.y, label="VÀO GAME", delay=5.0)
                    continue

            for reward_name in ("txt_tap_to_close", "txt_congrats_reward"):
                tmpl = self._t(reward_name)
                if tmpl is not None and find_template(img, tmpl, 0.72, roi=(280, 40, 1000, 700)):
                    self._tap(640, 655, label="Đóng phần thưởng", delay=0.9)
                    break
            else:
                handled = False
                for name, thresh, roi in (
                    ("btn_bo_qua", 0.85, (0, 280, 220, 480)),
                    ("btn_tro_ve", 0.75, (0, 0, 240, 140)),
                    ("btn_tro_ve", 0.75, (420, 520, 860, 700)),
                    ("btn_sweep_xac_nhan", 0.85, (300, 550, 500, 670)),
                    ("btn_treasure_xac_nhan", 0.85, (310, 600, 520, 690)),
                    ("btn_gacha_xac_nhan", 0.85, (750, 600, 990, 695)),
                    ("btn_modal_cancel_x", 0.78, (150, 280, 320, 440)),
                    ("btn_close_modal_pb", 0.70, (680, 40, 1265, 450)),
                    ("btn_close_orange_x", 0.62, (700, 35, 1265, 250)),
                    ("btn_close_circle_x", 0.70, (680, 40, 1265, 450)),
                    ("btn_close_pokeball", 0.64, (680, 40, 1265, 450)),
                    ("btn_back_orange", 0.70, (0, 0, 260, 140)),
                ):
                    tmpl = self._t(name)
                    if tmpl is None:
                        continue
                    m = find_template(img, tmpl, thresh, roi=roi)
                    if m is not None:
                        self._tap(m.x, m.y, label=f"Thoát bằng {name}", delay=0.9)
                        handled = True
                        break
                if handled:
                    continue

                if self._is_top_left_back_circle(img):
                    self._tap(58, 46, label="Back góc trên trái", delay=0.8)
                    continue

                coral_hit = False
                for cx, cy in ((1230, 72), (1078, 152), (1040, 110)):
                    if self._is_coral_x(img, cx, cy):
                        self._tap(cx, cy, label=f"Đóng X ({cx},{cy})", delay=0.7)
                        coral_hit = True
                        break
                if coral_hit:
                    continue

                if self._is_pink_close_808_190(img):
                    self._tap(808, 190, label="Đóng popup hồng (808, 190)", delay=0.8)
                    continue

                if step >= 5:
                    self._tap(640, 650, label="Fallback chạm khoảng trống (thẻ lật/thưởng)", delay=0.8)
                else:
                    time.sleep(0.8)
                continue
            continue

        logger.warning("Không xác nhận được sảnh chính sau %d bước.", max_attempts)
        return self.is_in_lobby()

    def claim_mail_and_friends(self) -> None:
        logger.info("=== [GĐ1] Nhận Thư & Thể lực Bạn bè ===")
        if not self.ensure_in_lobby():
            return
        img = self.adb.screencap_bgr()
        if find_red_dots(img, roi=(50, 95, 105, 160)):
            self._tap(*self.coords["mail"], label="Mở Thư", delay=1.2)
            self._tap(824, 622, label="Nhận tất cả Thư", delay=1.4)
            self._dismiss_popups()
            self.ensure_in_lobby()
        if find_red_dots(self.adb.screencap_bgr(), roi=(10, 320, 85, 405)):
            self._tap(*self.coords["friends"], label="Mở Bạn bè", delay=1.2)
            self._tap(410, 626, label="Nhận tất cả thể lực", delay=1.0)
            self._tap(926, 626, label="Tặng tất cả thể lực", delay=1.0)
            self.ensure_in_lobby()

    def claim_online_town_and_tubao(self) -> None:
        logger.info("=== [GĐ1] Quà Online, Thị trấn & Tụ bảo Miễn phí ===")
        if not self.ensure_in_lobby():
            return

        self._tap(*self.coords["online_reward"], label="Kiểm tra Quà Online", delay=1.2)
        self._dismiss_popups()
        self.ensure_in_lobby()

        # Tụ bảo: CHỈ bấm nút "Nhận một lần" Miễn phí tại (772, 600), cấm bấm Chiêu tài 10 lần (110 KC)
        self._tap(*self.coords["gold_plus"], label="Mở Tụ bảo", delay=1.3)
        if not self._has_diamond_in(self.adb.screencap_bgr(), roi=(640, 520, 890, 660)):
            self._tap(772, 600, label="Tụ bảo Miễn phí 1 lần", delay=1.1)
            self._dismiss_popups()
        self.ensure_in_lobby()

        self._tap(*self.coords["town"], label="Vào Thị trấn", delay=1.6)
        tmpl_collect = self._t("btn_town_collect_all")
        if tmpl_collect is not None:
            m = find_template(self.adb.screencap_bgr(), tmpl_collect, 0.72)
            if m is not None:
                self._tap(m.x, m.y, label="Thu thập tất cả Thị trấn", delay=1.4)
                self._dismiss_popups()
        self.ensure_in_lobby()

    def guild_mid_donate_and_claim(self) -> None:
        logger.info("=== [GĐ1] Guild: Cống hiến mốc Trung (5/5) & Nhận thưởng ===")
        if not self.ensure_in_lobby():
            return
        gcfg = self.cfg.get("guild_policy", {})
        if not (gcfg.get("donate_mid_tier_diamond", True) and self.diamond_cfg.get("allow_guild_mid_tier_diamond", True)):
            logger.info("Cống hiến Guild mốc Trung đang tắt trong cấu hình.")
            return

        self._tap(*self.coords["guild"], label="Mở Guild", delay=1.5)
        self._tap(132, 350, label="Mở Đóng góp Guild", delay=1.3)
        self._tap(348, 605, label="Mở bảng 3 mốc Đóng góp", delay=1.2)

        mid_tmpl = self._t("btn_guild_dong_gop_mid")
        count = int(gcfg.get("donate_count", 5))
        img = self.adb.screencap_bgr()
        m_mid = find_template(img, mid_tmpl, 0.75) if mid_tmpl is not None else None
        tx, ty = (m_mid.x, m_mid.y) if m_mid else (640, 507)
        for _ in range(count):
            self._tap(tx, ty, label="Cống hiến Guild mốc Trung (30 KC)", delay=0.7)

        # Đóng bảng 3 mốc & nhận các nhiệm vụ Đóng góp Guild
        self._dismiss_popups(max_steps=2)
        for ky in (282, 405, 530):
            img_gd = self.adb.screencap_bgr()
            if self._is_orange_btn(img_gd, 1035, ky) and not self._has_diamond_in(img_gd, roi=(940, ky - 40, 1130, ky + 40)):
                self._tap(1035, ky, label=f"Nhận nhiệm vụ Đóng góp Guild y={ky}", delay=0.8)
                self._dismiss_popups(max_steps=2)
        self._tap(58, 46, label="Thoát Đóng góp Guild", delay=0.9)

        # Gói hàng ngày & Lì xì ngày miễn phí (KHÔNG chạm Phát lì xì)
        self._tap(240, 580, label="Nhận Gói hàng ngày Guild", delay=1.0)
        self._dismiss_popups(max_steps=2)
        self._tap(1210, 645, label="Mở Lì xì Guild", delay=1.0)
        for ex in (445, 750, 1055):
            if not self._has_diamond_in(self.adb.screencap_bgr(), roi=(ex - 90, 560, ex + 90, 660)):
                self._tap(ex, 330, label=f"Mở Lì xì ngày x={ex}", delay=0.8)
                self._dismiss_popups(max_steps=2)
        self.ensure_in_lobby()

    def gacha_free_and_gold_full(self) -> None:
        logger.info("=== [GĐ1] Rút thẻ: KC Miễn phí (giữ vé) + Vàng FULL ===")
        if not self.ensure_in_lobby():
            return
        gcfg = self.cfg.get("gacha_policy", {})
        self._tap(*self.coords["gacha"], label="Mở Rút thẻ", delay=1.4)

        # Tab Kim Cương: CHỈ rút nếu hiện nút Miễn phí; tuyệt đối không tiêu KC hay Vé
        free_tmpl = self._t("btn_rut_mien_phi")
        if free_tmpl is not None:
            m = find_template(self.adb.screencap_bgr(), free_tmpl, 0.80, roi=(720, 560, 1000, 680))
            if m is not None and not self._has_diamond_in(self.adb.screencap_bgr(), roi=(720, 560, 1000, 680)):
                self._tap(m.x, m.y, label="Rút 1 lần Miễn phí", delay=3.5)
                mg = find_template(self.adb.screencap_bgr(), self._t("btn_gacha_xac_nhan"), 0.74) if self._t("btn_gacha_xac_nhan") is not None else None
                if mg:
                    self._tap(mg.x, mg.y, label="Xác nhận kết quả Miễn phí", delay=1.0)
            else:
                logger.info("Tab KC: chưa có lượt Miễn phí -> giữ nguyên Vé & KC.")

        # Tab Vàng: Rút đặc quyền 1x + quay FULL 10x bằng Vàng
        self._tap(115, 225, label="Chuyển sang tab VÀNG", delay=1.2)
        priv_tmpl = self._t("btn_rut_dac_quyen")
        if priv_tmpl is not None:
            m = find_template(self.adb.screencap_bgr(), priv_tmpl, 0.80, roi=(720, 560, 1000, 680))
            if m is not None:
                self._tap(m.x, m.y, label="Rút Vàng Đặc quyền (Miễn phí)", delay=3.5)
                mg = find_template(self.adb.screencap_bgr(), self._t("btn_gacha_xac_nhan"), 0.74) if self._t("btn_gacha_xac_nhan") is not None else None
                if mg:
                    self._tap(mg.x, mg.y, label="Xác nhận kết quả Vàng", delay=1.0)

        if gcfg.get("gold_gacha_full_daily", True):
            max_batches = int(gcfg.get("gold_gacha_max_10x_batches", 10))
            tmpl_gx = self._t("btn_gacha_xac_nhan")
            tmpl_x = self._t("btn_modal_cancel_x")
            for i in range(max_batches):
                img = self.adb.screencap_bgr()
                if self._has_diamond_in(img, roi=(950, 520, 1250, 680)):
                    logger.warning("[SAFETY] Phát hiện icon KC ở nút Rút 10 lần -> Dừng!")
                    break
                self._tap(1105, 620, label=f"Rút Vàng 10 lần lượt {i+1}", delay=2.5)
                confirmed = False
                for _ in range(6):
                    rimg = self.adb.screencap_bgr()
                    if tmpl_gx is not None:
                        mg = find_template(rimg, tmpl_gx, 0.74)
                        if mg is not None:
                            self._tap(mg.x, mg.y, label="Xác nhận Rút Vàng", delay=1.0)
                            confirmed = True
                            break
                    if tmpl_x is not None:
                        mx = find_template(rimg, tmpl_x, 0.74)
                        if mx is not None:
                            self._tap(mx.x, mx.y, label="Đóng thông báo hết lượt Vàng", delay=0.8)
                            break
                    time.sleep(0.6)
                if not confirmed:
                    logger.info("Đã hết lượt Rút thẻ Vàng hôm nay.")
                    break

        self.ensure_in_lobby()

    def _check_and_fix_aether_team(self) -> None:
        """Kiểm tra đội hình trong Aether; thay thế poke ngất (HP=0) bằng poke dự bị khỏe mạnh nhất."""
        if not self.cfg.get("aether_policy", {}).get("check_team_and_swap_fainted", True):
            return
        self._tap(730, 650, label="Mở Đội hình Aether", delay=1.1)
        img = self.adb.screencap_bgr()
        tray_xs = [92, 192, 292, 392, 492, 592, 692, 792, 892]
        fainted_x: List[int] = []
        healthy_bench_x: List[int] = []
        for cx in tray_xs:
            hp_patch = img[678:692, cx - 28:cx + 28]
            hsv = cv2.cvtColor(hp_patch, cv2.COLOR_BGR2HSV)
            green_px = int(np.count_nonzero((hsv[:, :, 0] >= 35) & (hsv[:, :, 0] <= 85) & (hsv[:, :, 1] >= 85) & (hsv[:, :, 2] >= 85)))
            in_team_patch = img[590:638, cx - 32:cx + 32]
            hsv_t = cv2.cvtColor(in_team_patch, cv2.COLOR_BGR2HSV)
            orange_badge = int(np.count_nonzero((hsv_t[:, :, 0] <= 20) & (hsv_t[:, :, 1] >= 120) & (hsv_t[:, :, 2] >= 160)))
            if orange_badge > 60 and green_px < 15:
                fainted_x.append(cx)
            elif orange_badge <= 60 and green_px >= 25:
                healthy_bench_x.append(cx)
        for fx, bx in zip(fainted_x, healthy_bench_x):
            self._tap(fx, 630, label=f"Tháo poke ngất x={fx}", delay=0.5)
            self._tap(bx, 630, label=f"Đưa poke dự bị khỏe x={bx}", delay=0.5)
        self._tap(58, 46, label="Đóng Đội hình Aether", delay=0.9)

    def _send_clone_invites(self) -> None:
        """Gửi lời mời Guild & Nhóm ở Khiêu chiến Nguyên tố và đợi đồng đội nếu cần."""
        ccfg = self.cfg.get("clone_battle_policy", {})
        if not ccfg.get("send_guild_and_group_invites", True):
            return
        self._tap(730, 445, label="Gửi Lời mời Guild (Khiêu chiến Nguyên tố)", delay=0.6)
        self._tap(730, 515, label="Gửi Lời mời nhóm (Khiêu chiến Nguyên tố)", delay=0.6)
        wait_s = int(ccfg.get("wait_for_teammates_seconds", 15))
        if wait_s > 0:
            time.sleep(min(wait_s, 15))

    def complete_all_adventure(self) -> None:
        logger.info("=== [GĐ1] Hoàn thành toàn bộ Phiêu Lưu ===")
        if not self.ensure_in_lobby():
            return

        # 1) Phụ bản hàng ngày (tất cả 4 phụ bản Vàng/EXP/Quà + Thử thách Thám hiểm)
        self._tap(*self.coords["adventure"], label="Mở Phiêu Lưu", delay=1.3)
        self._tap(185, 390, label="Mở Phụ bản hàng ngày", delay=1.3)
        tmpl_qn = self._t("btn_phuban_quet_nhanh")
        if tmpl_qn is None:
            tmpl_qn = self._t("btn_source_quet_nhanh")
        tmpl_bq = self._t("btn_bo_qua")
        for px in (235, 445, 655, 865):
            self._tap(px, 400, label=f"Mở phụ bản x={px}", delay=1.1)
            if tmpl_qn is not None:
                for _ in range(3):
                    ms = find_all_templates(self.adb.screencap_bgr(), tmpl_qn, 0.76)
                    if not ms:
                        break
                    bottom = max(ms, key=lambda item: item.y)
                    if not self._safe_tap_no_diamond(bottom.x, bottom.y, label="Quét nhanh Phụ bản", roi=(950, bottom.y - 40, 1200, bottom.y + 40), delay=1.2):
                        break
                    self._tap(640, 660, label="Đóng thưởng Phụ bản", delay=0.8)
            self._tap(58, 46, label="Thoát phụ bản", delay=1.0)
        # Thử thách Thám hiểm (bỏ qua cắt cảnh Oak + Bỏ qua trận)
        self._tap(1080, 400, label="Mở Thử thách Thám hiểm", delay=1.1)
        for _ in range(3):
            if self._has_diamond_in(self.adb.screencap_bgr(), roi=(850, 560, 1200, 680)):
                break
            self._tap(1020, 620, label="Thử thách Thám hiểm", delay=1.2)
            self._tap(1165, 58, label="Bỏ qua cắt cảnh", delay=1.2)
            if tmpl_bq is not None:
                mb = find_template(self.adb.screencap_bgr(), tmpl_bq, 0.85, roi=(0, 280, 220, 480))
                if mb:
                    self._tap(mb.x, mb.y, label="Bỏ qua trận Thám hiểm", delay=1.5)
            self._dismiss_popups(max_steps=3)
        self._tap(58, 46, label="Quay lại Phiêu Lưu", delay=1.1)

        # 2) Con đường mạo hiểm: Đặt lại (miễn phí) -> Quét tất cả
        self._tap(590, 390, label="Mở Con đường mạo hiểm", delay=1.3)
        self._tap(985, 650, label="Đặt lại 1/1 miễn phí", delay=1.1)
        m_chk = find_template(self.adb.screencap_bgr(), self._t("btn_modal_confirm_check"), 0.75) if self._t("btn_modal_confirm_check") is not None else None
        if m_chk and not self._has_diamond_in(self.adb.screencap_bgr(), roi=(300, 200, 980, 500)):
            self._tap(m_chk.x, m_chk.y, label="Xác nhận Đặt lại miễn phí", delay=1.0)
        tmpl_qtc = self._t("btn_quet_tat_ca")
        if tmpl_qtc is not None:
            m_qtc = find_template(self.adb.screencap_bgr(), tmpl_qtc, 0.76)
            if m_qtc:
                self._tap(m_qtc.x, m_qtc.y, label="Quét tất cả Con đường mạo hiểm", delay=1.6)
                self._dismiss_popups()
        self._tap(58, 46, label="Quay lại Phiêu Lưu", delay=1.1)

        # 3) Điều phái: Nhận phần thưởng các nhiệm vụ đã xong
        self._tap(960, 390, label="Mở Điều phái", delay=1.3)
        tmpl_npt = self._t("btn_nhan_phan_thuong")
        if tmpl_npt is not None:
            for _ in range(2):
                for _ in range(4):
                    ms = find_all_templates(self.adb.screencap_bgr(), tmpl_npt, 0.76)
                    if not ms:
                        break
                    self._tap(ms[0].x, ms[0].y, label="Nhận phần thưởng Điều phái", delay=1.0)
                    self._tap(640, 660, label="Đóng thưởng", delay=0.7)
                self.adb.swipe(1000, 400, 300, 400, duration_ms=350, delay=0.8)
        self._tap(58, 46, label="Quay lại Phiêu Lưu", delay=1.1)

        # 4) Thiên đường Aether: Kiểm tra đội hình + khóa 3 lớp Rương miễn phí tối đa 1 lần
        self.adb.swipe(1050, 400, 300, 400, duration_ms=400, delay=0.9)
        self._tap(660, 400, label="Mở Thiên đường Aether", delay=1.3)
        self._check_and_fix_aether_team()
        tmpl_vn = self._t("btn_aether_vuot_nhanh")
        if tmpl_vn is not None:
            mv = find_template(self.adb.screencap_bgr(), tmpl_vn, 0.76)
            if mv:
                self._tap(mv.x, mv.y, label="Vượt nhanh Aether", delay=1.2)
                self._dismiss_popups(max_steps=2)
        chest_opened = 0
        max_free_chest = int(self.cfg.get("aether_policy", {}).get("max_free_chest_opens", 1))
        for _ in range(3):
            img_c = self.adb.screencap_bgr()
            if (
                chest_opened < max_free_chest
                and self._is_aether_free_chest_green(img_c)
                and not self._has_diamond_in(img_c, roi=(800, 500, 1080, 670))
            ):
                self._tap(905, 610, label="Mở Rương sang trọng miễn phí 1x", delay=1.0)
                chest_opened += 1
                self._tap(640, 660, label="Đóng thưởng rương", delay=0.7)
            else:
                self._tap(375, 610, label="BỎ QUA mở thêm rương KC", delay=0.7)
                break
        self._tap(58, 46, label="Thoát Aether", delay=1.0)

        # 5) Khiêu chiến Nguyên tố: Mời Guild & Nhóm ở phòng Rhyperior
        self.adb.swipe(350, 400, 900, 400, duration_ms=350, delay=0.8)
        self._tap(250, 400, label="Mở Khiêu chiến Nguyên tố", delay=1.2)
        self._send_clone_invites()

        self.ensure_in_lobby()

    def arena_daily_free(self) -> None:
        logger.info("=== [GĐ1] Đấu Trường Miễn phí ===")
        if not self.ensure_in_lobby():
            return
        self._tap(*self.coords["arena"], label="Mở Đấu Trường", delay=1.2)
        self._tap(265, 420, label="Vào bảng Đấu Trường", delay=1.4)

        tmpl_tt = self._t("btn_thu_thach")
        tmpl_bq = self._t("btn_bo_qua")
        tmpl_tv = self._t("btn_tro_ve")
        if tmpl_tt is not None:
            for _ in range(5):
                im = self.adb.screencap_bgr()
                if self._has_diamond_in(im, roi=(1040, 540, 1250, 630)):
                    logger.info("Hết lượt Đấu Trường miễn phí -> dừng.")
                    break
                ms = find_all_templates(im, tmpl_tt, 0.75)
                if not ms:
                    break
                weakest = max(ms, key=lambda item: item.x)
                self._tap(weakest.x, weakest.y, label="Thử thách đối thủ yếu nhất", delay=1.4)
                if self._has_diamond_in(self.adb.screencap_bgr(), roi=(220, 140, 1060, 680)):
                    self._dismiss_popups(max_steps=2)
                    break
                for _ in range(16):
                    bimg = self.adb.screencap_bgr()
                    if tmpl_bq is not None:
                        mb = find_template(bimg, tmpl_bq, 0.85, roi=(0, 280, 220, 480))
                        if mb:
                            self._tap(mb.x, mb.y, label="Bỏ qua trận Đấu trường", delay=1.5)
                            break
                    time.sleep(0.8)
                for _ in range(6):
                    eimg = self.adb.screencap_bgr()
                    if self._is_top_left_back_circle(eimg):
                        break
                    if tmpl_tv is not None:
                        mtv = find_template(eimg, tmpl_tv, 0.76, roi=(420, 520, 860, 700))
                        if mtv is not None:
                            self._tap(mtv.x, mtv.y, label="Trở về từ màn kết quả", delay=1.0)
                            continue
                    self._tap(640, 400, label="Lật thẻ thưởng Đấu trường", delay=0.9)
                    self._tap(640, 620, label="Đóng bảng kết quả Đấu trường", delay=0.8)

        if find_red_dots(self.adb.screencap_bgr(), roi=(800, 110, 885, 185)):
            self._tap(840, 145, label="Nhận Điểm Phần thưởng Đấu trường", delay=1.0)
            if self._is_orange_btn(self.adb.screencap_bgr(), 960, 592) and not self._has_diamond_in(self.adb.screencap_bgr(), roi=(860, 555, 1060, 625)):
                self._tap(960, 592, label="Nhận tất cả điểm Đấu trường", delay=0.9)
                self._dismiss_popups(max_steps=2)
            self._tap(1040, 110, label="Đóng Điểm Phần thưởng Đấu trường", delay=0.7)
        self.ensure_in_lobby()

    def complete_training_red_dots(self) -> None:
        logger.info("=== [GĐ1] Hoàn thiện các mục chấm đỏ trong Rèn luyện (0 KC) ===")
        if not self.ensure_in_lobby():
            return

        # 1) Hộ chiếu: nhận rương ngày + nâng cấp kỹ năng bị động bằng Xu đặc quyền
        self._tap(*self.coords["training"], label="Mở menu Rèn luyện", delay=0.9)
        self._tap(735, 560, label="Mở Hộ chiếu", delay=1.3)
        self._tap(640, 660, label="Đóng thông báo thăng hạng nếu có", delay=0.7)
        self._tap(765, 340, label="Nhận rương Hộ chiếu ngày", delay=1.0)
        self._tap(640, 660, label="Đóng thưởng", delay=0.7)
        for nx in (660, 1008):
            self._tap(nx, 620, label=f"Nâng cấp Hộ chiếu x={nx}", delay=0.6)
        self.ensure_in_lobby()

        # 2) Thiết bị thám hiểm: nâng cấp linh kiện có sẵn (tuyệt đối KHÔNG quay KC ở Tìm kho báu)
        self._tap(*self.coords["training"], label="Mở menu Rèn luyện", delay=0.9)
        self._tap(650, 460, label="Mở Thiết bị thám hiểm", delay=1.3)
        for ex in (135, 390, 645, 895):
            self._tap(ex, 650, label=f"Chọn thiết bị x={ex}", delay=0.8)
            for px, py in ((135, 360), (750, 195), (750, 435)):
                self._tap(px, py, label="Kiểm tra linh kiện", delay=0.7)
                self._tap(455, 540, label="Nâng cấp linh kiện", delay=0.6)
                self._tap(1050, 200, label="Đóng bảng linh kiện", delay=0.6)
            self._tap(1070, 560, label="Tăng bậc thiết bị nếu đủ", delay=0.8)
            self._tap(640, 660, label="Đóng thông báo", delay=0.6)
        self.ensure_in_lobby()

    def claim_daily_quests(self) -> None:
        logger.info("=== [GĐ1] Nhận toàn bộ Nhiệm vụ Hằng ngày & Hằng tuần ===")
        if not self.ensure_in_lobby():
            return
        self._tap(*self.coords["quests"], label="Mở menu Nhiệm vụ", delay=0.8)
        self._tap(860, 560, label="Mở bảng Nhiệm vụ", delay=1.2)
        for tab_name, tx, ty in (("Hằng ngày", 115, 175), ("Hằng tuần", 115, 242)):
            self._tap(tx, ty, label=f"Tab {tab_name}", delay=0.8)
            if self._is_orange_btn(self.adb.screencap_bgr(), 1105, 655):
                self._tap(1105, 655, label=f"Nhận tất cả ({tab_name})", delay=1.0)
                self._dismiss_popups(max_steps=3)
        self.ensure_in_lobby()

    def claim_achievements(self) -> None:
        logger.info("=== [GĐ1] Nhận thưởng Thành tựu (0 KC) ===")
        if not self.ensure_in_lobby():
            return
        self._tap(*self.coords["quests"], label="Mở menu Nhiệm vụ", delay=0.8)
        self._tap(945, 560, label="Mở bảng Thành tựu", delay=1.2)
        tmpl_nhan = self._t("btn_nhan")
        for tab_name, tx, ty in (("Tổng quan", 115, 215), ("Tăng trưởng nhân vật", 115, 290)):
            self._tap(tx, ty, label=f"Tab Thành tựu {tab_name}", delay=0.8)
            for _ in range(4):
                img_a = self.adb.screencap_bgr()
                m = find_template(img_a, tmpl_nhan, 0.78, roi=(850, 150, 1200, 680)) if tmpl_nhan is not None else None
                if m is not None and not self._has_diamond_in(img_a, roi=(m.x - 80, m.y - 40, m.x + 80, m.y + 40)):
                    self._tap(m.x, m.y, label=f"Nhận Thành tựu ({tab_name})", delay=0.8)
                    self._dismiss_popups(max_steps=2)
                else:
                    break
        self.ensure_in_lobby()

    def complete_daily_elite_and_ornament(self) -> None:
        logger.info("=== [GĐ1] Cửa hàng Vàng (bậc cao nhất) & Trang trí lấp lánh ===")
        if not self.ensure_in_lobby():
            return
        if self.cfg.get("gold_policy", {}).get("shop_buy_energy_core_gold", True):
            self._tap(*self.coords["shop"], label="Mở Cửa hàng", delay=1.2)
            if not self._has_diamond_in(self.adb.screencap_bgr(), roi=(745, 290, 955, 345)):
                self._tap(850, 318, label="Chọn Lõi năng lượng x10 (60K Vàng)", delay=0.8)
                im_m = self.adb.screencap_bgr()
                if self._is_orange_btn(im_m, 640, 475) and not self._has_diamond_in(im_m, roi=(540, 420, 740, 520)):
                    self._tap(640, 475, label="Xác nhận mua bằng Vàng", delay=0.8)
                    self._dismiss_popups(max_steps=2)
            self.ensure_in_lobby()

    def claim_free_events(self) -> None:
        """Nhận các sự kiện 100% miễn phí; bỏ qua tuyệt đối Phục hồi tài nguyên & gói FXu/KC."""
        logger.info("=== [GĐ1] Nhận Sự kiện Miễn phí (0 KC / 0 FXu) ===")
        if not self.ensure_in_lobby():
            return
        # 1) HLV Trở Lại -> Điểm danh & Có duyên
        if "hlv_return" in self.coords:
            self._tap(*self.coords["hlv_return"], label="Mở HLV Trở lại", delay=1.1)
            self._tap(115, 225, label="HLV Điểm danh mỗi ngày", delay=0.8)
            if not self._has_diamond_in(self.adb.screencap_bgr(), roi=(190, 560, 390, 660)):
                self._tap(290, 620, label="Nhận Điểm danh HLV", delay=0.9)
                self._dismiss_popups(max_steps=2)
            self._tap(115, 365, label="HLV Có duyên sẽ gặp lại", delay=0.8)
            for _ in range(3):
                img_cd = self.adb.screencap_bgr()
                if self._is_orange_btn(img_cd, 1140, 380) and not self._has_diamond_in(img_cd, roi=(1040, 340, 1240, 420)):
                    self._tap(1140, 380, label="Nhận mốc HLV Có duyên", delay=0.9)
                    self._dismiss_popups(max_steps=2)
                else:
                    break
            self.ensure_in_lobby()
        # 2) Nhận Điều Bất Ngờ -> Nhiệm vụ
        if "surprise_net" in self.coords:
            self._tap(*self.coords["surprise_net"], label="Mở Nhận Điều Bất Ngờ", delay=1.1)
            self._tap(95, 515, label="Nhiệm vụ Rút thăm may mắn", delay=0.8)
            if self._is_orange_btn(self.adb.screencap_bgr(), 1110, 655):
                self._tap(1110, 655, label="Nhận tất cả nhiệm vụ Rút thăm", delay=0.9)
                self._dismiss_popups(max_steps=2)
            self.ensure_in_lobby()
        # 3) Phần thưởng may mắn -> Nhận tất cả thẻ cào
        if "lucky_scratch" in self.coords:
            self._tap(*self.coords["lucky_scratch"], label="Mở Phần thưởng may mắn", delay=1.1)
            self._tap(1060, 615, label="Nhận thẻ cào", delay=0.9)
            if not self._has_diamond_in(self.adb.screencap_bgr(), roi=(400, 560, 600, 660)):
                self._tap(500, 610, label="Nhận tất cả thẻ cào miễn phí", delay=0.9)
                self._dismiss_popups(max_steps=2)
            self.ensure_in_lobby()

    def buy_full_stamina(self) -> None:
        logger.info("=== [GĐ2] Mua FULL Thể lực trong ngày ===")
        if not self.ensure_in_lobby():
            return
        scfg = self.cfg.get("stamina_purchase", {})
        if not (scfg.get("buy_full_daily", True) and self.diamond_cfg.get("allow_buy_full_stamina_diamond", True)):
            logger.info("Mua full Thể lực đang tắt trong cấu hình.")
            return

        max_buys = int(scfg.get("max_buys_per_run", 15))
        tmpl_chk = self._t("btn_modal_confirm_check")
        tmpl_x = self._t("btn_modal_cancel_x")
        for i in range(max_buys):
            self._tap(*self.coords["stamina_plus"], label=f"Mở Mua thể lực lần {i+1}", delay=1.1)
            img = self.adb.screencap_bgr()
            # Nếu đạt giới hạn mua trong ngày, vẫn hiện ✓ hoặc X — chỉ cần dừng khi số lần >= max hoặc không tăng
            m_chk = find_template(img, tmpl_chk, 0.74) if tmpl_chk is not None else None
            if m_chk is None:
                break
            # Nếu thấy chữ "giới hạn" / không còn giá KC (tức đã đạt giới hạn VIP), thoát ngay
            if not self._has_diamond_in(img, roi=(280, 180, 1000, 500)):
                logger.info("Đã đạt giới hạn Mua thể lực hôm nay -> dừng.")
                if tmpl_x is not None:
                    mx = find_template(img, tmpl_x, 0.74)
                    if mx:
                        self._tap(mx.x, mx.y, label="Đóng thông báo giới hạn", delay=0.8)
                break
            self._tap(m_chk.x, m_chk.y, label="Xác nhận mua Thể lực", delay=1.0)
        self.ensure_in_lobby()

    def farm_needed_materials(self) -> None:
        logger.info("=== [GĐ3] Quét Đúng Đá Đột Phá Thiếu (Dừng Ngay Khi Đủ XANH) ===")
        if not self.ensure_in_lobby():
            return

        farm_cfg = self.cfg.get("material_farming", {})
        max_batches = int(farm_cfg.get("max_batches_per_stone", 4))
        stone_coords = farm_cfg.get("stone_slots_xy", [[792, 482], [950, 482], [1032, 355]])
        targets = [s for s in self.cfg.get("team_policy", {}).get("slots", []) if s.get("farm_breakthrough", False)]
        if not targets:
            return

        pocket_grid = {1: (150, 260), 2: (375, 260), 4: (825, 260), 5: (1050, 260)}
        tmpl_src = self._t("btn_source_quet_nhanh")
        tmpl_swx = self._t("btn_sweep_xac_nhan")
        tmpl_x = self._t("btn_modal_cancel_x")
        tmpl_pb = self._t("btn_close_pokeball")

        self._tap(*self.coords["pocket"], label="Mở Túi Pocket", delay=1.4)
        out_of_stamina = False
        for target in targets:
            if out_of_stamina:
                break
            ux, uy = pocket_grid.get(int(target["slot"]), (375, 260))
            logger.info("Kiểm tra nguyên liệu đột phá cho %s...", target["name"])
            self._tap(ux, uy, label=f"Chọn {target['name']}", delay=1.2)
            self._tap(1200, 285, label="Tab Đột phá", delay=1.0)

            for sx, sy in stone_coords:
                if out_of_stamina:
                    break
                for batch in range(max_batches):
                    self._tap(sx, sy, label=f"Mở nguồn đá ({sx}, {sy})", delay=1.1)
                    img = self.adb.screencap_bgr()
                    if farm_cfg.get("stop_when_green_enough", True) and is_stone_enough_in_source(img):
                        logger.info("Đá tại (%d, %d) ĐÃ ĐỦ (màu xanh) -> Dừng quét ngay!", sx, sy)
                        self._tap(1042, 102, label="Đóng bảng Cách nhận", delay=0.8)
                        break

                    msrc = find_template(img, tmpl_src, 0.76) if tmpl_src is not None else None
                    if msrc is None:
                        logger.info("Đá tại (%d, %d) chưa mở ải nguồn -> bỏ qua.", sx, sy)
                        self._tap(1042, 102, label="Đóng bảng Cách nhận", delay=0.8)
                        break

                    if farm_cfg.get("use_50x_in_source", True):
                        self._tap(945, 212, label="Mở dropdown Quét", delay=0.6)
                        self._tap(945, 360, label="Chọn Quét nhanh 50 lần", delay=0.6)
                    if not self._safe_tap_no_diamond(msrc.x, msrc.y, label="Quét nhanh đúng nguyên liệu thiếu", roi=(880, 240, 1080, 390), delay=2.2):
                        self._tap(1042, 102, label="Đóng bảng Cách nhận", delay=0.8)
                        break

                    rimg = self.adb.screencap_bgr()
                    mx = find_template(rimg, tmpl_x, 0.74) if tmpl_x is not None else None
                    if mx is not None:
                        logger.info("Hết Thể lực -> dừng farm.")
                        self._tap(mx.x, mx.y, label="Đóng hộp thoại Mua thể lực", delay=0.9)
                        self._tap(1042, 102, label="Đóng bảng Cách nhận", delay=0.8)
                        out_of_stamina = True
                        break

                    mswx = find_template(rimg, tmpl_swx, 0.85, roi=(300, 550, 500, 670)) if tmpl_swx is not None else None
                    if mswx is not None:
                        self._tap(mswx.x, mswx.y, label="Xác nhận kết quả quét", delay=0.9)
                    else:
                        mpb = find_template(rimg, tmpl_pb, 0.70) if tmpl_pb is not None else None
                        if mpb:
                            self._tap(mpb.x, mpb.y, label="Đóng kết quả quét", delay=0.9)

                    # Kiểm tra lại ngay xem đã đủ (XANH) chưa trước khi đóng hẳn
                    if farm_cfg.get("stop_when_green_enough", True) and is_stone_enough_in_source(self.adb.screencap_bgr()):
                        logger.info("Đá tại (%d, %d) vừa đủ yêu cầu -> Dừng quét ngay!", sx, sy)
                        self._tap(1042, 102, label="Đóng bảng Cách nhận", delay=0.8)
                        break
                    self._tap(1042, 102, label="Đóng bảng Cách nhận", delay=0.8)

            # Thử Kích hoạt toàn bộ & Đột phá nếu đã đủ đá!
            self._tap(735, 650, label="Kích hoạt toàn bộ Đột phá", delay=0.9)
            self._tap(1005, 650, label="Đột phá", delay=1.2)
            self._tap(640, 660, label="Đóng thông báo Đột phá", delay=0.8)
            self._tap(58, 52, label="Quay lại Túi Pocket", delay=1.1)

        self.ensure_in_lobby()

    def upgrade_and_nurture_core(self) -> None:
        logger.info("=== [GĐ3] Nâng Cấp & Bồi Dưỡng Chủ Lực (Bỏ qua slot dùng tạm) ===")
        if not self.ensure_in_lobby():
            return

        self._tap(*self.coords["pocket"], label="Mở Túi Pocket", delay=1.4)
        pocket_grid = {1: (150, 260), 2: (375, 260), 3: (600, 260), 4: (825, 260), 5: (1050, 260), 6: (150, 500)}
        max_nurture = int(self.cfg.get("nurture_policy", {}).get("max_rolls_per_unit", 8))

        for s in self.cfg.get("team_policy", {}).get("slots", []):
            slot_id = int(s["slot"])
            name = s.get("name", f"Slot {slot_id}")
            if not s.get("upgrade_level_skill", False):
                logger.info("Bỏ qua nâng cấp cho %s (slot %d - %s).", name, slot_id, s.get("role"))
                continue

            ux, uy = pocket_grid[slot_id]
            self._tap(ux, uy, label=f"Mở {name}", delay=1.2)

            # 1) Nâng Cấp độ
            self._tap(1200, 155, label="Tab Thuộc tính", delay=0.8)
            self._tap(1035, 512, label="TỰ ĐỘNG nâng cấp", delay=0.9)
            if self._t("btn_xac_nhan") is not None and find_template(self.adb.screencap_bgr(), self._t("btn_xac_nhan"), 0.76):
                self._tap(944, 412, label="Tăng mức cấp (+)", delay=0.4)
                self._tap(944, 412, label="Tăng mức cấp (+)", delay=0.4)
                self._safe_tap_no_diamond(799, 497, label="Xác nhận nâng cấp độ", delay=1.0)
                self._dismiss_popups(max_steps=2)

            # 2) Nâng Kỹ năng
            self._tap(1200, 415, label="Tab Kỹ năng", delay=0.8)
            for sy in (268, 373, 491, 608):
                self._tap(1055, sy, label=f"Nâng kỹ năng y={sy}", delay=0.4)

            # 3) Đột phá
            self._tap(1200, 285, label="Tab Đột phá", delay=0.8)
            self._tap(735, 650, label="Kích hoạt toàn bộ", delay=0.7)
            self._tap(1005, 650, label="Đột phá", delay=0.9)
            self._tap(640, 660, label="Đóng thông báo", delay=0.6)

            # 4) Trang sức -> Tăng sao
            if s.get("upgrade_ornament_star", False):
                self._tap(555, 515, label="Mở Đồ trang sức", delay=1.0)
                self._tap(1200, 220, label="Tab Tăng sao", delay=0.9)
                for ox in (715, 815, 915, 1020):
                    self._tap(ox, 175, label=f"Chọn ô trang sức x={ox}", delay=0.5)
                    self._safe_tap_no_diamond(872, 664, label="Nâng sao trang sức", delay=0.8)
                self._tap(58, 52, label="Quay lại Pocket", delay=1.0)

            # 5) Smart Bồi dưỡng (CHỈ chế độ Thường bên trái, KHÔNG chọn Cao cấp tốn KC!)
            if s.get("nurture", False):
                self._tap(1200, 480, label="Tab Bồi dưỡng", delay=0.9)
                # Đảm bảo đang tích "Thường" tại (529, 558), tuyệt đối không chạm "Cao cấp" (964, 558)
                if not self._has_diamond_in(self.adb.screencap_bgr(), roi=(500, 580, 1060, 690)):
                    for _ in range(max_nurture):
                        self._tap(760, 665, label="Bồi dưỡng 1 lần (Thường)", delay=1.0)
                        img = self.adb.screencap_bgr()
                        if evaluate_nurture_result(img):
                            self._tap(1005, 665, label="Lưu chỉ số Bồi dưỡng có lợi", delay=0.8)
                        else:
                            self._tap(760, 665, label="Hủy chỉ số Bồi dưỡng bất lợi", delay=0.8)

            self._tap(58, 52, label="Quay lại Túi Pocket", delay=1.0)

        self.ensure_in_lobby()

    def run_once(self, only_module: Optional[str] = None) -> None:
        self.adb.ensure_connected()
        modules = self.cfg.get("modules", {})
        pipeline = [
            # Giai đoạn 1: Làm HẾT Nhiệm vụ Hằng ngày, Phó bản, Sự kiện 0 KC trước
            ("claim_mail_and_friends", self.claim_mail_and_friends),
            ("claim_online_town_and_tubao", self.claim_online_town_and_tubao),
            ("claim_free_events", self.claim_free_events),
            ("guild_mid_donate_and_claim", self.guild_mid_donate_and_claim),
            ("gacha_free_and_gold_full", self.gacha_free_and_gold_full),
            ("complete_all_adventure", self.complete_all_adventure),
            ("arena_daily_free", self.arena_daily_free),
            ("complete_training_red_dots", self.complete_training_red_dots),
            ("complete_daily_elite_and_ornament", self.complete_daily_elite_and_ornament),
            ("claim_daily_quests", self.claim_daily_quests),
            ("claim_achievements", self.claim_achievements),
            # Giai đoạn 2: Mua FULL Thể lực
            ("buy_full_stamina", self.buy_full_stamina),
            # Giai đoạn 3: Farm đúng đá thiếu -> Đột phá & Nâng cấp/Bồi dưỡng Chủ lực
            ("farm_needed_materials", self.farm_needed_materials),
            ("upgrade_and_nurture_core", self.upgrade_and_nurture_core),
        ]
        for mod_name, fn in pipeline:
            if only_module and mod_name != only_module:
                continue
            if not only_module and not modules.get(mod_name, True):
                logger.info("Bỏ qua module %s (đang tắt trong config.json).", mod_name)
                continue
            try:
                fn()
            except Exception as exc:
                logger.exception("Lỗi tại module %s: %s", mod_name, exc)
                self.ensure_in_lobby()
            gc.collect()
