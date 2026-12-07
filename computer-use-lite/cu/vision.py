"""DPI-safe visual observation, SoM annotation, zoom, and controlled actions (V2 engine)."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import tempfile
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageGrab

from . import clipboard
from . import ocr as ocr_mod
from .backends import native
from .gate import check_confirm, is_denied_process
from .model import Verdict, error, unverified, verified

_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32
_MAX_SNAPSHOTS = 16
_VISUAL_DIFF_THRESHOLD = 0.0005
_DANGER_HIT_PAD = 8
_DRIFT_TOLERANCE_PX = 4

_INPUT_MOUSE = 0
_MOUSEEVENTF_MOVE = 0x0001
_MOUSEEVENTF_LEFTDOWN = 0x0002
_MOUSEEVENTF_LEFTUP = 0x0004
_MOUSEEVENTF_RIGHTDOWN = 0x0008
_MOUSEEVENTF_RIGHTUP = 0x0010
_MOUSEEVENTF_WHEEL = 0x0800
_MOUSEEVENTF_HWHEEL = 0x01000
_MOUSEEVENTF_ABSOLUTE = 0x8000
_MOUSEEVENTF_VIRTUALDESK = 0x4000
_WHEEL_DELTA = 120


def enable_dpi_awareness() -> None:
    """Opt into Per-Monitor V2 DPI awareness so Win32 rects and grabs stay 1:1."""
    try:
        _user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        _user32.SetProcessDPIAware()
    except Exception:
        pass


enable_dpi_awareness()


@dataclass
class ScreenshotSnapshot:
    screenshot_id: str
    hwnd: int
    target_label: str
    process: str
    window_rect: tuple[int, int, int, int]
    raw_size: tuple[int, int]
    view_size: tuple[int, int]
    raw_path: str
    view_path: str
    ocr_items: list[ocr_mod.OcrSpan] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)


_SNAPSHOTS: OrderedDict[str, ScreenshotSnapshot] = OrderedDict()


def _store_snapshot(snap: ScreenshotSnapshot) -> None:
    _SNAPSHOTS[snap.screenshot_id] = snap
    _SNAPSHOTS.move_to_end(snap.screenshot_id)
    while len(_SNAPSHOTS) > _MAX_SNAPSHOTS:
        _SNAPSHOTS.popitem(last=False)


def _get_snapshot(screenshot_id: str) -> ScreenshotSnapshot | None:
    snap = _SNAPSHOTS.get(screenshot_id)
    if snap is not None:
        _SNAPSHOTS.move_to_end(screenshot_id)
    return snap


def view_to_screen(
    vx: int,
    vy: int,
    *,
    window_rect: tuple[int, int, int, int],
    raw_size: tuple[int, int],
    view_size: tuple[int, int],
) -> tuple[int, int]:
    """Map view-image coordinates back to physical screen coordinates."""
    scale_x = raw_size[0] / max(view_size[0], 1)
    scale_y = raw_size[1] / max(view_size[1], 1)
    sx = int(round(window_rect[0] + vx * scale_x))
    sy = int(round(window_rect[1] + vy * scale_y))
    return sx, sy


def _shots_dir() -> Path:
    d = Path(tempfile.gettempdir()) / "computer-use-lite" / "shots"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _grab_rect(rect: tuple[int, int, int, int]) -> Image.Image:
    return ImageGrab.grab(bbox=rect, all_screens=True)


def _print_window(hwnd: int, rect: tuple[int, int, int, int]) -> Image.Image | None:
    """Capture a window's own surface directly via Win32 PrintWindow (works even if occluded)."""
    if not hwnd or not _user32.IsWindow(hwnd):
        return None
    full_rect = wt.RECT()
    if _user32.GetWindowRect(hwnd, ctypes.byref(full_rect)):
        cap_rect = (
            int(full_rect.left),
            int(full_rect.top),
            int(full_rect.right),
            int(full_rect.bottom),
        )
    else:
        cap_rect = rect
    w = int(cap_rect[2] - cap_rect[0])
    h = int(cap_rect[3] - cap_rect[1])
    if w <= 0 or h <= 0:
        return None
    try:
        import win32gui
        import win32ui
    except ImportError:
        return None

    hwnd_dc = None
    mfc_dc = None
    save_dc = None
    bitmap = None
    try:
        hwnd_dc = win32gui.GetWindowDC(hwnd)
        mfc_dc = win32ui.CreateDCFromHandle(hwnd_dc)
        save_dc = mfc_dc.CreateCompatibleDC()
        bitmap = win32ui.CreateBitmap()
        bitmap.CreateCompatibleBitmap(mfc_dc, w, h)
        save_dc.SelectObject(bitmap)
        ok = _user32.PrintWindow(hwnd, save_dc.GetSafeHdc(), 2)  # PW_RENDERFULLCONTENT
        if not ok:
            return None
        bits = bitmap.GetBitmapBits(True)
        img = Image.frombuffer("RGB", (w, h), bits, "raw", "BGRX", 0, 1).copy()
        if cap_rect != rect:
            dx0 = max(0, int(rect[0] - cap_rect[0]))
            dy0 = max(0, int(rect[1] - cap_rect[1]))
            dx1 = min(w, int(rect[2] - cap_rect[0]))
            dy1 = min(h, int(rect[3] - cap_rect[1]))
            if dx1 > dx0 and dy1 > dy0:
                img = img.crop((dx0, dy0, dx1, dy1))
        if img.getbbox() is None:
            return None
        return img
    except Exception:
        return None
    finally:
        if bitmap is not None:
            try:
                win32gui.DeleteObject(bitmap.GetHandle())
            except Exception:
                pass
        if save_dc is not None:
            try:
                save_dc.DeleteDC()
            except Exception:
                pass
        if mfc_dc is not None:
            try:
                mfc_dc.DeleteDC()
            except Exception:
                pass
        if hwnd_dc:
            try:
                win32gui.ReleaseDC(hwnd, hwnd_dc)
            except Exception:
                pass


def _virtual_screen_rect() -> tuple[int, int, int, int]:
    """Return physical virtual desktop bounds (left, top, right, bottom)."""
    try:
        vleft = int(_user32.GetSystemMetrics(76))
        vtop = int(_user32.GetSystemMetrics(77))
        vw = int(_user32.GetSystemMetrics(78))
        vh = int(_user32.GetSystemMetrics(79))
        if vw > 0 and vh > 0:
            return vleft, vtop, vleft + vw, vtop + vh
        sw = max(1, int(_user32.GetSystemMetrics(0)))
        sh = max(1, int(_user32.GetSystemMetrics(1)))
        return 0, 0, sw, sh
    except Exception:
        return 0, 0, 1920, 1080


def _rect_exceeds_screen(rect: tuple[int, int, int, int]) -> bool:
    vleft, vtop, vright, vbottom = _virtual_screen_rect()
    return (
        rect[0] < vleft
        or rect[1] < vtop
        or rect[2] > vright
        or rect[3] > vbottom
    )


def _point_offscreen_verdict(
    snap: ScreenshotSnapshot, vx: int, vy: int, sx: int, sy: int
) -> Verdict | None:
    vleft, vtop, vright, vbottom = _virtual_screen_rect()
    if sx < vleft or sx >= vright or sy < vtop or sy >= vbottom:
        return error(
            "target_offscreen",
            x=vx,
            y=vy,
            screen=[sx, sy],
            virtual_screen=[vleft, vtop, vright, vbottom],
            target=snap.target_label,
            detail="目标落点位于屏幕可见边界之外，请先将窗口移回屏幕内",
        )
    return None


def _grab_window(
    hwnd: int,
    rect: tuple[int, int, int, int],
    *,
    prefer_background: bool = False,
) -> Image.Image:
    """Capture target window; prefer PrintWindow in background/offscreen mode."""
    cx = int((rect[0] + rect[2]) // 2)
    cy = int((rect[1] + rect[3]) // 2)
    valid = bool(hwnd and _user32.IsWindow(hwnd))
    if valid and prefer_background and (
        _get_foreground_hwnd() != int(hwnd) or _rect_exceeds_screen(rect)
    ):
        img = _print_window(hwnd, rect)
        if img is not None:
            return img
    if not valid or (not _is_occluded(hwnd, cx, cy) and not _rect_exceeds_screen(rect)):
        return _grab_rect(rect)
    img = _print_window(hwnd, rect)
    if img is not None:
        return img
    return _grab_rect(rect)


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]


def get_user_idle_ms() -> int:
    """Return milliseconds since the user's last physical keyboard or mouse event."""
    try:
        info = _LASTINPUTINFO()
        info.cbSize = ctypes.sizeof(_LASTINPUTINFO)
        if not _user32.GetLastInputInfo(ctypes.byref(info)):
            return 999999
        tick = int(_kernel32.GetTickCount())
        return int((tick - int(info.dwTime)) & 0xFFFFFFFF)
    except Exception:
        return 999999


def _wait_user_idle(idle_grace_ms: int = 1500, max_wait_ms: int = 60000) -> tuple[bool, int]:
    """Patiently yield while user is active; return (is_idle, idle_ms) as soon as user pauses."""
    if idle_grace_ms <= 0:
        return True, get_user_idle_ms()
    deadline = time.monotonic() + max(0.0, float(max_wait_ms) / 1000.0)
    idle_ms = get_user_idle_ms()
    while idle_ms < idle_grace_ms:
        if time.monotonic() >= deadline:
            return False, idle_ms
        time.sleep(0.2)
        idle_ms = get_user_idle_ms()
    return True, idle_ms


def _get_foreground_hwnd() -> int:
    try:
        return int(_user32.GetForegroundWindow() or 0)
    except Exception:
        return 0


def _get_cursor_pos() -> tuple[int, int] | None:
    try:
        pt = wt.POINT()
        if _user32.GetCursorPos(ctypes.byref(pt)):
            return int(pt.x), int(pt.y)
    except Exception:
        pass
    return None


def _set_cursor_pos(x: int, y: int) -> None:
    try:
        _user32.SetCursorPos(int(x), int(y))
    except Exception:
        pass


def _capture_user_context() -> dict[str, Any]:
    return {
        "prev_hwnd": _get_foreground_hwnd(),
        "prev_cursor": _get_cursor_pos(),
    }


def _restore_user_context(ctx: dict[str, Any], borrowed_hwnd: int) -> bool:
    """Restore cursor position and prior foreground window after a brief hardware borrow."""
    try:
        prev_cursor = ctx.get("prev_cursor")
        if prev_cursor is not None:
            _set_cursor_pos(int(prev_cursor[0]), int(prev_cursor[1]))
        prev_hwnd = int(ctx.get("prev_hwnd") or 0)
        if (
            prev_hwnd
            and prev_hwnd != int(borrowed_hwnd)
            and _user32.IsWindow(prev_hwnd)
            and _user32.IsWindowVisible(prev_hwnd)
            and not _user32.IsIconic(prev_hwnd)
        ):
            _bring_foreground(prev_hwnd)
        return True
    except Exception:
        return False


def _bring_foreground(hwnd: int) -> None:
    try:
        if _user32.IsIconic(hwnd):
            _user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        fg = _user32.GetForegroundWindow()
        if fg == hwnd:
            return
        fg_tid = _user32.GetWindowThreadProcessId(fg, None) if fg else 0
        cur_tid = _kernel32.GetCurrentThreadId()
        attached = False
        if fg_tid and fg_tid != cur_tid:
            attached = bool(_user32.AttachThreadInput(cur_tid, fg_tid, True))
        try:
            _user32.BringWindowToTop(hwnd)
            _user32.ShowWindow(hwnd, 5)  # SW_SHOW
            _user32.SetForegroundWindow(hwnd)
            # Topmost-flash bypasses Windows background foreground lock reliably.
            _user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
            _user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
        finally:
            if attached:
                _user32.AttachThreadInput(cur_tid, fg_tid, False)
    except Exception:
        pass


def _is_occluded(hwnd: int, sx: int, sy: int) -> bool:
    try:
        pt = wt.POINT(int(sx), int(sy))
        hit = _user32.WindowFromPoint(pt)
        if not hit:
            return False
        root = _user32.GetAncestor(hit, 2)  # GA_ROOT = 2
        if not root or int(root) == int(hwnd):
            return False
        owner = _user32.GetAncestor(hit, 3)  # GA_ROOTOWNER = 3
        if owner and int(owner) == int(hwnd):
            return False
        pid_target = wt.DWORD()
        pid_hit = wt.DWORD()
        _user32.GetWindowThreadProcessId(int(hwnd), ctypes.byref(pid_target))
        _user32.GetWindowThreadProcessId(int(root), ctypes.byref(pid_hit))
        if pid_target.value and pid_target.value == pid_hit.value:
            return False
        return True
    except Exception:
        return False


def _send_mouse_abs(sx: int, sy: int, flags: int, mouse_data: int = 0) -> None:
    vleft = _user32.GetSystemMetrics(76)  # SM_XVIRTUALSCREEN
    vtop = _user32.GetSystemMetrics(77)  # SM_YVIRTUALSCREEN
    vw = max(1, _user32.GetSystemMetrics(78))  # SM_CXVIRTUALSCREEN
    vh = max(1, _user32.GetSystemMetrics(79))  # SM_CYVIRTUALSCREEN

    nx = int(round(((sx - vleft) * 65535) / max(1, vw - 1)))
    ny = int(round(((sy - vtop) * 65535) / max(1, vh - 1)))
    _user32.SetCursorPos(int(sx), int(sy))
    time.sleep(0.02)
    _user32.mouse_event(
        flags | _MOUSEEVENTF_ABSOLUTE | _MOUSEEVENTF_VIRTUALDESK,
        nx,
        ny,
        mouse_data,
        0,
    )


def _mouse_click(sx: int, sy: int) -> None:
    _send_mouse_abs(sx, sy, _MOUSEEVENTF_MOVE)
    time.sleep(0.04)
    _send_mouse_abs(sx, sy, _MOUSEEVENTF_LEFTDOWN)
    time.sleep(0.02)
    _send_mouse_abs(sx, sy, _MOUSEEVENTF_LEFTUP)


def _mouse_double_click(sx: int, sy: int) -> None:
    _mouse_click(sx, sy)
    time.sleep(0.05)
    _mouse_click(sx, sy)


def _mouse_right_click(sx: int, sy: int) -> None:
    _send_mouse_abs(sx, sy, _MOUSEEVENTF_MOVE)
    _send_mouse_abs(sx, sy, _MOUSEEVENTF_RIGHTDOWN)
    time.sleep(0.02)
    _send_mouse_abs(sx, sy, _MOUSEEVENTF_RIGHTUP)


def _mouse_scroll(sx: int, sy: int, spec: str | None) -> None:
    parsed = native._parse_scroll_spec(spec)
    if parsed is None:
        raise ValueError(f"invalid_scroll_spec:{spec}")
    direction, times = parsed
    _send_mouse_abs(sx, sy, _MOUSEEVENTF_MOVE)
    time.sleep(0.02)
    delta = _WHEEL_DELTA * times
    if direction == "up":
        _user32.mouse_event(_MOUSEEVENTF_WHEEL, 0, 0, delta, 0)
    elif direction == "down":
        _user32.mouse_event(_MOUSEEVENTF_WHEEL, 0, 0, -delta, 0)
    elif direction == "right":
        _user32.mouse_event(_MOUSEEVENTF_HWHEEL, 0, 0, delta, 0)
    elif direction == "left":
        _user32.mouse_event(_MOUSEEVENTF_HWHEEL, 0, 0, -delta, 0)


def _mouse_drag(sx0: int, sy0: int, sx1: int, sy1: int) -> None:
    _send_mouse_abs(sx0, sy0, _MOUSEEVENTF_MOVE)
    _send_mouse_abs(sx0, sy0, _MOUSEEVENTF_LEFTDOWN)
    steps = 8
    for i in range(1, steps + 1):
        ix = int(round(sx0 + (sx1 - sx0) * (i / steps)))
        iy = int(round(sy0 + (sy1 - sy0) * (i / steps)))
        _send_mouse_abs(ix, iy, _MOUSEEVENTF_MOVE)
        time.sleep(0.015)
    _send_mouse_abs(sx1, sy1, _MOUSEEVENTF_LEFTUP)


def _load_font(size: int = 12):
    font_path = Path(r"C:\Windows\Fonts\msyh.ttc")
    if font_path.is_file():
        try:
            return ImageFont.truetype(str(font_path), size)
        except Exception:
            pass
    return ImageFont.load_default()


def _annotate_view(img: Image.Image, spans: list[ocr_mod.OcrSpan]) -> Image.Image:
    out = img.copy()
    draw = ImageDraw.Draw(out)
    font = _load_font(12)

    # Subtle 100px ruler ticks along top and left edges for coordinate grounding
    for x in range(100, out.width, 100):
        draw.line([(x, 0), (x, 7)], fill="#64748b", width=1)
        draw.text((x + 2, 1), str(x), fill="#475569", font=font)
    for y in range(100, out.height, 100):
        draw.line([(0, y), (7, y)], fill="#64748b", width=1)
        draw.text((2, y + 2), str(y), fill="#475569", font=font)

    for span in spans:
        x0, y0, x1, y1 = span.bbox
        color = "#dc2626" if span.danger else "#2563eb"
        draw.rectangle((x0, y0, x1, y1), outline=color, width=2)
        tag = f"[{span.id}!]" if span.danger else f"[{span.id}]"
        ty = max(0, y0 - 15)
        tw = len(tag) * 7 + 4
        draw.rectangle((x0, ty, x0 + tw, ty + 14), fill=color)
        draw.text((x0 + 2, ty), tag, fill="#ffffff", font=font)
    return out


def compute_visual_diff(
    before_img: Image.Image, after_img: Image.Image
) -> tuple[float, tuple[int, int, int, int] | None]:
    """Compute changed pixel ratio (>12 grayscale delta) and diff bounding box."""
    b_l = before_img.convert("L")
    a_l = after_img.convert("L")
    if a_l.size != b_l.size:
        a_l = a_l.resize(b_l.size)
    diff = ImageChops.difference(b_l, a_l)
    mask = diff.point(lambda p: 255 if p > 12 else 0)
    bbox = mask.getbbox()
    if bbox is None:
        return 0.0, None
    changed_pixels = mask.histogram()[255]
    total_pixels = max(1, mask.width * mask.height)
    return changed_pixels / total_pixels, bbox


def observe(
    target: str,
    *,
    ocr: bool = True,
    annotate: bool = True,
    max_width: int = 1280,
    bring_to_front: bool = False,
) -> Verdict:
    """Capture a DPI-aware snapshot of a window in silent background mode by default."""
    found, candidates, reason = native.find(target)
    if found is None:
        return error(
            reason,
            target=target,
            candidates=[native._format_candidate(t) for t in candidates],
        )
    if is_denied_process(found.detail):
        return error("denied_sensitive_app", target=found.label, process=found.detail)
    if found.guard:
        return error(found.guard, target=found.label)

    hwnd = int(found.ident)
    if bring_to_front:
        _bring_foreground(hwnd)
        time.sleep(0.08)

    rect = native._window_rect(hwnd)
    if (
        rect is None
        or (rect[2] - rect[0]) < native.MIN_DIM
        or (rect[3] - rect[1]) < native.MIN_DIM
    ):
        return error("window_degenerate", target=found.label)

    raw_img = _grab_window(hwnd, rect, prefer_background=not bring_to_front)
    raw_size = raw_img.size
    if max_width > 0 and raw_img.width > max_width:
        new_h = max(1, round(raw_img.height * (max_width / raw_img.width)))
        view_img = raw_img.resize((max_width, new_h), Image.Resampling.LANCZOS)
    else:
        view_img = raw_img.copy()
    view_size = view_img.size

    snap_id = f"snap_{uuid.uuid4().hex[:10]}"
    shots = _shots_dir()
    raw_path = shots / f"{snap_id}_raw.png"
    view_path = shots / f"{snap_id}_view.png"
    raw_img.save(raw_path, format="PNG")

    spans: list[ocr_mod.OcrSpan] = []
    ocr_ms = 0
    ocr_error = ""
    if ocr:
        ocr_res = ocr_mod.recognize_image(str(raw_path))
        ocr_ms = int(ocr_res.get("ms", 0))
        if ocr_res.get("ok"):
            spans = ocr_mod.cluster_ocr_lines(
                ocr_res.get("lines") or [],
                scale_x=view_size[0] / max(raw_size[0], 1),
                scale_y=view_size[1] / max(raw_size[1], 1),
            )
        else:
            ocr_error = str(ocr_res.get("error", ""))

    rendered_view = _annotate_view(view_img, spans) if annotate else view_img
    rendered_view.save(view_path, format="PNG")

    snap = ScreenshotSnapshot(
        screenshot_id=snap_id,
        hwnd=hwnd,
        target_label=found.label,
        process=found.detail,
        window_rect=rect,
        raw_size=raw_size,
        view_size=view_size,
        raw_path=str(raw_path),
        view_path=str(view_path),
        ocr_items=spans,
    )
    _store_snapshot(snap)

    observed: dict[str, Any] = {
        "screenshot_id": snap_id,
        "target": found.label,
        "process": found.detail,
        "hwnd": hwnd,
        "silent_background": not bring_to_front,
        "path": str(view_path),
        "raw_size": list(raw_size),
        "view_size": list(view_size),
        "ocr_ms": ocr_ms,
        "ocr_count": len(spans),
        "elements": [
            {
                "id": s.id,
                "ref": s.ref,
                "text": s.text,
                "bbox": list(s.bbox),
                "danger": s.danger,
            }
            for s in spans
        ],
    }
    if ocr_error:
        observed["ocr_error"] = ocr_error
    return verified(**observed)


def zoom(
    screenshot_id: str,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    *,
    max_width: int = 1024,
) -> Verdict:
    """Crop a region directly from the full-resolution raw frame for small icons/text."""
    snap = _get_snapshot(screenshot_id)
    if snap is None:
        return error("screenshot_expired", screenshot_id=screenshot_id)

    vw, vh = snap.view_size
    if x0 < 0 or y0 < 0 or x1 > vw or y1 > vh or x1 <= x0 or y1 <= y0:
        return error("invalid_region", region=[x0, y0, x1, y1], view_size=[vw, vh])

    raw_file = Path(snap.raw_path)
    if not raw_file.is_file():
        return error("screenshot_expired", screenshot_id=screenshot_id)

    with Image.open(raw_file) as raw_img:
        rw, rh = raw_img.size
        rx0 = max(0, int(round(x0 * rw / max(vw, 1))))
        ry0 = max(0, int(round(y0 * rh / max(vh, 1))))
        rx1 = min(rw, max(rx0 + 1, int(round(x1 * rw / max(vw, 1)))))
        ry1 = min(rh, max(ry0 + 1, int(round(y1 * rh / max(vh, 1)))))
        crop = raw_img.crop((rx0, ry0, rx1, ry1))
        if max_width > 0 and crop.width > max_width:
            new_h = max(1, round(crop.height * (max_width / crop.width)))
            crop = crop.resize((max_width, new_h), Image.Resampling.LANCZOS)

        out_path = _shots_dir() / f"{screenshot_id}_zoom_{uuid.uuid4().hex[:6]}.png"
        crop.save(out_path, format="PNG")
        return verified(
            path=str(out_path),
            width=crop.width,
            height=crop.height,
            source_screenshot_id=screenshot_id,
            region=[x0, y0, x1, y1],
        )


def _find_danger_hit(
    snap: ScreenshotSnapshot, vx: int, vy: int, ocr_id: int | None
) -> ocr_mod.OcrSpan | None:
    if ocr_id is not None:
        for span in snap.ocr_items:
            if span.id == ocr_id and span.danger:
                return span
    for span in snap.ocr_items:
        if not span.danger:
            continue
        x0, y0, x1, y1 = span.bbox
        if (x0 - _DANGER_HIT_PAD) <= vx <= (x1 + _DANGER_HIT_PAD) and (
            y0 - _DANGER_HIT_PAD
        ) <= vy <= (y1 + _DANGER_HIT_PAD):
            return span
    return None


_POINTER_ACTIONS = ("click", "double_click", "right_click", "type_at", "scroll_at", "drag")
_BATCH_ACTIONS = _POINTER_ACTIONS + ("keys", "wait")


def _validate_snapshot_ready(screenshot_id: str) -> tuple[ScreenshotSnapshot | None, tuple[int, int, int, int] | None, Verdict | None]:
    snap = _get_snapshot(screenshot_id)
    if snap is None:
        return None, None, error("screenshot_expired", screenshot_id=screenshot_id)
    if is_denied_process(snap.process):
        return None, None, error("denied_sensitive_app", target=snap.target_label, process=snap.process)

    guard = native._guard(snap.hwnd)
    if guard:
        return None, None, error(guard, target=snap.target_label)

    cur_rect = native._window_rect(snap.hwnd)
    if cur_rect is None or any(
        abs(a - b) > _DRIFT_TOLERANCE_PX for a, b in zip(cur_rect, snap.window_rect)
    ):
        return (
            None,
            None,
            error(
                "window_moved_or_resized",
                target=snap.target_label,
                was=list(snap.window_rect),
                now=list(cur_rect) if cur_rect else None,
            ),
        )
    return snap, cur_rect, None


def _prepare_visual_step(
    snap: ScreenshotSnapshot,
    do: str,
    *,
    x: int | None = None,
    y: int | None = None,
    ocr_id: int | None = None,
    to_x: int | None = None,
    to_y: int | None = None,
    value: str | None = None,
    confirm: str | None = None,
    allowed_actions: tuple[str, ...] = _POINTER_ACTIONS,
) -> tuple[dict[str, Any] | None, Verdict | None]:
    if do not in allowed_actions:
        return None, error("unknown_action", do=do)

    if do == "wait":
        try:
            ms = int(value) if value is not None else 200
        except (TypeError, ValueError):
            return None, error("invalid_wait_ms", value=value)
        return {"do": "wait", "wait_ms": max(0, min(ms, 3000)), "vx": 0, "vy": 0}, None

    if do == "keys":
        if not value:
            return None, error("missing_keys_value", do=do)
        return {"do": "keys", "value": str(value), "vx": 0, "vy": 0}, None

    vw, vh = snap.view_size
    if ocr_id is not None:
        matched = next((s for s in snap.ocr_items if s.id == ocr_id), None)
        if matched is None:
            return None, error("ocr_id_not_found", ocr_id=ocr_id, screenshot_id=snap.screenshot_id)
        vx = (matched.bbox[0] + matched.bbox[2]) // 2
        vy = (matched.bbox[1] + matched.bbox[3]) // 2
    else:
        if x is None or y is None:
            return None, error("missing_coordinates", do=do)
        vx, vy = int(x), int(y)

    if vx < 0 or vx > vw or vy < 0 or vy > vh:
        return None, error("coord_out_of_bounds", x=vx, y=vy, view_size=[vw, vh])

    if do == "drag":
        if to_x is None or to_y is None:
            return None, error("missing_drag_destination", do=do)
        if to_x < 0 or to_x > vw or to_y < 0 or to_y > vh:
            return None, error("coord_out_of_bounds", x=to_x, y=to_y, view_size=[vw, vh])

    danger_hit = _find_danger_hit(snap, vx, vy, ocr_id)
    if danger_hit is not None:
        mismatch = check_confirm(confirm, danger_hit.text, danger_hit.ref)
        if mismatch:
            return None, error(
                mismatch,
                element=danger_hit.text,
                ref=danger_hit.ref,
                ocr_id=danger_hit.id,
                danger=True,
            )

    sx_check, sy_check = view_to_screen(
        vx,
        vy,
        window_rect=snap.window_rect,
        raw_size=snap.raw_size,
        view_size=snap.view_size,
    )
    offscreen_err = _point_offscreen_verdict(snap, vx, vy, sx_check, sy_check)
    if offscreen_err is not None:
        return None, offscreen_err

    return {
        "do": do,
        "vx": vx,
        "vy": vy,
        "to_x": int(to_x) if to_x is not None else None,
        "to_y": int(to_y) if to_y is not None else None,
        "value": value,
    }, None


def _execute_visual_step(
    snap: ScreenshotSnapshot,
    step: dict[str, Any],
    cur_rect: tuple[int, int, int, int],
) -> tuple[int, int, Verdict | None]:
    do = step["do"]
    if do == "wait":
        time.sleep(step["wait_ms"] / 1000.0)
        return 0, 0, None

    if do == "keys":
        try:
            focused = native.auto.GetFocusedControl()
            if focused is not None:
                role, name = native._role(focused), focused.Name or ""
                if native.is_secret(role, name, bool(focused.IsPassword)):
                    return 0, 0, error("focused_element_is_secret", element="[redacted]")
                if native.is_dangerous(name, role):
                    return 0, 0, error("danger_requires_confirm", element=name, via="keys")
        except Exception:
            pass
        native.auto.SendKeys(step["value"])
        return 0, 0, None

    sx, sy = view_to_screen(
        step["vx"],
        step["vy"],
        window_rect=cur_rect,
        raw_size=snap.raw_size,
        view_size=snap.view_size,
    )
    offscreen_err = _point_offscreen_verdict(snap, step["vx"], step["vy"], sx, sy)
    if offscreen_err is not None:
        return sx, sy, offscreen_err
    if _is_occluded(snap.hwnd, sx, sy):
        return sx, sy, error(
            "target_occluded",
            x=step["vx"],
            y=step["vy"],
            screen=[sx, sy],
            target=snap.target_label,
        )

    if do == "click":
        _mouse_click(sx, sy)
    elif do == "double_click":
        _mouse_double_click(sx, sy)
    elif do == "right_click":
        _mouse_right_click(sx, sy)
    elif do == "scroll_at":
        _mouse_scroll(sx, sy, step.get("value"))
    elif do == "drag":
        tx, ty = view_to_screen(
            int(step["to_x"]),
            int(step["to_y"]),
            window_rect=cur_rect,
            raw_size=snap.raw_size,
            view_size=snap.view_size,
        )
        _mouse_drag(sx, sy, tx, ty)
    elif do == "type_at":
        _mouse_click(sx, sy)
        time.sleep(0.08)
        clipboard.paste_text(step.get("value") or "", replace=False)
    return sx, sy, None


def _save_after_snapshot(
    snap: ScreenshotSnapshot,
    cur_rect: tuple[int, int, int, int],
    before_img: Image.Image,
    after_img: Image.Image,
) -> tuple[float, tuple[int, int, int, int] | None, str, Path]:
    ratio, diff_bbox = compute_visual_diff(before_img, after_img)
    after_id = f"snap_{uuid.uuid4().hex[:10]}"
    shots = _shots_dir()
    after_raw_path = shots / f"{after_id}_raw.png"
    after_view_path = shots / f"{after_id}_view.png"
    after_img.save(after_raw_path, format="PNG")
    if snap.view_size != snap.raw_size:
        after_view = after_img.resize(snap.view_size, Image.Resampling.LANCZOS)
    else:
        after_view = after_img
    after_view.save(after_view_path, format="PNG")
    _store_snapshot(
        ScreenshotSnapshot(
            screenshot_id=after_id,
            hwnd=snap.hwnd,
            target_label=snap.target_label,
            process=snap.process,
            window_rect=cur_rect,
            raw_size=after_img.size,
            view_size=after_view.size,
            raw_path=str(after_raw_path),
            view_path=str(after_view_path),
            ocr_items=[],
        )
    )
    return ratio, diff_bbox, after_id, after_view_path


def act(
    screenshot_id: str,
    do: str,
    *,
    x: int | None = None,
    y: int | None = None,
    ocr_id: int | None = None,
    to_x: int | None = None,
    to_y: int | None = None,
    value: str | None = None,
    confirm: str | None = None,
    restore_context: bool = True,
    idle_grace_ms: int = 1500,
    max_idle_wait_ms: int = 60000,
) -> Verdict:
    """Execute a snapshot-bound visual action with user-idle yield and context restoration."""
    snap, cur_rect, problem = _validate_snapshot_ready(screenshot_id)
    if problem is not None or snap is None or cur_rect is None:
        return problem  # type: ignore[return-value]

    prepared, prep_err = _prepare_visual_step(
        snap,
        do,
        x=x,
        y=y,
        ocr_id=ocr_id,
        to_x=to_x,
        to_y=to_y,
        value=value,
        confirm=confirm,
        allowed_actions=_POINTER_ACTIONS,
    )
    if prep_err is not None or prepared is None:
        return prep_err  # type: ignore[return-value]

    sx0, sy0 = view_to_screen(
        prepared["vx"],
        prepared["vy"],
        window_rect=cur_rect,
        raw_size=snap.raw_size,
        view_size=snap.view_size,
    )
    if do == "click" and not _is_occluded(snap.hwnd, sx0, sy0):
        bg_ok, bg_err, bg_meta = native.try_background_uia_click(
            snap.hwnd,
            sx0,
            sy0,
            confirm=confirm,
            before_hook=lambda: _grab_window(snap.hwnd, cur_rect, prefer_background=True),
        )
        if bg_err is not None:
            return bg_err
        if bg_ok:
            time.sleep(0.15)
            before_bg = bg_meta.get("before")
            if before_bg is None:
                before_bg = _grab_window(snap.hwnd, cur_rect, prefer_background=True)
            after_bg = _grab_window(snap.hwnd, cur_rect, prefer_background=True)
            ratio, diff_bbox, after_id, after_view_path = _save_after_snapshot(
                snap, cur_rect, before_bg, after_bg
            )
            return verified(
                via="bg_uia_invoke",
                do=do,
                x=prepared["vx"],
                y=prepared["vy"],
                screen=[sx0, sy0],
                changed_ratio=round(ratio, 5),
                diff_bbox=list(diff_bbox) if diff_bbox else None,
                after_screenshot_id=after_id,
                after_path=str(after_view_path),
                restored_context=False,
                user_idle_ms=0,
                background_pattern=bg_meta.get("pattern"),
            )

    ok_idle, idle_ms = _wait_user_idle(idle_grace_ms, max_idle_wait_ms)
    if not ok_idle:
        return error(
            "user_busy",
            idle_ms=idle_ms,
            idle_grace_ms=idle_grace_ms,
            detail="检测到用户正在操作键鼠，已自动礼让中止",
        )

    user_ctx = _capture_user_context()
    restored = False
    try:
        _bring_foreground(snap.hwnd)
        time.sleep(0.06)
        sx0, sy0 = view_to_screen(
            prepared["vx"],
            prepared["vy"],
            window_rect=cur_rect,
            raw_size=snap.raw_size,
            view_size=snap.view_size,
        )
        if _is_occluded(snap.hwnd, sx0, sy0):
            return error(
                "target_occluded",
                x=prepared["vx"],
                y=prepared["vy"],
                screen=[sx0, sy0],
                target=snap.target_label,
            )

        before_img = _grab_window(snap.hwnd, cur_rect)
        try:
            sx, sy, exec_err = _execute_visual_step(snap, prepared, cur_rect)
            if exec_err is not None:
                return exec_err
        except ValueError as exc:
            return error("invalid_scroll_spec", detail=str(exc))
        except Exception as exc:
            return error("action_failed", do=do, detail=f"{type(exc).__name__}: {exc}")

        time.sleep(0.25)
        after_img = _grab_window(snap.hwnd, cur_rect)
    finally:
        if restore_context:
            restored = _restore_user_context(user_ctx, snap.hwnd)

    ratio, diff_bbox, after_id, after_view_path = _save_after_snapshot(
        snap, cur_rect, before_img, after_img
    )
    payload: dict[str, Any] = {
        "do": do,
        "x": prepared["vx"],
        "y": prepared["vy"],
        "screen": [sx, sy],
        "changed_ratio": round(ratio, 5),
        "diff_bbox": list(diff_bbox) if diff_bbox else None,
        "after_screenshot_id": after_id,
        "after_path": str(after_view_path),
        "restored_context": restored,
        "user_idle_ms": idle_ms,
    }
    if ratio >= _VISUAL_DIFF_THRESHOLD:
        return verified(via="visual_diff", **payload)
    return unverified("no_visual_change", **payload)


def act_batch(
    screenshot_id: str,
    steps: list[dict[str, Any]],
    *,
    restore_context: bool = True,
    idle_grace_ms: int = 1500,
    max_idle_wait_ms: int = 60000,
) -> Verdict:
    """Execute multiple visual steps inside one brief foreground borrow, then restore context."""
    if not isinstance(steps, list) or not steps:
        return error("invalid_batch", detail="steps must be a non-empty list")

    snap, cur_rect, problem = _validate_snapshot_ready(screenshot_id)
    if problem is not None or snap is None or cur_rect is None:
        return problem  # type: ignore[return-value]

    prepared_steps: list[tuple[dict[str, Any], int]] = []
    for idx, raw_step in enumerate(steps):
        if not isinstance(raw_step, dict) or not raw_step.get("do"):
            return error("invalid_batch_step", stopped_at_step=idx)
        prep, prep_err = _prepare_visual_step(
            snap,
            str(raw_step["do"]),
            x=raw_step.get("x"),
            y=raw_step.get("y"),
            ocr_id=raw_step.get("ocr_id"),
            to_x=raw_step.get("to_x"),
            to_y=raw_step.get("to_y"),
            value=raw_step.get("value"),
            confirm=raw_step.get("confirm"),
            allowed_actions=_BATCH_ACTIONS,
        )
        if prep_err is not None or prep is None:
            return error(
                prep_err.reason if prep_err and prep_err.reason else "invalid_batch_step",
                stopped_at_step=idx,
                **(prep_err.observed if prep_err else {}),
            )
        delay_ms = max(0, min(int(raw_step.get("delay_ms", 120)), 2000))
        prepared_steps.append((prep, delay_ms))

    ok_idle, idle_ms = _wait_user_idle(idle_grace_ms, max_idle_wait_ms)
    if not ok_idle:
        return error(
            "user_busy",
            idle_ms=idle_ms,
            idle_grace_ms=idle_grace_ms,
            detail="检测到用户正在操作键鼠，已自动礼让中止",
        )

    user_ctx = _capture_user_context()
    restored = False
    completed: list[dict[str, Any]] = []
    before_img: Image.Image | None = None
    after_img: Image.Image | None = None
    step_failure: Verdict | None = None

    try:
        _bring_foreground(snap.hwnd)
        time.sleep(0.06)
        before_img = _grab_window(snap.hwnd, cur_rect)

        for idx, (prep, delay_ms) in enumerate(prepared_steps):
            now_rect = native._window_rect(snap.hwnd)
            if now_rect is None or any(
                abs(a - b) > _DRIFT_TOLERANCE_PX for a, b in zip(now_rect, snap.window_rect)
            ):
                step_failure = error(
                    "window_moved_or_resized",
                    stopped_at_step=idx,
                    completed_steps=len(completed),
                    completed=completed,
                )
                break
            try:
                sx, sy, exec_err = _execute_visual_step(snap, prep, now_rect)
                if exec_err is not None:
                    step_failure = error(
                        exec_err.reason or "step_failed",
                        stopped_at_step=idx,
                        completed_steps=len(completed),
                        completed=completed,
                        **exec_err.observed,
                    )
                    break
            except ValueError as exc:
                step_failure = error(
                    "invalid_scroll_spec",
                    stopped_at_step=idx,
                    completed_steps=len(completed),
                    detail=str(exc),
                )
                break
            except Exception as exc:
                step_failure = error(
                    "action_failed",
                    do=prep["do"],
                    stopped_at_step=idx,
                    completed_steps=len(completed),
                    detail=f"{type(exc).__name__}: {exc}",
                )
                break

            completed.append(
                {
                    "step": idx,
                    "do": prep["do"],
                    "x": prep["vx"],
                    "y": prep["vy"],
                    "screen": [sx, sy],
                }
            )
            if idx < len(prepared_steps) - 1 and delay_ms > 0:
                time.sleep(delay_ms / 1000.0)

        if step_failure is None:
            time.sleep(0.25)
            after_img = _grab_window(snap.hwnd, cur_rect)
    finally:
        if restore_context:
            restored = _restore_user_context(user_ctx, snap.hwnd)

    if step_failure is not None:
        step_failure.observed["restored_context"] = restored
        return step_failure

    assert before_img is not None and after_img is not None
    ratio, diff_bbox, after_id, after_view_path = _save_after_snapshot(
        snap, cur_rect, before_img, after_img
    )
    payload: dict[str, Any] = {
        "completed_steps": len(completed),
        "steps": completed,
        "changed_ratio": round(ratio, 5),
        "diff_bbox": list(diff_bbox) if diff_bbox else None,
        "after_screenshot_id": after_id,
        "after_path": str(after_view_path),
        "restored_context": restored,
        "user_idle_ms": idle_ms,
    }
    if ratio >= _VISUAL_DIFF_THRESHOLD:
        return verified(via="visual_diff", **payload)
    return unverified("no_visual_change", **payload)
