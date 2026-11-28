# Master Plan v3.2 — Bot Auto Thần Thú Origin (Multi-Account Production Architecture)

Tài liệu kỹ thuật chốt chuẩn để triển khai và mở rộng bot **Thần Thú Origin** trên **LDPlayer** theo kiến trúc đa tài khoản (**Multi-Instance**), bảo toàn tài nguyên tuyệt đối (**Diamond / FXu / Event Ticket Guard**), chống treo 24/7 và kiến trúc sự kiện 3 tầng cắm rút nóng.

---

## 1. Kiến trúc thư mục chuẩn (`thanthu_bot/`)

```text
thanthu_bot/
├── config/
│   ├── devices.yaml            # device_id, ld_index (ldconsole), account_name, khóa adb_path
│   ├── schedule.yaml           # Tiệc Poké (12-15h, 18-21h, 21-24h), Snipe 21h, Nguyên tố re-check, nghỉ, reset 05:00
│   ├── regions.yaml            # Tọa độ ROI 1280x720 + vùng đo đỉnh sáng top-bar + danh sách Pocket khóa/ưu tiên
│   ├── spend_policy.yaml       # Hạn mức KC từng module (mặc định: 0 KC, Allow FXu: false)
│   └── events_registry.yaml    # Whitelist/Blacklist nút Generic Claimer + Registry plugin sự kiện 7 ngày
├── core/
│   ├── config_loader.py        # Nạp và chuẩn hóa 5 file YAML thành cấu trúc dữ liệu kiểu mạnh
│   ├── adb_client.py           # Khóa adb.exe LDPlayer, reconnect, ldconsole reboot, getevent -lp (Protocol A/B + scale)
│   ├── capture.py              # Binary exec-out screencap (unpack <III w,h,fmt + hdr 12/16 byte) + fallback -p
│   ├── vision.py               # 3 tầng: Template ROI (common/day/night) + Đỉnh sáng top-bar + HSV cục bộ
│   ├── ocr_engine.py           # Bounded RapidOcrPool (1-thread ONNX, Lock từng crop) + Chunked OCR 135px
│   ├── humanizer.py            # Random offset (±3..8px), delay (0.8-2.5s), cờ fast_mode bypass
│   ├── diamond_guard.py        # 3 lớp chặn KC/FXu + Whitelist nhãn nút + Ledger double-read (sai số bậc K)
│   ├── context_engine.py       # Snapshot tài nguyên + % Thể lực (>=85% xả ngay) + hạn kiểm tra Nguyên tố
│   ├── navigator.py            # FSM trạng thái màn hình, go_home() tối đa 18 bước, ưu tiên Back UI & hủy Thoát game
│   ├── state_manager.py        # Atomic write (.tmp -> os.replace) data/state_<device_id>.json, tự reset 05:00
│   ├── watchdog.py             # Thường: 180s | Trong trận: 300s | Sleep: PAUSED | 3 fail/15p -> ldconsole reboot
│   └── base_task.py            # TaskContext theo device_id + BaseTask tích hợp Guard, Navigator, GC & Logging
├── modules/
│   ├── daily_basic.py          # Điểm danh (chặn 10 KC), Thư, Nhiệm vụ ngày, Quà Online, Tiệc Poké (free / tùy chọn bù 10 KC)
│   ├── economy_free.py         # Rút thẻ Vàng / Tụ bảo miễn phí, Cửa hàng Vàng (0 KC)
│   ├── adventure_daily.py      # 5 Phụ bản ngày, Điều phái, Ải Tinh Anh 3/3
│   ├── arena_indigo.py         # Đấu trường (chọn địch yếu nhất, giới hạn làm mới, Snipe 21h) + Đại hội Indigo
│   ├── guild.py                # Map cuộn ngang: Huấn luyện (Slot 1 + Tăng tốc 6/6), Điều ước, Đóng góp, Gói ngày, Lì xì, Boss
│   ├── stamina.py              # Xả thể lực thông minh (kích hoạt khi >= 85% hoặc 22h+)
│   ├── adventure_road.py       # Con đường mạo hiểm (đánh tiến -> Thất bại -> Đặt lại 1/1 -> Quét tất cả)
│   ├── aether_paradise.py      # Thiên đường Aether 7 tầng (tách thẻ 1-4 cột w>350px, buff, đổi pet ngất, rương free/tầng)
│   ├── elemental_trial.py      # Khiêu chiến Nguyên tố (ưu tiên Boss S, giữ phòng kiểm tra định kỳ, không Từ bỏ)
│   ├── events_scanner.py       # Tầng 1 (Cố định) + Tầng 2 (Generic Red-Dot Claimer) + Tự chụp unknown_events/
│   ├── events_plugins/         # Tầng 3 (Plugin rời cho event 7 ngày: lucky_box, carnival, mystery_explore, pocket_search)
│   └── fishing.py              # Câu cá (persistent sendevent Protocol A/B + try..finally touch_up + Bộ tăng tốc x3<->x1)
├── templates/                  # PNG cắt từ screencap gốc (common/, day/, night/)
├── data/                       # state_<device_id>.json (cách ly theo máy ảo)
├── logs/                       # Log theo device_id + unknown_events/ + incident screenshots
├── utils/
│   └── telegram_bot.py         # Gửi báo cáo ngày, cảnh báo Watchdog/Reboot/KC/Event lạ (dùng stdlib urllib)
└── main.py                     # CLI + Context-Aware Scheduler + Multi-Instance ThreadPoolExecutor
```

---

## 2. 7 Quy chuẩn Core Chốt Cứng

1. **Chuẩn hóa LDPlayer & Khóa ADB/LDConsole**:
   - Cố định giả lập ở **`1280×720` (Landscape)**, **DPI `240`**, **`30 FPS`**, tắt âm thanh và thông báo hệ thống.
   - Khóa cứng đường dẫn `adb.exe` đi kèm LDPlayer (`D:\LDPlayer\LDPlayer9\adb.exe`) và ánh xạ `ld_index` tới `ldconsole.exe` để có thể `ldconsole.exe reboot --index <ld_index>` khi `force-stop` game thất bại liên tiếp.
   - Tuyệt đối mọi thao tác đọc/ghi ảnh dùng hàm Unicode-safe (`np.fromfile` / `cv2.imencode` + `buf.tofile`) và mọi lệnh `subprocess` truyền list arg (không dùng `shell=True`).

2. **Capture Binary & Dynamic Input (`capture.py` + `adb_client.py`)**:
   - **Capture**: Gọi `adb exec-out screencap` ở chế độ binary (`text=False`), đọc header 12 byte đầu bằng `struct.unpack_from("<III", raw, 0)` lấy `(w, h, fmt)`. Chỉ nhận frame hợp lệ khi `fmt in (1, 2)`, `w > h`, `w == 1280`, `h == 720` và `hdr_len = len(raw) - w*h*4` thuộc `(12, 16)`; mọi sai lệch tự fallback `screencap -p` (`PNG decode`).
   - **Dynamic Input (`getevent -lp`)**: Tự dò `/dev/input/eventX`, dải `max_x / max_y` và giao thức `Protocol B` (`ABS_MT_SLOT` + `ABS_MT_TRACKING_ID`) hoặc `Protocol A` (`SYN_MT_REPORT`), quy đổi tọa độ `[0..1279, 0..719]` theo đúng dải phần cứng thực tế.
   - Mọi thao tác giữ chạm liên tục (Câu cá) bắt buộc dùng `try...finally` / context manager để đảm bảo luôn gửi `touch_up()` (`TRACKING_ID -1` + `BTN_TOUCH 0` + `SYN_REPORT`) ngay cả khi xảy ra lỗi.

3. **Vision 3 Tầng & Bounded `RapidOcrPool`**:
   - **Tầng 1 (Tĩnh)**: Template Matching trong ROI cố định với 3 lớp thư mục `common/`, `day/`, `night/`.
   - **Tầng 2 (Modal Detection chuẩn Ngày/Đêm)**: Đo **đỉnh sáng (90th percentile V-channel)** trên dải số thanh tài nguyên `top-bar` `(735, 10, 1225, 52)` và so sánh theo tỷ lệ `V_now / V_base < 0.65` (thay vì ngưỡng cứng dễ nhầm Sảnh ban đêm).
   - **Tầng 3 (Động + Đa luồng không nghẽn)**: Tiền lọc vùng có chấm đỏ HSV trên Row 1/Row 2 trước khi chạy cửa sổ trượt OCR `135px` (overlap ~63px); cộng thêm lịch quét lưới định kỳ (mỗi 6 giờ) để bắt các sự kiện không hiện chấm đỏ ngoài Sảnh (như *Thám hiểm kỳ thú*). Khóa `RapidOcrPool` chỉ trên **từng lần suy luận đơn lẻ**, chia tải `1 worker / 3 tab`.

4. **Điều hướng An toàn (`navigator.py`)**:
   - `go_home()` chạy tối đa **18 bước**: ưu tiên nhận diện Sảnh chính -> xử lý màn chọn 3 thẻ thưởng -> overlay *"Nhấp vùng trống bất kỳ"* -> Template nút đóng (`Pokéball`, `X cam/vàng/trắng`, `Back`) -> Back UI tròn cam góc trên trái `(66, 42)` (kiểm tra viền cam sáng tránh bấm nhầm Avatar).
   - Luôn có bộ dò hộp thoại *"Xác nhận thoát game"* (`EXIT_CONFIRM`) để bấm `Hủy` ngay nếu có thao tác thoát quá tay.

5. **Lá chắn Bảo vệ Tài nguyên 3 Lớp (`diamond_guard.py`)**:
   - **Lớp 1 (Pre-click)**: Quét biểu tượng KC/FXu + từ khóa phí chỉ trong **bbox nút + dải 40px ngay phía trên nút** (tránh quét sang cột icon phần thưởng gây chặn nhầm).
   - **Whitelist/Blacklist cho Generic Claimer**: Chỉ bấm nút có nhãn nằm trong whitelist nhận thưởng (`nhan`, `nhan tat`, `nhan nhanh`, `nhan mien phi`, `dung`, `diem danh`, `mo`), khóa cứng nút tiêu vé/chuyển hướng (`doi`, `trao doi`, `rut`, `quay`, `den`, `mua`, `fxu`, `nap`, `phat`, `mo khoa`, `gia han`).
   - **Lớp 2 (Post-click)**: Bỏ qua nếu đang là overlay nhận thưởng; chỉ dừng khi xuất hiện hộp thoại xác nhận hành động tốn phí (`tieu hao`, `xac nhan mua`, `khong du`, `nap them`, `fxu`, `mo khoa`).
   - **Lớp 3 (Diamond Ledger)**: Đọc 2 lần khớp nhau tại Sảnh chính (cách `0.3s`), tính sai số làm tròn theo bậc hiển thị `K` (`0 KC` nếu số hiển thị `< 10,000` đầy đủ từng đơn vị; `15 KC` nếu `xx.xxK`; `105 KC` nếu `xx.xK`). Hụt vượt mức cho phép trong `spend_policy.yaml` → lưu ảnh chụp bằng chứng + khóa module trong ngày + cảnh báo Telegram.

6. **Context-Aware + Atomic State + Watchdog Đa Trạng Thái**:
   - `state_<device_id>.json` ghi nguyên tử qua `.tmp` → `os.replace`, tự động reset khi qua **05:00 sáng**.
   - `context_engine.py`: Nếu Thể lực `>= 85%` (hoặc từ `22h+`), tự động ưu tiên chèn `stamina.py` để không lãng phí hồi thể lực tự nhiên.
   - `watchdog.py`: Chu kỳ thường `180s`, trong trận `300s` (**không tắt Watchdog trong trận**), `PAUSED` khi đang nghỉ giữa chu kỳ. Đóng băng khung hình (`similarity >= 0.99`) vượt ngưỡng → chụp ảnh lỗi → restart game; restart quá `3 lần / 15 phút` → `ldconsole.exe reboot`.

7. **Humanizer 2 Chế Độ**:
   - Chế độ thường cho menu: `random_offset (±3..8px)` + `delay (0.8–2.5s)`.
   - `fast_mode=True` cho chuỗi đóng overlay nhận thưởng và vòng lặp phản hồi thực thời của minigame Câu cá.

---

## 3. Cơ chế Đặc thù v3.2 cho Phân hệ Game

### Khiêu chiến Nguyên tố (`elemental_trial.py`)
1. Quét 4 nguyên tố khả dụng trong ngày, ưu tiên vào nguyên tố/phòng có **Pocket mục tiêu bậc `S`** trước bậc `A`.
2. Vào/tạo phòng (hoặc `Tham gia nhanh` phòng bậc `S`), bấm **Lời mời Guild** + **Lời mời nhóm**, đọc đồng hồ **`Đặt lại trong: HH:MM:SS`**.
3. **Không bấm `Từ bỏ` khi thiếu người**: nếu chưa đủ người để `Bắt đầu thử thách`, thoát ra bằng **Back `(66, 42)`** để giữ phòng và lưu lịch kiểm tra lại vào `state_<device_id>.json` (mỗi `12 phút`, còn hiệu lực theo đồng hồ kết thúc).
4. Khi tới chu kỳ kiểm tra lại: vào phòng kiểm tra slot đồng đội → nếu có thêm người thì bấm **Bắt đầu thử thách**; nếu vẫn thiếu người hoặc đánh `Thất bại` thì thoát ra làm việc khác, chỉ dừng kiểm tra trong ngày khi hết `3/3` lượt hoặc hết thời gian phòng.

### Hệ thống Sự kiện 3 Tầng (`events_scanner.py` + `events_plugins/`)
- **Tầng 1 (Cố định)**: Điểm danh, 4-Rail Phúc lợi/Hạn giờ (Tiệc Poké 3 bữa + Quà cấp độ + Hoàn trả KC + Tặng phiếu Ưu đãi), Gói quà 0đ, Thẻ Phiêu lưu, Đăng nhập 7 ngày.
- **Tầng 2 (Generic Red-Dot Claimer)**: Tự quét Row 1 / Row 2 (trái + phải) & tab sự kiện bằng whitelist nhận miễn phí. Nếu sau khi quét vẫn còn chấm đỏ mà chưa khớp plugin nào → chụp ảnh lưu vào `logs/unknown_events/` và gửi thông báo Telegram.
- **Tầng 3 (Plugin xoay vòng 7 ngày)**: Tách rời `lucky_box.py`, `carnival.py`, `mystery_explore.py`, `pocket_search.py` và điều khiển bật/tắt bằng `config/events_registry.yaml` để cập nhật nhanh mỗi tuần mà không ảnh hưởng Core.

---

## 4. Lộ trình Triển khai 3 Chặng & Cổng Go/No-Go

- **Chặng 1 — Core Architecture & Daily MVP**: Xây toàn bộ `core/` + `config/` + `utils/` + nhóm module ngày ổn định (`daily_basic`, `economy_free`, `adventure_daily`, `guild`, `arena_indigo`, `stamina`).
  - *Cổng Go/No-Go 1*: Chạy 48h trên tài khoản phụ `< 10,000 KC` (0 KC thất thoát, rớt mạng tự cứu, không lặp việc sau restart).
- **Chặng 2 — Phân hệ Chuyên sâu & Sự kiện 3 Tầng**: `adventure_road`, `elemental_trial` (giữ phòng + re-check), `aether_paradise` (7 tầng, tách thẻ `w > 350px`, reset rương theo tầng), `events_scanner` + `events_plugins/`.
  - *Cổng Go/No-Go 2*: Vượt Aether nhiều tầng ổn định, nhận sạch quà miễn phí có chứa Kim Cương mà không bị Guard ngắt nhầm.
- **Chặng 3 — Minigame Real-time, Multi-Instance & Giám sát 24/7**: `fishing.py` (`Protocol A/B` + `try..finally` + `Bộ tăng tốc x3<->x1`), bật `ThreadPoolExecutor` đa tab LDPlayer (`--max-workers`), Telegram report & stress-test.

---

## 5. 6 Bài Test Nghiệm Thu Bắt Buộc
1. **Test 1-KC trên acc phụ (`< 10,000 KC`)**: Chạy qua toàn bộ bẫy (`Điểm danh bù 10 KC`, `Gói FXu`, `Thẻ Phiêu lưu`, `Slot 2-7 Huấn luyện Guild`, `Lì xì phát`, `Rương Aether lần 2`, nút `Đổi` vé) với `spend_policy = 0` → `KC_sau >= KC_trước` 100%.
2. **Test Bẫy Ngược (False Positive)**: Nhận quà miễn phí có Kim Cương (Carnival, 7 Ngày, Điểm danh tích lũy, Bất ngờ ập đến) → nhận đủ, không báo động giả.
3. **Test Sảnh Ngày/Đêm & Hộp Thoại Thoát Game**: `go_home()` từ menu sâu 4 tầng + overlay tối nền trong cả 2 khung sáng/tối.
4. **Test Mất Mạng, Treo Trận & `ldconsole reboot`**: Ngắt mạng giữa trận (Watchdog `300s` tự cứu), tắt nóng khi đang ghi `state` (JSON không corrupt), fail liên tiếp 3 lần → `ldconsole reboot`.
5. **Test An Toàn Cảm Ứng Câu Cá (`hold_touch`)**: Giả lập exception khi đang giữ tay → `touch_up()` được gửi sạch trong `finally`, click menu sau đó hoạt động bình thường.
6. **Test Đa Luồng (Multi-Instance)**: 2–4 tab LDPlayer chạy song song chia sẻ `RapidOcrPool` → kiểm tra cách ly `state_<device_id>.json`, độ trễ OCR và tiêu thụ RAM.
