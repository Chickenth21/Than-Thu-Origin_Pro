from __future__ import annotations

import random
import time
from contextlib import contextmanager
from typing import Iterator, Optional, Tuple


class Humanizer:
    """
    Two-mode anti-ban humanizer:
    - Normal mode: adds random tap jitter (±offset_px) and natural menu delay (delay_min..delay_max).
    - Fast mode (`fast_mode=True` or `fast_section()`): zero jitter and exact/minimal delay for
      real-time Fishing minigame or rapid reward-overlay dismissal.
    """

    def __init__(
        self,
        offset_px: int = 4,
        delay_min_sec: float = 0.8,
        delay_max_sec: float = 2.0,
        fast_mode: bool = False,
    ) -> None:
        self.offset_px = max(0, int(offset_px))
        self.delay_min_sec = max(0.0, float(delay_min_sec))
        self.delay_max_sec = max(self.delay_min_sec, float(delay_max_sec))
        self.fast_mode = fast_mode

    @contextmanager
    def fast_section(self) -> Iterator[None]:
        prev = self.fast_mode
        self.fast_mode = True
        try:
            yield
        finally:
            self.fast_mode = prev

    def jitter_point(self, x: int, y: int, fast_mode: Optional[bool] = None) -> Tuple[int, int]:
        use_fast = self.fast_mode if fast_mode is None else fast_mode
        if use_fast or self.offset_px <= 0:
            return int(x), int(y)
        dx = random.randint(-self.offset_px, self.offset_px)
        dy = random.randint(-self.offset_px, self.offset_px)
        return max(0, min(1279, int(x) + dx)), max(0, min(719, int(y) + dy))

    def jitter_delay(self, base_delay: Optional[float] = None, fast_mode: Optional[bool] = None) -> float:
        use_fast = self.fast_mode if fast_mode is None else fast_mode
        if use_fast:
            return max(0.0, float(base_delay)) if base_delay is not None else 0.1
        if base_delay is not None:
            return max(0.15, float(base_delay) + random.uniform(0.0, 0.28))
        return random.uniform(self.delay_min_sec, self.delay_max_sec)

    def sleep(self, base_delay: Optional[float] = None, fast_mode: Optional[bool] = None) -> float:
        sec = self.jitter_delay(base_delay=base_delay, fast_mode=fast_mode)
        if sec > 0:
            time.sleep(sec)
        return sec
