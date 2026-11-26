# Bot Tự Động Chơi Thần Thú Origin (LDPlayer + ADB)

Bot Python tự động điều khiển **Thần Thú Origin** (`com.fungames.thanthu`) qua ADB trên LDPlayer theo chu trình 3 giai đoạn đầu ngày cho đội hình **Rồng - Đá - Bay**.

## Cấu trúc Dự án
- [`run_bot.py`](file:///d:/Thần%20Thú%20Origin/run_bot.py) — File chạy chính (CLI tiếng Việt, ghi log vào `logs/bot.log`).
- [`game_bot.py`](file:///d:/Thần%20Thú%20Origin/game_bot.py) — State machine tự phục hồi về sảnh, các module 3 giai đoạn và lớp bảo vệ Kim Cương.
- [`adb_client.py`](file:///d:/Thần%20Thú%20Origin/adb_client.py) — Giao tiếp ADB LDPlayer (`exec-out screencap`, `tap`, `swipe`, tự mở game).
- [`vision.py`](file:///d:/Thần%20Thú%20Origin/vision.py) — Template matching (hỗ trợ đường dẫn Unicode tiếng Việt), nhận diện chấm đỏ, kiểm tra đủ đá (`is_stone_enough_in_source`), đánh giá bồi dưỡng (`evaluate_nurture_result`), và chặn tiêu Kim Cương (`has_diamond_cost_prompt`).
- [`config.json`](file:///d:/Thần%20Thú%20Origin/config.json) — Cấu hình ADB, chính sách đội hình (`team_policy`), quy tắc gacha/Guild/Thể lực/Bồi dưỡng.
- [`TEAM_STRATEGY.md`](file:///d:/Thần%20Thú%20Origin/TEAM_STRATEGY.md) — Chiến lược chi tiết team **Rồng - Đá - Bay** & sự kiện cho nick `HundredZ`.
- `templates/` — Bộ 33 ảnh mẫu cắt chuẩn `1280x720`.

## Lệnh chạy Bot

Kiểm tra nhận diện không bấm màn hình (`--dry-run`):
```powershell
.\.venv\Scripts\python.exe run_bot.py --dry-run
```

Chạy 1 chu kỳ đầy đủ 3 giai đoạn đầu ngày (`--once`):
```powershell
.\.venv\Scripts\python.exe run_bot.py --once
```

Chạy treo máy tự động lặp lại mỗi 5 phút (`--loop`, `Ctrl+C` để dừng):
```powershell
.\.venv\Scripts\python.exe run_bot.py --loop
```

Chạy lẻ từng module:
```powershell
.\.venv\Scripts\python.exe run_bot.py --once --module farm_needed_materials
.\.venv\Scripts\python.exe run_bot.py --once --module upgrade_and_nurture_core
.\.venv\Scripts\python.exe run_bot.py --once --module claim_daily_quests
```

## Quy tắc Bảo vệ Tài nguyên tích hợp trong Bot
1. **Cấm tuyệt đối dùng KC để quay/rút**: Không có fallback tap mù tại các màn hình kết quả quay; tab KC chỉ bấm khi thấy nút `Miễn phí`, giữ nguyên Vé tích lũy; tab Vàng quay full 100/100 lượt ngày.
2. **Chỉ 2 khoản KC được phép theo cấu hình**: Cống hiến Guild mốc Trung (5/5) và Mua full Thể lực ngày (dừng ngay khi đạt giới hạn VIP).
3. **Dừng quét ngay khi đủ đá**: `is_stone_enough_in_source()` kiểm tra màu xanh của dòng `Có: X/185`; hễ đủ là đóng bảng và dừng quét ngay.
4. **Smart Bồi dưỡng (`Thường`)**: Chỉ bấm `Lưu` khi chỉ số tăng xanh vượt trội đỏ, tránh tụt Lực Chiến.
5. **Bỏ qua pet dùng tạm**: Slot 3 (`Tyranitar S`) bị khóa đầu tư trong `config.json`; khi nâng cấp sang `Mega Rayquaza`, chỉ cần đổi cờ `true` cho slot 3.
