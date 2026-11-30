from __future__ import annotations

from typing import Any, Dict

from core.base_task import BaseTask
from core.vision import find_red_dots, find_template, is_orange_btn


class TrainingTask(BaseTask):
    """
    P0 Rèn luyện Automation (strictly 0 KC / 0 FXu):
    - Hộ chiếu (daily chest + passive % EXP priority per Celsius #108)
    - Thiết bị thám hiểm (upgrade parts + Tăng bậc; NEVER Kho báu KC)
    - Thiên phú (spend free points safely)
    - Vật tổ (1x free draw + Đặt nhanh across all 4 pillars)
    - Hỗ trợ Tiến hóa Mega (free column ONLY; NEVER FXu bundles)
    - Huy hiệu & Sổ danh hiệu (red dot safe claims)
    """

    name = "training"

    def _tr_cfg(self) -> Dict[str, Any]:
        return self.ctx.bot_cfg.regions.get("training_coords", {})

    def _open_drawer_item(self, rx: int, ry: int, label: str) -> None:
        self.navigator.go_home()
        self.tap(*self.coords.get("training", [775, 665]), label="Mở menu Rèn luyện", delay=1.1)
        self.tap(rx, ry, label=f"Mở {label}", delay=1.4)

    def _run_passport(self, cfg: Dict[str, Any]) -> None:
        px, py = tuple(cfg.get("passport", [731, 575]))
        self._open_drawer_item(int(px), int(py), "Hộ chiếu")
        img = self.cap()
        if is_orange_btn(img, 640, 480) and not self.guard.has_paid_marker(img, (420, 260, 860, 540), check_ocr=True):
            self.tap(640, 480, label="Nhận thưởng mỗi ngày Hộ chiếu", delay=0.9)
            self.navigator.dismiss_popups(max_steps=2)

        for nx, taps in ((660, 3), (1008, 2)):
            for _ in range(taps):
                img_p = self.cap()
                if is_orange_btn(img_p, nx, 620) and not self.guard.is_paid_button(img_p, (nx - 95, 585, nx + 95, 665)):
                    self.tap(nx, 620, label=f"Nâng bị động Hộ chiếu x={nx}", delay=0.6)
                else:
                    break
        self.navigator.go_home()

    def _run_explorer(self, cfg: Dict[str, Any]) -> None:
        px, py = tuple(cfg.get("explorer", [642, 475]))
        self._open_drawer_item(int(px), int(py), "Thiết bị thám hiểm")
        part_coords = ((105, 310), (105, 465), (125, 365), (775, 295), (760, 200), (760, 415))
        tmpl_pk = self.templates.get("btn_close_pokeball")
        for ex in (170, 395, 645, 890):
            self.tap(ex, 655, label=f"Chọn thiết bị thám hiểm x={ex}", delay=0.8)
            for part_x, part_y in part_coords:
                self.tap(part_x, part_y, delay=0.6)
                img_p = self.cap()
                if is_orange_btn(img_p, 446, 545) and not self.guard.has_paid_marker(img_p, (260, 460, 620, 620), check_ocr=True):
                    self.tap(446, 545, label=f"Nâng cấp linh kiện ({part_x},{part_y})", delay=0.7)
                self.tap(960, 200, delay=0.45, fast=True)

            self.tap(1070, 540, label="Kiểm tra Tăng bậc", delay=0.8)
            img_tb = self.cap()
            if is_orange_btn(img_tb, 950, 585) and not self.guard.has_paid_marker(img_tb, (700, 480, 1080, 650), check_ocr=True):
                self.tap(950, 585, label="Tăng bậc Thiết bị thám hiểm", delay=0.9)
                self.navigator.dismiss_popups(max_steps=2)
            m_pk = find_template(self.cap(), tmpl_pk, 0.60, roi=(940, 70, 1120, 180)) if tmpl_pk is not None else None
            self.tap(m_pk.x, m_pk.y, delay=0.5, fast=True) if m_pk is not None else self.tap(1038, 118, delay=0.5, fast=True)
        self.navigator.go_home()

    def _run_talent(self, cfg: Dict[str, Any]) -> None:
        tx, ty = tuple(cfg.get("talent", [820, 575]))
        self._open_drawer_item(int(tx), int(ty), "Thiên phú")
        nodes = ((620, 205), (855, 205), (1085, 205), (1085, 485), (395, 360), (620, 485), (855, 485))
        for nx, ny in nodes:
            img_t = self.cap()
            pts = self.ocr.parse_compact_number(self.ocr.read_text(img_t, roi=(490, 635, 575, 675), upscale=2.0))
            if pts is not None and pts < 5:
                break
            self.tap(nx, ny, delay=0.65)
            for _ in range(4):
                img_n = self.cap()
                if self.guard.has_paid_marker(img_n, (380, 260, 900, 560), check_ocr=True):
                    break
                if not is_orange_btn(img_n, 640, 475):
                    break
                self.tap(640, 475, label=f"Nâng Thiên phú ({nx},{ny})", delay=0.5)
            self.tap(902, 180, delay=0.5, fast=True)
        self.navigator.go_home()

    def _run_totem(self, cfg: Dict[str, Any]) -> None:
        vx, vy = tuple(cfg.get("totem", [909, 575]))
        self._open_drawer_item(int(vx), int(vy), "Vật tổ")
        self.tap(560, 645, label="Mở Tìm kiếm vật tổ", delay=1.0)
        img_f = self.cap()
        btn_txt = self.ocr.normalize_vn(self.ocr.read_text(img_f, roi=(280, 580, 580, 690), upscale=1.8))
        if "mien phi" in btn_txt and not self.guard.has_paid_marker(img_f, (280, 580, 580, 690), check_ocr=True):
            self.tap(425, 645, label="Rút Vật tổ Miễn phí 1x (0 KC)", delay=1.6)
            self.tap(865, 635, label="Xác nhận Vật tổ", delay=0.8)
        self.tap(66, 42, delay=0.8)

        for tx, ty, name in (
            (165, 380, "Lãnh địa bí cảnh"),
            (500, 380, "Thế giới mộng cảnh"),
            (775, 380, "Sức mạnh bí ẩn"),
            (1100, 380, "Sức mạnh tự nhiên"),
        ):
            self.tap(tx, ty, delay=0.8)
            img_p = self.cap()
            if is_orange_btn(img_p, 1160, 665) and not self.guard.is_paid_button(img_p, (1080, 630, 1245, 700)):
                self.tap(1160, 665, label=f"Đặt nhanh Vật tổ: {name}", delay=0.7)
            self.tap(66, 42, delay=0.7)
        self.navigator.go_home()

    def _run_mega_assist(self, cfg: Dict[str, Any]) -> None:
        mx, my = tuple(cfg.get("mega_assist", [820, 475]))
        self._open_drawer_item(int(mx), int(my), "Tiến hóa Mega")
        if find_red_dots(self.cap(), roi=(690, 55, 865, 115)):
            self.tap(775, 80, label="Mở Hỗ trợ Tiến hóa Mega", delay=1.1)
            # Claim ONLY free column (x=550..770), NEVER touch FXu bundles (x>950)
            self.claim_safe_buttons(roi=(550, 150, 770, 620), max_clicks=4, use_whitelist=True)
        self.navigator.go_home()

    def _run_badge_and_titles(self, cfg: Dict[str, Any]) -> None:
        bx, by = tuple(cfg.get("badge", [732, 475]))
        self._open_drawer_item(int(bx), int(by), "Huy hiệu")
        if find_red_dots(self.cap(), roi=(220, 140, 1060, 590)):
            self.claim_safe_buttons(roi=(300, 200, 1060, 660), max_clicks=4, use_whitelist=True)
        self.navigator.go_home()

        tx, ty = tuple(cfg.get("titles", [642, 575]))
        self._open_drawer_item(int(tx), int(ty), "Sổ danh hiệu")
        if find_red_dots(self.cap(), roi=(180, 120, 1220, 660)):
            self.claim_safe_buttons(roi=(220, 160, 1200, 680), max_clicks=4, use_whitelist=True)
        self.navigator.go_home()

    def execute(self) -> None:
        cfg = self._tr_cfg()
        self._run_passport(cfg)
        self._run_explorer(cfg)
        self._run_talent(cfg)
        self._run_totem(cfg)
        self._run_mega_assist(cfg)
        self._run_badge_and_titles(cfg)
        self.log.info("[Training] Hoàn tất Hộ chiếu, Thiết bị, Thiên phú, Vật tổ, Mega, Huy hiệu & Danh hiệu.")
