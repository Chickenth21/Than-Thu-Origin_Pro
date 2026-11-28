# Bot Tự Động Chơi Thần Thú Origin v3.2 (Multi-Account LDPlayer + ADB)

Bot Python tự động điều khiển **Thần Thú Origin** (`com.fungames.thanthu`) qua ADB trên nhiều tab LDPlayer (`1280x720`, DPI `240`, `30 FPS`), tích hợp bảo vệ Kim Cương / FXu 3 lớp, `RapidOcrPool`, Watchdog đa trạng thái, State Manager theo thiết bị và hệ thống sự kiện 3 tầng cắm rút nóng.

## Tài liệu & Kiến trúc
- [`Master_Plan_v3.2.md`](file:///d:/Thần%20Thú%20Origin/Master_Plan_v3.2.md) — Kiến trúc tổng thể v3.2, 7 chuẩn Core, cơ chế 3 Chặng & 6 bài test nghiệm thu.
- [`TEAM_STRATEGY.md`](file:///d:/Thần%20Thú%20Origin/TEAM_STRATEGY.md) — Chiến lược đội hình **Rồng - Đá - Bay** (Core 5 slots `[1, 5, 4, 2, 6]`, khóa Slot 3).
- `thanthu_bot/` — Mã nguồn bot v3.2 hoàn chỉnh đủ **11 module (3 Chặng)**:
  - **Chặng 1 (Cơ bản & Daily MVP)**: `daily_basic`, `economy_free`, `adventure_daily`, `guild`, `arena_indigo`, `stamina`.
  - **Chặng 2 (PvE chuyên sâu & Sự kiện 3 tầng)**: `adventure_road`, `elemental_trial` (ưu tiên Boss `S`, giữ phòng không bấm `Từ bỏ`), `aether_paradise` (7 tầng, tách thẻ `w>350px`), `events_scanner` + `modules/events_plugins/` (`lucky_box`, `carnival`, `mystery_explore`, `pocket_search`).
  - **Chặng 3 (Real-time, Multi-Instance & Giám sát)**: `fishing` (persistent `sendevent` Protocol A/B + `try..finally touch_up()` + `Bộ tăng tốc x3<->x1`), đa luồng `ThreadPoolExecutor`, Telegram alert/summary (`utils/telegram_bot.py`).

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

Chạy bộ test nghiệm thu 6 tiêu chuẩn v3.2 (offline):
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s thanthu_bot\tests -v
```
