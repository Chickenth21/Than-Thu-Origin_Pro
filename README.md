# Bot Tự Động Chơi Thần Thú Origin v3.2 (Multi-Account LDPlayer + ADB)

Bot Python tự động điều khiển **Thần Thú Origin** (`com.fungames.thanthu`) qua ADB trên nhiều tab LDPlayer (`1280x720`, DPI `240`, `30 FPS`), tích hợp bảo vệ Kim Cương / FXu 3 lớp, `RapidOcrPool`, Watchdog đa trạng thái, State Manager theo thiết bị và hệ thống sự kiện 3 tầng cắm rút nóng.

## Tài liệu & Kiến trúc
- [`Master_Plan_v3.2.md`](file:///d:/Thần%20Thú%20Origin/Master_Plan_v3.2.md) — Kiến trúc tổng thể v3.2, 7 chuẩn Core, cơ chế 3 Chặng & 6 bài test nghiệm thu.
- [`TEAM_STRATEGY.md`](file:///d:/Thần%20Thú%20Origin/TEAM_STRATEGY.md) — Chiến lược đội hình **Rồng - Đá - Bay** (Core 5 slots `[1, 5, 4, 2, 6]`, khóa Slot 3).
- `thanthu_bot/` — Mã nguồn bot v3.2 hoàn chỉnh đủ **14 module (3 Chặng)**:
  - **Chặng 1 (Cơ bản & Daily MVP — 8 module)**: `daily_basic` (+ `Huy chương`, `Hướng dẫn tăng trưởng`, `Hoopa`), `town` (`Thu thập`, `Điều phái Nghỉ Dưỡng`, `Đài ước nguyện`, `Tiệc thị trấn`), `economy_free`, `adventure_daily` (auto-skip Phụ bản cũ từ `Lv.90+`), `guild` (+ `Guild Thực tiễn`), `arena_indigo` (+ `Dự đoán` Liên đấu), `training` (`Hộ chiếu`, `Thiết bị`, `Thiên phú`, `Vật tổ free`, `Mega`), `stamina` (xả Core 5 + fallback `Ải Khó`).
  - **Chặng 2 (PvE chuyên sâu, Nâng cấp & Sự kiện 3 tầng — 5 module)**: `adventure_road`, `elemental_trial` (ưu tiên Boss `S`, giữ phòng không bấm `Từ bỏ`), `aether_paradise` (`Vượt tầng nhanh` Trợ lý + 7 tầng tách thẻ `w>350px`), `events_scanner` + `modules/events_plugins/` (**6 plugin**: `lucky_box`, `carnival`, `mystery_explore`, `mining_treasure`, `lucky_flip` 4×4, `pocket_search` 4×5), `pocket_power` (Core 5, Bảo vật đều `Lv.31`, Đột phá trước Trang sức, Bồi dưỡng Thường xanh > đỏ).
  - **Chặng 3 (Real-time, Multi-Instance & Giám sát — 1 module)**: `fishing` (persistent `sendevent` Protocol A/B + `try..finally touch_up()` + `Bộ tăng tốc x3<->x1`), đa luồng `ThreadPoolExecutor`, Telegram alert/summary (`utils/telegram_bot.py`).

## Lệnh chạy Bot

Liệt kê thiết bị & module (lọc theo `--stage 1|2|3|all`):
```powershell
.\.venv\Scripts\python.exe thanthu_bot\main.py --list-devices
.\.venv\Scripts\python.exe thanthu_bot\main.py --list-modules
.\.venv\Scripts\python.exe thanthu_bot\main.py --list-modules --stage 2
```

Kiểm tra tầng Core trên LDPlayer đang mở:
```powershell
.\.venv\Scripts\python.exe thanthu_bot\main.py --check-core
```

Chạy thử hoặc chạy 1 chu kỳ (toàn bộ 3 Chặng hoặc từng Chặng / module):
```powershell
.\.venv\Scripts\python.exe thanthu_bot\main.py --once --dry-run
.\.venv\Scripts\python.exe thanthu_bot\main.py --once
.\.venv\Scripts\python.exe thanthu_bot\main.py --once --stage 2 --device emulator-5556
.\.venv\Scripts\python.exe thanthu_bot\main.py --once --module elemental_trial --device emulator-5556
```

Chạy treo máy đa tài khoản (`--loop` + `--max-workers`, `Ctrl+C` để dừng):
```powershell
.\.venv\Scripts\python.exe thanthu_bot\main.py --loop --max-workers 2
```

Chạy bộ test nghiệm thu (offline):
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s thanthu_bot\tests -v
```
