"""Local CPU-only Windows WinRT OCR engine with CJK clustering and danger tagging."""

from __future__ import annotations

import atexit
import hashlib
import itertools
import json
import os
import re
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .gate import is_dangerous

_WORKER_SCRIPT = Path(__file__).resolve().parent / "ocr_worker.ps1"
_CJK_SPACE_RE = re.compile(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])")
_ROI_SEQ = itertools.count(1)


@dataclass(frozen=True)
class OcrSpan:
    id: int
    ref: str
    text: str
    bbox: tuple[int, int, int, int]  # (x0, y0, x1, y1) in view coordinates
    danger: bool = False


def _collapse_cjk_spaces(words: list[str]) -> str:
    joined = " ".join(w.strip() for w in words if w and w.strip())
    return _CJK_SPACE_RE.sub("", joined).strip()


def cluster_ocr_lines(
    raw_lines: list[dict[str, Any]],
    *,
    scale_x: float = 1.0,
    scale_y: float = 1.0,
    offset_x: int = 0,
    offset_y: int = 0,
) -> list[OcrSpan]:
    """Group raw WinRT OCR lines into clickable spans, splitting wide horizontal gaps."""
    spans: list[OcrSpan] = []
    next_id = 1

    for line in raw_lines or []:
        words = sorted(line.get("words") or [], key=lambda w: float(w.get("x", 0)))
        if not words:
            continue

        groups: list[list[dict[str, Any]]] = [[words[0]]]
        for word in words[1:]:
            prev = groups[-1][-1]
            prev_right = float(prev.get("x", 0)) + float(prev.get("w", 0))
            gap_threshold = max(18.0, float(prev.get("h", 16)) * 1.4)
            if float(word.get("x", 0)) - prev_right > gap_threshold:
                groups.append([word])
            else:
                groups[-1].append(word)

        for grp in groups:
            text = _collapse_cjk_spaces([str(w.get("text", "")) for w in grp])
            if not text:
                continue
            raw_x0 = min(float(w.get("x", 0)) for w in grp)
            raw_y0 = min(float(w.get("y", 0)) for w in grp)
            raw_x1 = max(float(w.get("x", 0)) + float(w.get("w", 0)) for w in grp)
            raw_y1 = max(float(w.get("y", 0)) + float(w.get("h", 0)) for w in grp)

            x0 = int(round(raw_x0 * scale_x)) + int(offset_x)
            y0 = int(round(raw_y0 * scale_y)) + int(offset_y)
            x1 = max(x0 + 1, int(round(raw_x1 * scale_x)) + int(offset_x))
            y1 = max(y0 + 1, int(round(raw_y1 * scale_y)) + int(offset_y))

            sig = f"{text}|{x0 // 8}|{y0 // 8}"
            ref = hashlib.sha1(sig.encode("utf-8")).hexdigest()[:12]
            spans.append(
                OcrSpan(
                    id=next_id,
                    ref=ref,
                    text=text,
                    bbox=(x0, y0, x1, y1),
                    danger=is_dangerous(text, "Button"),
                )
            )
            next_id += 1

    return spans


class _OcrWorker:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None

    def _start_locked(self) -> subprocess.Popen[str]:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        self._proc = subprocess.Popen(
            [
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(_WORKER_SCRIPT),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        return self._proc

    def close(self) -> None:
        with self._lock:
            proc = self._proc
            self._proc = None
            if proc is None:
                return
            try:
                if proc.poll() is None and proc.stdin:
                    proc.stdin.write("__QUIT__\n")
                    proc.stdin.flush()
                    proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def recognize(self, image_path: str, timeout: float = 15.0) -> dict[str, Any]:
        resolved = str(Path(image_path).resolve())
        with self._lock:
            last_err = ""
            for _attempt in range(2):
                proc = self._start_locked()
                try:
                    assert proc.stdin is not None and proc.stdout is not None
                    proc.stdin.write(resolved + "\n")
                    proc.stdin.flush()
                    line = self._readline_with_timeout(proc.stdout, timeout)
                    if not line:
                        raise RuntimeError("empty_ocr_response")
                    return json.loads(line)
                except Exception as exc:
                    last_err = f"{type(exc).__name__}: {exc}"
                    try:
                        proc.kill()
                    except Exception:
                        pass
                    self._proc = None
            return {"ok": False, "error": last_err or "ocr_failed", "ms": 0, "lines": []}

    @staticmethod
    def _readline_with_timeout(stream, timeout: float) -> str:
        result: list[str] = []
        exc_box: list[BaseException] = []

        def _reader() -> None:
            try:
                result.append(stream.readline())
            except BaseException as exc:  # pragma: no cover
                exc_box.append(exc)

        t = threading.Thread(target=_reader, daemon=True)
        t.start()
        t.join(timeout=timeout)
        if t.is_alive():
            raise TimeoutError("ocr_worker_timeout")
        if exc_box:
            raise exc_box[0]
        return result[0] if result else ""


_WORKER = _OcrWorker()
atexit.register(_WORKER.close)


def recognize_image(image_path: str, *, timeout: float = 15.0) -> dict[str, Any]:
    """Run persistent local WinRT OCR on an image file path."""
    return _WORKER.recognize(image_path, timeout=timeout)


def recognize_pil(
    img: Any,
    *,
    roi: tuple[int, int, int, int] | None = None,
    max_dim: int = 1280,
    timeout: float = 10.0,
) -> tuple[list[OcrSpan], int, str]:
    """Run fast zero-compression BMP ROI WinRT OCR directly on a PIL Image."""
    from PIL import Image

    if roi is not None:
        rx0 = max(0, min(int(roi[0]), img.width))
        ry0 = max(0, min(int(roi[1]), img.height))
        rx1 = max(0, min(int(roi[2]), img.width))
        ry1 = max(0, min(int(roi[3]), img.height))
        if rx1 <= rx0 or ry1 <= ry0:
            return [], 0, "empty_roi"
        crop = img.crop((rx0, ry0, rx1, ry1))
        ox, oy = rx0, ry0
    else:
        crop = img
        ox, oy = 0, 0

    cw, ch = crop.size
    if cw <= 0 or ch <= 0:
        return [], 0, "empty_roi"

    scaled = crop
    if max_dim > 0 and max(cw, ch) > max_dim:
        ratio = max_dim / max(cw, ch)
        nw = max(1, int(round(cw * ratio)))
        nh = max(1, int(round(ch * ratio)))
        scaled = crop.resize((nw, nh), Image.Resampling.BILINEAR)
    else:
        nw, nh = cw, ch

    if scaled.mode != "RGB":
        scaled = scaled.convert("RGB")

    roi_dir = Path(tempfile.gettempdir()) / "computer-use-lite" / "roi"
    roi_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = roi_dir / f"roi_{os.getpid()}_{next(_ROI_SEQ)}.bmp"
    try:
        scaled.save(tmp_path, format="BMP")
        res = recognize_image(str(tmp_path), timeout=timeout)
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass

    ms = int(res.get("ms", 0))
    if not res.get("ok"):
        return [], ms, str(res.get("error") or "ocr_failed")

    spans = cluster_ocr_lines(
        res.get("lines") or [],
        scale_x=cw / max(nw, 1),
        scale_y=ch / max(nh, 1),
        offset_x=ox,
        offset_y=oy,
    )
    return spans, ms, ""
