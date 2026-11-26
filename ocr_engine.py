import atexit
import logging
import os
import re
import subprocess
import tempfile
import unicodedata
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

logger = logging.getLogger(__name__)

ROI = Tuple[int, int, int, int]


class OcrEngine:
    """
    Fast local OCR wrapper:
    - Uses RapidOCR (rapidocr-onnxruntime) when available (~40-70ms per crop, full Vietnamese).
    - Falls back to a single persistent Windows.Media.Ocr PowerShell worker if RapidOCR is unavailable.
    """

    def __init__(self) -> None:
        self._rapid = None
        self._ps_proc: Optional[subprocess.Popen] = None
        self.backend = "none"
        try:
            from rapidocr_onnxruntime import RapidOCR  # type: ignore

            self._rapid = RapidOCR()
            self.backend = "rapidocr"
            logger.info("OcrEngine khởi tạo với RapidOCR (ONNX Runtime).")
        except Exception as exc:
            logger.warning("Không nạp được RapidOCR (%s), chuyển sang Windows.Media.Ocr.", exc)
            self._init_winrt_worker()

    def _init_winrt_worker(self) -> None:
        script = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($WinRtTask, $ResultType) {
    $netTask = $asTaskGeneric.MakeGenericMethod($ResultType).Invoke($null, @($WinRtTask))
    $netTask.Wait() | Out-Null
    return $netTask.Result
}
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) {
    $lang = [Windows.Globalization.Language]::new('en-US')
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
}
while ($null -ne ($path = [Console]::In.ReadLine())) {
    if ($path -eq '__EXIT__') { break }
    try {
        $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
        $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bmp = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $res = Await ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
        $stream.Dispose()
        foreach ($ln in $res.Lines) {
            [Console]::Out.WriteLine($ln.Text)
        }
    } catch {
        [Console]::Out.WriteLine('')
    }
    [Console]::Out.WriteLine('__END__')
    [Console]::Out.Flush()
}
"""
        try:
            self._ps_proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            self.backend = "winrt"
            atexit.register(self.close)
        except Exception as exc:
            logger.error("Không thể khởi tạo Windows.Media.Ocr: %s", exc)

    def close(self) -> None:
        if self._ps_proc is not None and self._ps_proc.poll() is None:
            try:
                assert self._ps_proc.stdin is not None
                self._ps_proc.stdin.write("__EXIT__\n")
                self._ps_proc.stdin.flush()
                self._ps_proc.wait(timeout=2)
            except Exception:
                self._ps_proc.kill()
            self._ps_proc = None

    @staticmethod
    def normalize_vn(text: str) -> str:
        if not text:
            return ""
        text = text.replace("đ", "d").replace("Đ", "D")
        decomposed = unicodedata.normalize("NFKD", text)
        stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
        return re.sub(r"\s+", " ", stripped).strip().lower()

    @staticmethod
    def _crop(img: np.ndarray, roi: Optional[ROI], upscale: float = 2.0) -> np.ndarray:
        if roi is not None:
            x1, y1, x2, y2 = roi
            h, w = img.shape[:2]
            sub = img[max(0, y1):min(h, y2), max(0, x1):min(w, x2)]
        else:
            sub = img
        if sub.size == 0:
            return sub
        if upscale and abs(upscale - 1.0) > 0.05:
            sub = cv2.resize(sub, None, fx=upscale, fy=upscale, interpolation=cv2.INTER_CUBIC)
        return sub

    def read_lines(self, img: np.ndarray, roi: Optional[ROI] = None, upscale: float = 2.0) -> List[str]:
        crop = self._crop(img, roi, upscale=upscale)
        if crop.size == 0:
            return []

        if self._rapid is not None:
            try:
                res, _ = self._rapid(crop)
                if not res:
                    return []
                lines: List[str] = []
                for item in res:
                    if len(item) >= 2 and item[1]:
                        lines.append(str(item[1]).strip())
                return lines
            except Exception as exc:
                logger.debug("RapidOCR lỗi trên crop: %s", exc)
                return []

        if self._ps_proc is not None and self._ps_proc.poll() is None:
            fd, tmp_path = tempfile.mkstemp(suffix=".png")
            os.close(fd)
            try:
                ok, buf = cv2.imencode(".png", crop)
                if ok:
                    buf.tofile(tmp_path)
                    assert self._ps_proc.stdin is not None and self._ps_proc.stdout is not None
                    self._ps_proc.stdin.write(tmp_path + "\n")
                    self._ps_proc.stdin.flush()
                    lines = []
                    while True:
                        line = self._ps_proc.stdout.readline()
                        if not line:
                            break
                        s = line.rstrip("\r\n")
                        if s == "__END__":
                            break
                        if s.strip():
                            lines.append(s.strip())
                    return lines
            finally:
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
        return []

    def read_text(self, img: np.ndarray, roi: Optional[ROI] = None, upscale: float = 2.0) -> str:
        return " ".join(self.read_lines(img, roi=roi, upscale=upscale)).strip()

    @staticmethod
    def parse_compact_number(text: str) -> Optional[float]:
        """Parse strings like '98.57K', '43.94M', '425,185', or '115/185' (returns numerator)."""
        if not text:
            return None
        s = text.strip().replace(",", "").replace(" ", "")
        if "/" in s:
            s = s.split("/", 1)[0]
        m = re.search(r"(\d+(?:\.\d+)?)([kKmMbB]?)", s)
        if not m:
            return None
        val = float(m.group(1))
        unit = m.group(2).lower()
        if unit == "k":
            val *= 1_000.0
        elif unit == "m":
            val *= 1_000_000.0
        elif unit == "b":
            val *= 1_000_000_000.0
        return val

    @staticmethod
    def parse_fraction(text: str) -> Tuple[Optional[int], Optional[int]]:
        if not text:
            return None, None
        s = text.strip().replace(",", "").replace(" ", "")
        m = re.search(r"(\d+)[/\\|]+(\d+)", s)
        if not m:
            return None, None
        return int(m.group(1)), int(m.group(2))

    def read_top_resources(self, img: np.ndarray) -> Dict[str, Optional[float]]:
        """Read top resource bar (1280x720) -> gold, diamonds, stamina_cur, stamina_max."""
        gold_txt = self.read_text(img, roi=(735, 10, 845, 52), upscale=2.5)
        diam_txt = self.read_text(img, roi=(915, 10, 1025, 52), upscale=2.5)
        stam_txt = self.read_text(img, roi=(1115, 10, 1222, 52), upscale=2.5)
        st_cur, st_max = self.parse_fraction(stam_txt)
        return {
            "gold": self.parse_compact_number(gold_txt),
            "diamonds": self.parse_compact_number(diam_txt),
            "stamina_cur": float(st_cur) if st_cur is not None else None,
            "stamina_max": float(st_max) if st_max is not None else None,
            "gold_raw": gold_txt,
            "diamonds_raw": diam_txt,
            "stamina_raw": stam_txt,
        }

    def has_paid_keyword(self, text: str) -> bool:
        norm = self.normalize_vn(text)
        if not norm:
            return False
        if re.search(r"\b\d+\s*(kc|fxu|vnd)\b", norm):
            return True
        for kw in ("fxu", "uu dai nap", "nap dau", "nap ngay", "tieu hao: ", "tieu hao "):
            if kw in norm and any(ch.isdigit() for ch in norm):
                # Allow Gold-only strings where 'vang' or 'xu' appears without KC/FXu
                if "kc" in norm or "fxu" in norm or "kim cuong" in norm or "vnd" in norm:
                    return True
        return any(kw in norm for kw in ("fxu", "nap dau", "nap ngay", "uu dai nap", "kim cuong"))
