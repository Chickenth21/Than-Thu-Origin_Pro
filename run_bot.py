import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")

import argparse
import json
import logging
import sys
import time
from pathlib import Path

from game_bot import ThanthuBot


def setup_logging(log_dir: Path) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "bot.log"
    fmt = "%(asctime)s [%(levelname)s] %(message)s"
    handlers = [
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(log_file, encoding="utf-8"),
    ]
    logging.basicConfig(level=logging.INFO, format=fmt, handlers=handlers)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Bot tự động chơi Thần Thú Origin trên LDPlayer (Tối ưu Lực Chiến, Bảo toàn Kim Cương)"
    )
    parser.add_argument("--config", default="config.json", help="Đường dẫn file config.json")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="Chạy 1 chu kỳ tối ưu đầy đủ rồi dừng")
    mode.add_argument("--loop", action="store_true", help="Chạy lặp liên tục (treo máy tự động)")
    parser.add_argument("--dry-run", action="store_true", help="Chỉ kiểm tra nhận diện, không chạm màn hình")
    parser.add_argument("--module", default=None, help="Chỉ chạy 1 module cụ thể (vd: upgrade_core_team_only)")
    args = parser.parse_args()

    root = Path(__file__).resolve().parent
    setup_logging(root / "logs")
    config_path = (root / args.config) if not Path(args.config).is_absolute() else Path(args.config)

    bot = ThanthuBot(config_path=config_path, dry_run=args.dry_run)
    interval = int(json.loads(config_path.read_text(encoding="utf-8")).get("loop_interval_seconds", 300))

    if args.loop:
        logging.info("Bắt đầu chế độ treo máy (--loop), chu kỳ mỗi %d giây. Nhấn Ctrl+C để dừng.", interval)
        try:
            while True:
                bot.run_once(only_module=args.module)
                logging.info("Nghỉ %d giây trước chu kỳ tiếp theo...", interval)
                time.sleep(interval)
        except KeyboardInterrupt:
            logging.info("Đã dừng bot theo yêu cầu người dùng (Ctrl+C).")
            return 0
    else:
        bot.run_once(only_module=args.module)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
