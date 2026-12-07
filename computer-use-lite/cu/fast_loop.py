"""V3 local System-1 cerebellum engine: BMP ROI WinRT OCR, adaptive settle, and recipe caching."""

from __future__ import annotations

import json
import re
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops

from . import clipboard
from . import ocr as ocr_mod
from . import vision
from .backends import native
from .gate import check_confirm, is_denied_process, normalize
from .model import Verdict, error, verified

_ALLOWED_ACTIONS = frozenset(
    {
        "click_text",
        "double_click_text",
        "right_click_text",
        "click_relative",
        "wait_text",
        "type_text",
        "keys",
        "scroll",
        "wait",
    }
)
_MATCH_MODES = frozenset({"contains", "exact", "regex"})
_ANCHOR_EDGES = frozenset({"center", "left", "right", "top", "bottom"})
_BUTTONS = frozenset({"left", "double", "right"})


class _RecipeCache:
    """Thread-safe JSON-backed cache of normalized ROI bboxes per (process, step_key)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._mem: dict[str, list[float]] | None = None

    @staticmethod
    def _path() -> Path:
        d = Path(tempfile.gettempdir()) / "computer-use-lite"
        d.mkdir(parents=True, exist_ok=True)
        return d / "fast_recipes.json"

    def _load_locked(self) -> dict[str, list[float]]:
        if self._mem is not None:
            return self._mem
        path = self._path()
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    self._mem = {
                        str(k): [float(x) for x in v]
                        for k, v in data.items()
                        if isinstance(v, list) and len(v) == 4
                    }
                    return self._mem
            except Exception:
                pass
        self._mem = {}
        return self._mem

    def _flush_locked(self) -> None:
        if self._mem is None:
            return
        try:
            self._path().write_text(
                json.dumps(self._mem, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    @staticmethod
    def _make_key(process: str, recipe_key: str) -> str:
        return f"{(process or '').strip().casefold()}::{recipe_key}"

    def get(self, process: str, recipe_key: str) -> tuple[float, float, float, float] | None:
        key = self._make_key(process, recipe_key)
        with self._lock:
            val = self._load_locked().get(key)
            if val is None or len(val) != 4:
                return None
            return (float(val[0]), float(val[1]), float(val[2]), float(val[3]))

    def put(
        self,
        process: str,
        recipe_key: str,
        bbox: tuple[int, int, int, int],
        raw_w: int,
        raw_h: int,
    ) -> None:
        if raw_w <= 0 or raw_h <= 0:
            return
        norm = [
            round(max(0.0, min(1.0, bbox[0] / raw_w)), 5),
            round(max(0.0, min(1.0, bbox[1] / raw_h)), 5),
            round(max(0.0, min(1.0, bbox[2] / raw_w)), 5),
            round(max(0.0, min(1.0, bbox[3] / raw_h)), 5),
        ]
        key = self._make_key(process, recipe_key)
        with self._lock:
            store = self._load_locked()
            store[key] = norm
            self._flush_locked()

    def clear(self) -> None:
        with self._lock:
            self._mem = {}
            try:
                self._path().unlink(missing_ok=True)
            except Exception:
                pass


_RECIPE_CACHE = _RecipeCache()


def clear_recipe_cache() -> None:
    """Clear both in-memory and disk recipe ROI caches."""
    _RECIPE_CACHE.clear()


def _cached_roi_box(
    norm_bbox: tuple[float, float, float, float],
    raw_w: int,
    raw_h: int,
    pad_x: int = 180,
    pad_y: int = 120,
) -> tuple[int, int, int, int]:
    """Expand a cached normalized bbox into a padded raw ROI with minimum 360x220 coverage."""
    x0 = int(round(norm_bbox[0] * raw_w)) - pad_x
    y0 = int(round(norm_bbox[1] * raw_h)) - pad_y
    x1 = int(round(norm_bbox[2] * raw_w)) + pad_x
    y1 = int(round(norm_bbox[3] * raw_h)) + pad_y

    min_w, min_h = 360, 220
    if (x1 - x0) < min_w:
        cx = (x0 + x1) // 2
        x0 = cx - min_w // 2
        x1 = x0 + min_w
    if (y1 - y0) < min_h:
        cy = (y0 + y1) // 2
        y0 = cy - min_h // 2
        y1 = y0 + min_h

    x0 = max(0, min(x0, max(0, raw_w - 1)))
    y0 = max(0, min(y0, max(0, raw_h - 1)))
    x1 = max(x0 + 1, min(x1, raw_w))
    y1 = max(y0 + 1, min(y1, raw_h))
    return (x0, y0, x1, y1)


def _resolve_roi(
    roi_spec: Any,
    raw_w: int,
    raw_h: int,
    last_pos: tuple[int, int] | None = None,
    near_last: int | None = None,
) -> tuple[int, int, int, int] | None:
    """Resolve explicit [x0, y0, x1, y1] (normalized 0..1 or raw px) or near_last radius."""
    if isinstance(roi_spec, (list, tuple)) and len(roi_spec) == 4:
        vals = [float(v) for v in roi_spec]
        if all(0.0 <= v <= 1.0 for v in vals) and vals[2] > vals[0] and vals[3] > vals[1]:
            rx0 = int(round(vals[0] * raw_w))
            ry0 = int(round(vals[1] * raw_h))
            rx1 = int(round(vals[2] * raw_w))
            ry1 = int(round(vals[3] * raw_h))
        else:
            rx0, ry0, rx1, ry1 = (int(round(v)) for v in vals)
        rx0 = max(0, min(rx0, max(0, raw_w - 1)))
        ry0 = max(0, min(ry0, max(0, raw_h - 1)))
        rx1 = max(rx0 + 1, min(rx1, raw_w))
        ry1 = max(ry0 + 1, min(ry1, raw_h))
        return (rx0, ry0, rx1, ry1)

    if near_last is not None and int(near_last) > 0 and last_pos is not None:
        r = int(near_last)
        lx, ly = last_pos
        rx0 = max(0, lx - r)
        ry0 = max(0, ly - r)
        rx1 = min(raw_w, max(rx0 + 1, lx + r))
        ry1 = min(raw_h, max(ry0 + 1, ly + r))
        return (rx0, ry0, rx1, ry1)

    return None


def _match_spans(
    spans: list[ocr_mod.OcrSpan],
    match: str | list[str],
    mode: str = "contains",
) -> list[ocr_mod.OcrSpan]:
    """Match OCR spans by exact, substring, or regex against one or more aliases."""
    needles = [match] if isinstance(match, str) else [str(m) for m in match if str(m)]
    if not needles:
        return []

    hits: list[ocr_mod.OcrSpan] = []
    for span in spans:
        text = span.text
        if mode == "regex":
            matched = any(re.search(n, text, re.IGNORECASE) is not None for n in needles)
        else:
            norm_text = normalize(text)
            if mode == "exact":
                matched = any(normalize(n) == norm_text for n in needles)
            else:
                matched = any(normalize(n) in norm_text for n in needles)
        if matched:
            hits.append(span)

    hits.sort(key=lambda s: (s.bbox[1] // 6, s.bbox[0], s.id))
    return hits


def _pick_occurrence(hits: list[ocr_mod.OcrSpan], occurrence: int) -> ocr_mod.OcrSpan | None:
    if not hits:
        return None
    if occurrence < 0:
        idx = len(hits) + occurrence
    else:
        idx = occurrence
    if 0 <= idx < len(hits):
        return hits[idx]
    return None


def _fast_diff_ratio(img_a: Image.Image, img_b: Image.Image) -> float:
    """Downscaled ~1-2ms grayscale diff ratio used for adaptive settling."""
    max_w = 320
    if img_a.width > max_w:
        nh = max(1, int(round(img_a.height * (max_w / img_a.width))))
        a = img_a.resize((max_w, nh), Image.Resampling.BILINEAR).convert("L")
    else:
        a = img_a.convert("L")
    b = img_b.resize(a.size, Image.Resampling.BILINEAR).convert("L")
    diff = ImageChops.difference(a, b)
    mask = diff.point(lambda p: 255 if p > 12 else 0)
    changed = mask.histogram()[255]
    return changed / max(1, mask.width * mask.height)


def _wait_visual_settle(
    hwnd: int,
    rect: tuple[int, int, int, int],
    before_img: Image.Image,
    *,
    prefer_background: bool = False,
    settle_max_ms: int = 450,
    poll_ms: int = 25,
    change_thresh: float = 0.0004,
    stable_thresh: float = 0.0003,
) -> tuple[Image.Image, float, int]:
    """Poll briefly until pixels change and stabilize across 2 frames or cap is reached."""
    t0 = time.perf_counter()
    if settle_max_ms <= 0:
        cur = vision._grab_window(hwnd, rect, prefer_background=prefer_background)
        return cur, _fast_diff_ratio(before_img, cur), 0

    deadline = t0 + (settle_max_ms / 1000.0)
    time.sleep(min(poll_ms, settle_max_ms) / 1000.0)

    prev = before_img
    latest = before_img
    best_diff = 0.0
    seen_change = False
    stable_count = 0

    while True:
        cur = vision._grab_window(hwnd, rect, prefer_background=prefer_background)
        latest = cur
        diff_before = _fast_diff_ratio(before_img, cur)
        diff_prev = _fast_diff_ratio(prev, cur)
        if diff_before > best_diff:
            best_diff = diff_before
        if diff_before >= change_thresh:
            seen_change = True

        if seen_change and diff_prev < stable_thresh:
            stable_count += 1
            if stable_count >= 2:
                break
        elif seen_change:
            stable_count = 0

        if time.perf_counter() >= deadline:
            break
        prev = cur
        remaining = deadline - time.perf_counter()
        if remaining > 0:
            time.sleep(min(poll_ms / 1000.0, remaining))

    elapsed_ms = int(round((time.perf_counter() - t0) * 1000))
    return latest, best_diff, elapsed_ms


def _raw_to_screen(
    rx: int,
    ry: int,
    window_rect: tuple[int, int, int, int],
    raw_size: tuple[int, int],
) -> tuple[int, int]:
    """Map raw window image coordinates to physical screen coordinates."""
    return vision.view_to_screen(
        rx,
        ry,
        window_rect=window_rect,
        raw_size=raw_size,
        view_size=raw_size,
    )


def _check_point_bounds(
    rx: int,
    ry: int,
    sx: int,
    sy: int,
    target_label: str,
) -> Verdict | None:
    vleft, vtop, vright, vbottom = vision._virtual_screen_rect()
    if sx < vleft or sx >= vright or sy < vtop or sy >= vbottom:
        return error(
            "target_offscreen",
            x=rx,
            y=ry,
            screen=[sx, sy],
            virtual_screen=[vleft, vtop, vright, vbottom],
            target=target_label,
            detail="目标落点位于屏幕可见边界之外，请先将窗口移回屏幕内",
        )
    return None


def _check_danger_at(
    spans: list[ocr_mod.OcrSpan],
    rx: int,
    ry: int,
    matched_span: ocr_mod.OcrSpan | None,
    confirm: str | None,
) -> Verdict | None:
    candidates: list[ocr_mod.OcrSpan] = []
    if matched_span is not None and matched_span.danger:
        candidates.append(matched_span)
    pad = vision._DANGER_HIT_PAD
    for span in spans:
        if not span.danger or span is matched_span:
            continue
        x0, y0, x1, y1 = span.bbox
        if (x0 - pad) <= rx <= (x1 + pad) and (y0 - pad) <= ry <= (y1 + pad):
            candidates.append(span)

    for danger_span in candidates:
        mismatch = check_confirm(confirm, danger_span.text, danger_span.ref)
        if mismatch:
            return error(
                mismatch,
                element=danger_span.text,
                ref=danger_span.ref,
                danger=True,
                x=rx,
                y=ry,
            )
    return None


def _save_diag_snapshot(
    hwnd: int,
    target_label: str,
    process: str,
    rect: tuple[int, int, int, int],
    frame: Image.Image,
    max_width: int = 1280,
) -> tuple[str, str]:
    """Save raw + view PNGs (low-CPU zlib level 1) after context restore."""
    snap_id = f"snap_{uuid.uuid4().hex[:10]}"
    shots = vision._shots_dir()
    raw_path = shots / f"{snap_id}_raw.png"
    view_path = shots / f"{snap_id}_view.png"
    frame.save(raw_path, format="PNG", compress_level=1)
    if max_width > 0 and frame.width > max_width:
        nh = max(1, round(frame.height * (max_width / frame.width)))
        view_img = frame.resize((max_width, nh), Image.Resampling.BILINEAR)
    else:
        view_img = frame
    view_img.save(view_path, format="PNG", compress_level=1)
    vision._store_snapshot(
        vision.ScreenshotSnapshot(
            screenshot_id=snap_id,
            hwnd=hwnd,
            target_label=target_label,
            process=process,
            window_rect=rect,
            raw_size=frame.size,
            view_size=view_img.size,
            raw_path=str(raw_path),
            view_path=str(view_path),
            ocr_items=[],
        )
    )
    return snap_id, str(view_path)


def _step_recipe_key(step: dict[str, Any], do: str, match: str | list[str]) -> str:
    custom = step.get("recipe_key")
    if custom:
        return str(custom)
    mode = str(step.get("match_mode", "contains"))
    needles = [match] if isinstance(match, str) else [str(m) for m in match]
    joined = "|".join(needles[:3])
    return f"{do}:{mode}:{joined}"


def _locate_match(
    hwnd: int,
    rect: tuple[int, int, int, int],
    process: str,
    cur_frame: Image.Image,
    *,
    match: str | list[str],
    mode: str,
    occurrence: int,
    recipe_key: str,
    roi_spec: Any,
    near_last: int | None,
    last_pos: tuple[int, int] | None,
    timeout_ms: int,
    use_cache: bool,
    prefer_background: bool,
) -> tuple[
    ocr_mod.OcrSpan | None,
    list[ocr_mod.OcrSpan],
    Image.Image,
    int,
    int,
    bool,
    str,
]:
    """Find matching OCR span on current or polled frames, using cached ROI first."""
    deadline = time.perf_counter() + max(0, timeout_ms) / 1000.0
    ocr_calls = 0
    ocr_ms_total = 0
    last_err = ""
    frame = cur_frame
    explicit_roi = _resolve_roi(
        roi_spec, frame.width, frame.height, last_pos=last_pos, near_last=near_last
    )
    can_try_cache = use_cache and explicit_roi is None

    attempt = 0
    while True:
        if attempt > 0:
            frame = vision._grab_window(hwnd, rect, prefer_background=prefer_background)
            explicit_roi = _resolve_roi(
                roi_spec, frame.width, frame.height, last_pos=last_pos, near_last=near_last
            )

        if can_try_cache:
            norm_box = _RECIPE_CACHE.get(process, recipe_key)
            if norm_box is not None:
                c_roi = _cached_roi_box(norm_box, frame.width, frame.height)
                spans_c, ms_c, err_c = ocr_mod.recognize_pil(frame, roi=c_roi, max_dim=960)
                ocr_calls += 1
                ocr_ms_total += ms_c
                if err_c:
                    last_err = err_c
                hits_c = _match_spans(spans_c, match, mode=mode)
                picked_c = _pick_occurrence(hits_c, occurrence)
                if picked_c is not None:
                    _RECIPE_CACHE.put(process, recipe_key, picked_c.bbox, frame.width, frame.height)
                    return picked_c, spans_c, frame, ocr_calls, ocr_ms_total, True, ""

        spans_f, ms_f, err_f = ocr_mod.recognize_pil(
            frame,
            roi=explicit_roi,
            max_dim=960 if explicit_roi is not None else 1280,
        )
        ocr_calls += 1
        ocr_ms_total += ms_f
        if err_f:
            last_err = err_f
        hits_f = _match_spans(spans_f, match, mode=mode)
        picked_f = _pick_occurrence(hits_f, occurrence)
        if picked_f is not None:
            if use_cache:
                _RECIPE_CACHE.put(process, recipe_key, picked_f.bbox, frame.width, frame.height)
            return picked_f, spans_f, frame, ocr_calls, ocr_ms_total, False, ""

        if time.perf_counter() >= deadline:
            return None, spans_f, frame, ocr_calls, ocr_ms_total, False, last_err

        attempt += 1
        remaining = deadline - time.perf_counter()
        if remaining > 0:
            time.sleep(min(0.04, remaining))


def _validate_steps_upfront(steps: Any) -> Verdict | None:
    if not isinstance(steps, list) or not steps:
        return error("invalid_fast_plan", detail="steps must be a non-empty list")

    for idx, step in enumerate(steps):
        if not isinstance(step, dict) or not step.get("do"):
            return error("invalid_fast_step", stopped_at_step=idx)
        do = str(step["do"])
        if do not in _ALLOWED_ACTIONS:
            return error("unknown_action", do=do, stopped_at_step=idx)
        mode = str(step.get("match_mode", "contains"))
        if mode not in _MATCH_MODES:
            return error("invalid_match_mode", match_mode=mode, stopped_at_step=idx)

        if do in ("click_text", "double_click_text", "right_click_text", "wait_text"):
            m = step.get("match")
            if not m or (isinstance(m, list) and not any(str(x) for x in m)):
                return error("missing_match", do=do, stopped_at_step=idx)
        elif do == "click_relative":
            a = step.get("anchor_text")
            if not a or (isinstance(a, list) and not any(str(x) for x in a)):
                return error("missing_anchor_text", do=do, stopped_at_step=idx)
            edge = str(step.get("anchor_edge", "center"))
            if edge not in _ANCHOR_EDGES:
                return error("invalid_anchor_edge", anchor_edge=edge, stopped_at_step=idx)
            btn = str(step.get("button", "left"))
            if btn not in _BUTTONS:
                return error("invalid_button", button=btn, stopped_at_step=idx)
        elif do == "type_text":
            if step.get("value") is None:
                return error("missing_value", do=do, stopped_at_step=idx)
        elif do == "keys":
            if not step.get("value"):
                return error("missing_keys_value", do=do, stopped_at_step=idx)
        elif do == "scroll":
            if native._parse_scroll_spec(step.get("value")) is None:
                return error("invalid_scroll_spec", value=step.get("value"), stopped_at_step=idx)
        elif do == "wait":
            try:
                int(step.get("ms", step.get("value", 200)))
            except (TypeError, ValueError):
                return error(
                    "invalid_wait_ms",
                    value=step.get("ms", step.get("value")),
                    stopped_at_step=idx,
                )
    return None


def _dispatch_mouse(button: str, sx: int, sy: int) -> None:
    if button == "double":
        vision._mouse_double_click(sx, sy)
    elif button == "right":
        vision._mouse_right_click(sx, sy)
    else:
        vision._mouse_click(sx, sy)


def _check_focused_uia_guard(confirm: str | None = None) -> Verdict | None:
    try:
        focused = native.auto.GetFocusedControl()
        if focused is not None:
            role, name = native._role(focused), focused.Name or ""
            if native.is_secret(role, name, bool(focused.IsPassword)):
                return error("focused_element_is_secret", element="[redacted]")
            if native.is_dangerous(name, role):
                mismatch = check_confirm(confirm, name, name)
                if mismatch:
                    return error(mismatch, element=name, via="keys")
    except Exception:
        pass
    return None


def _anchor_point(
    span: ocr_mod.OcrSpan,
    edge: str,
    dx: int,
    dy: int,
    dx_frac: float,
    dy_frac: float,
    raw_w: int,
    raw_h: int,
) -> tuple[int, int]:
    x0, y0, x1, y1 = span.bbox
    cx = (x0 + x1) // 2
    cy = (y0 + y1) // 2
    if edge == "left":
        bx, by = x0, cy
    elif edge == "right":
        bx, by = x1, cy
    elif edge == "top":
        bx, by = cx, y0
    elif edge == "bottom":
        bx, by = cx, y1
    else:
        bx, by = cx, cy
    rx = int(round(bx + dx + dx_frac * raw_w))
    ry = int(round(by + dy + dy_frac * raw_h))
    rx = max(0, min(rx, max(0, raw_w - 1)))
    ry = max(0, min(ry, max(0, raw_h - 1)))
    return rx, ry


def run_plan(
    target: str,
    steps: list[dict[str, Any]],
    *,
    restore_context: bool = True,
    idle_grace_ms: int = 1500,
    max_idle_wait_ms: int = 60000,
    default_timeout_ms: int = 2500,
    recipe_cache: bool = True,
    save_after_snapshot: bool = True,
) -> Verdict:
    """Execute a multi-step declarative plan locally at millisecond latency."""
    prep_err = _validate_steps_upfront(steps)
    if prep_err is not None:
        return prep_err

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
    base_rect = native._window_rect(hwnd)
    if (
        base_rect is None
        or (base_rect[2] - base_rect[0]) < native.MIN_DIM
        or (base_rect[3] - base_rect[1]) < native.MIN_DIM
    ):
        return error("window_degenerate", target=found.label)

    needs_interaction = any(str(s["do"]) not in ("wait_text", "wait") for s in steps)
    idle_wait_ms = 0
    user_ctx: dict[str, Any] = {}
    if needs_interaction:
        t_idle = time.perf_counter()
        ok_idle, idle_ms = vision._wait_user_idle(idle_grace_ms, max_idle_wait_ms)
        idle_wait_ms = int(round((time.perf_counter() - t_idle) * 1000))
        if not ok_idle:
            return error(
                "user_busy",
                idle_ms=idle_ms,
                idle_grace_ms=idle_grace_ms,
                idle_wait_ms=idle_wait_ms,
                detail="检测到用户正在操作键鼠，已自动礼让中止",
            )
        user_ctx = vision._capture_user_context()

    t_exec = time.perf_counter()
    t_borrow = time.perf_counter()
    borrow_ms = 0.0
    restored = False
    completed: list[dict[str, Any]] = []
    ocr_total_ms = 0
    ocr_calls_total = 0
    cache_hits = 0
    last_pos: tuple[int, int] | None = None
    cur_frame: Image.Image | None = None
    cur_rect = base_rect
    failure_verdict: Verdict | None = None

    try:
        if needs_interaction:
            vision._bring_foreground(hwnd)
            time.sleep(0.05)

        cur_frame = vision._grab_window(
            hwnd, base_rect, prefer_background=not needs_interaction
        )

        for idx, step in enumerate(steps):
            t_step = time.perf_counter()
            do = str(step["do"])
            timeout_ms = int(step.get("timeout_ms", default_timeout_ms))
            settle_max_ms = int(step.get("settle_max_ms", 450))
            expect_change = bool(step.get("expect_change", True))
            mode = str(step.get("match_mode", "contains"))
            occurrence = int(step.get("occurrence", 0))
            roi_spec = step.get("roi")
            near_last = step.get("near_last")
            confirm = step.get("confirm")

            if needs_interaction:
                now_rect = native._window_rect(hwnd)
                if now_rect is None or any(
                    abs(a - b) > vision._DRIFT_TOLERANCE_PX for a, b in zip(now_rect, base_rect)
                ):
                    failure_verdict = error(
                        "window_moved_or_resized",
                        target=found.label,
                        stopped_at_step=idx,
                        completed_steps=len(completed),
                        completed=completed,
                        was=list(base_rect),
                        now=list(now_rect) if now_rect else None,
                    )
                    break
                cur_rect = now_rect

            step_ocr_ms = 0
            step_settle_ms = 0
            step_cache_hit = False
            matched_text = ""
            raw_pos: list[int] | None = None
            screen_pos: list[int] | None = None
            changed_ratio = 0.0

            if do == "wait":
                ms = max(0, min(int(step.get("ms", step.get("value", 200))), 5000))
                time.sleep(ms / 1000.0)
                cur_frame = vision._grab_window(
                    hwnd, cur_rect, prefer_background=not needs_interaction
                )

            elif do == "wait_text":
                match = step["match"]
                absent = bool(step.get("absent", False))
                rkey = _step_recipe_key(step, do, match)
                if absent:
                    deadline = time.perf_counter() + max(0, timeout_ms) / 1000.0
                    explicit_roi = _resolve_roi(
                        roi_spec, cur_frame.width, cur_frame.height,
                        last_pos=last_pos, near_last=near_last,
                    )
                    disappeared = False
                    attempt = 0
                    while True:
                        if attempt > 0:
                            cur_frame = vision._grab_window(
                                hwnd, cur_rect, prefer_background=not needs_interaction
                            )
                        spans, oms, _ = ocr_mod.recognize_pil(
                            cur_frame,
                            roi=explicit_roi,
                            max_dim=960 if explicit_roi is not None else 1280,
                        )
                        ocr_calls_total += 1
                        ocr_total_ms += oms
                        step_ocr_ms += oms
                        hits = _match_spans(spans, match, mode=mode)
                        if not hits:
                            disappeared = True
                            break
                        if time.perf_counter() >= deadline:
                            break
                        attempt += 1
                        rem = deadline - time.perf_counter()
                        if rem > 0:
                            time.sleep(min(0.04, rem))
                    if not disappeared:
                        failure_verdict = error(
                            "wait_text_timeout",
                            do=do,
                            match=match,
                            absent=True,
                            stopped_at_step=idx,
                            completed_steps=len(completed),
                            completed=completed,
                        )
                        break
                    matched_text = f"absent:{match}"
                else:
                    picked, _, cur_frame, calls, oms, chit, err_msg = _locate_match(
                        hwnd, cur_rect, found.detail, cur_frame,
                        match=match, mode=mode, occurrence=occurrence, recipe_key=rkey,
                        roi_spec=roi_spec, near_last=near_last, last_pos=last_pos,
                        timeout_ms=timeout_ms, use_cache=recipe_cache,
                        prefer_background=not needs_interaction,
                    )
                    ocr_calls_total += calls
                    ocr_total_ms += oms
                    step_ocr_ms += oms
                    step_cache_hit = chit
                    if chit:
                        cache_hits += 1
                    if picked is None:
                        failure_verdict = error(
                            "wait_text_timeout",
                            do=do,
                            match=match,
                            ocr_error=err_msg or None,
                            stopped_at_step=idx,
                            completed_steps=len(completed),
                            completed=completed,
                        )
                        break
                    matched_text = picked.text
                    raw_pos = [
                        (picked.bbox[0] + picked.bbox[2]) // 2,
                        (picked.bbox[1] + picked.bbox[3]) // 2,
                    ]

            elif do in ("click_text", "double_click_text", "right_click_text"):
                match = step["match"]
                rkey = _step_recipe_key(step, do, match)
                picked, spans, cur_frame, calls, oms, chit, err_msg = _locate_match(
                    hwnd, cur_rect, found.detail, cur_frame,
                    match=match, mode=mode, occurrence=occurrence, recipe_key=rkey,
                    roi_spec=roi_spec, near_last=near_last, last_pos=last_pos,
                    timeout_ms=timeout_ms, use_cache=recipe_cache,
                    prefer_background=not needs_interaction,
                )
                ocr_calls_total += calls
                ocr_total_ms += oms
                step_ocr_ms += oms
                step_cache_hit = chit
                if chit:
                    cache_hits += 1
                if picked is None:
                    failure_verdict = error(
                        "text_not_found",
                        do=do,
                        match=match,
                        ocr_error=err_msg or None,
                        stopped_at_step=idx,
                        completed_steps=len(completed),
                        completed=completed,
                    )
                    break

                rx = (picked.bbox[0] + picked.bbox[2]) // 2
                ry = (picked.bbox[1] + picked.bbox[3]) // 2
                danger_err = _check_danger_at(spans, rx, ry, picked, confirm)
                if danger_err is not None:
                    failure_verdict = error(
                        danger_err.reason or "danger_requires_confirm",
                        stopped_at_step=idx,
                        completed_steps=len(completed),
                        completed=completed,
                        **danger_err.observed,
                    )
                    break

                sx, sy = _raw_to_screen(rx, ry, cur_rect, cur_frame.size)
                bounds_err = _check_point_bounds(rx, ry, sx, sy, found.label)
                if bounds_err is not None:
                    failure_verdict = error(
                        bounds_err.reason or "target_offscreen",
                        stopped_at_step=idx,
                        completed_steps=len(completed),
                        completed=completed,
                        **bounds_err.observed,
                    )
                    break
                if vision._is_occluded(hwnd, sx, sy):
                    failure_verdict = error(
                        "target_occluded",
                        x=rx, y=ry, screen=[sx, sy], target=found.label,
                        stopped_at_step=idx,
                        completed_steps=len(completed),
                        completed=completed,
                    )
                    break

                btn = (
                    "double" if do == "double_click_text"
                    else ("right" if do == "right_click_text" else "left")
                )
                before_click = cur_frame
                if btn == "left":
                    bg_ok, bg_err, _ = native.try_background_uia_click(
                        hwnd, sx, sy, confirm=confirm
                    )
                    if bg_err is not None:
                        failure_verdict = error(
                            bg_err.reason or "danger_requires_confirm",
                            stopped_at_step=idx,
                            completed_steps=len(completed),
                            completed=completed,
                            **bg_err.observed,
                        )
                        break
                    if not bg_ok:
                        _dispatch_mouse(btn, sx, sy)
                else:
                    _dispatch_mouse(btn, sx, sy)
                last_pos = (rx, ry)
                matched_text = picked.text
                raw_pos = [rx, ry]
                screen_pos = [sx, sy]
                if expect_change:
                    cur_frame, changed_ratio, step_settle_ms = _wait_visual_settle(
                        hwnd, cur_rect, before_click, settle_max_ms=settle_max_ms
                    )

            elif do == "click_relative":
                anchor_match = step["anchor_text"]
                rkey = _step_recipe_key(step, do, anchor_match)
                picked, spans, cur_frame, calls, oms, chit, err_msg = _locate_match(
                    hwnd, cur_rect, found.detail, cur_frame,
                    match=anchor_match, mode=mode, occurrence=occurrence, recipe_key=rkey,
                    roi_spec=roi_spec, near_last=near_last, last_pos=last_pos,
                    timeout_ms=timeout_ms, use_cache=recipe_cache,
                    prefer_background=not needs_interaction,
                )
                ocr_calls_total += calls
                ocr_total_ms += oms
                step_ocr_ms += oms
                step_cache_hit = chit
                if chit:
                    cache_hits += 1
                if picked is None:
                    failure_verdict = error(
                        "anchor_not_found",
                        do=do,
                        anchor_text=anchor_match,
                        ocr_error=err_msg or None,
                        stopped_at_step=idx,
                        completed_steps=len(completed),
                        completed=completed,
                    )
                    break

                edge = str(step.get("anchor_edge", "center"))
                dx = int(step.get("dx", 0))
                dy = int(step.get("dy", 0))
                dx_frac = float(step.get("dx_frac", 0.0))
                dy_frac = float(step.get("dy_frac", 0.0))
                rx, ry = _anchor_point(
                    picked, edge, dx, dy, dx_frac, dy_frac, cur_frame.width, cur_frame.height
                )

                danger_err = _check_danger_at(spans, rx, ry, None, confirm)
                if danger_err is not None:
                    failure_verdict = error(
                        danger_err.reason or "danger_requires_confirm",
                        stopped_at_step=idx,
                        completed_steps=len(completed),
                        completed=completed,
                        **danger_err.observed,
                    )
                    break

                sx, sy = _raw_to_screen(rx, ry, cur_rect, cur_frame.size)
                bounds_err = _check_point_bounds(rx, ry, sx, sy, found.label)
                if bounds_err is not None:
                    failure_verdict = error(
                        bounds_err.reason or "target_offscreen",
                        stopped_at_step=idx,
                        completed_steps=len(completed),
                        completed=completed,
                        **bounds_err.observed,
                    )
                    break
                if vision._is_occluded(hwnd, sx, sy):
                    failure_verdict = error(
                        "target_occluded",
                        x=rx, y=ry, screen=[sx, sy], target=found.label,
                        stopped_at_step=idx,
                        completed_steps=len(completed),
                        completed=completed,
                    )
                    break

                btn = str(step.get("button", "left"))
                before_click = cur_frame
                _dispatch_mouse(btn, sx, sy)
                last_pos = (rx, ry)
                matched_text = f"{picked.text} -> ({rx},{ry})"
                raw_pos = [rx, ry]
                screen_pos = [sx, sy]
                if expect_change:
                    cur_frame, changed_ratio, step_settle_ms = _wait_visual_settle(
                        hwnd, cur_rect, before_click, settle_max_ms=settle_max_ms
                    )

            elif do == "type_text":
                focus_match = step.get("match") or step.get("anchor_text")
                before_type = cur_frame
                if focus_match:
                    is_anchor = bool(step.get("anchor_text") and not step.get("match"))
                    rkey = _step_recipe_key(step, do, focus_match)
                    picked, spans, cur_frame, calls, oms, chit, err_msg = _locate_match(
                        hwnd, cur_rect, found.detail, cur_frame,
                        match=focus_match, mode=mode, occurrence=occurrence, recipe_key=rkey,
                        roi_spec=roi_spec, near_last=near_last, last_pos=last_pos,
                        timeout_ms=timeout_ms, use_cache=recipe_cache,
                        prefer_background=not needs_interaction,
                    )
                    ocr_calls_total += calls
                    ocr_total_ms += oms
                    step_ocr_ms += oms
                    step_cache_hit = chit
                    if chit:
                        cache_hits += 1
                    if picked is None:
                        failure_verdict = error(
                            "text_not_found",
                            do=do,
                            match=focus_match,
                            ocr_error=err_msg or None,
                            stopped_at_step=idx,
                            completed_steps=len(completed),
                            completed=completed,
                        )
                        break

                    if is_anchor:
                        rx, ry = _anchor_point(
                            picked,
                            str(step.get("anchor_edge", "center")),
                            int(step.get("dx", 0)),
                            int(step.get("dy", 0)),
                            float(step.get("dx_frac", 0.0)),
                            float(step.get("dy_frac", 0.0)),
                            cur_frame.width,
                            cur_frame.height,
                        )
                    else:
                        rx = (picked.bbox[0] + picked.bbox[2]) // 2
                        ry = (picked.bbox[1] + picked.bbox[3]) // 2

                    danger_err = _check_danger_at(
                        spans, rx, ry, None if is_anchor else picked, confirm
                    )
                    if danger_err is not None:
                        failure_verdict = error(
                            danger_err.reason or "danger_requires_confirm",
                            stopped_at_step=idx,
                            completed_steps=len(completed),
                            completed=completed,
                            **danger_err.observed,
                        )
                        break

                    sx, sy = _raw_to_screen(rx, ry, cur_rect, cur_frame.size)
                    bounds_err = _check_point_bounds(rx, ry, sx, sy, found.label)
                    if bounds_err is not None:
                        failure_verdict = error(
                            bounds_err.reason or "target_offscreen",
                            stopped_at_step=idx,
                            completed_steps=len(completed),
                            completed=completed,
                            **bounds_err.observed,
                        )
                        break
                    if vision._is_occluded(hwnd, sx, sy):
                        failure_verdict = error(
                            "target_occluded",
                            x=rx, y=ry, screen=[sx, sy], target=found.label,
                            stopped_at_step=idx,
                            completed_steps=len(completed),
                            completed=completed,
                        )
                        break

                    vision._mouse_click(sx, sy)
                    time.sleep(0.05)
                    last_pos = (rx, ry)
                    matched_text = picked.text
                    raw_pos = [rx, ry]
                    screen_pos = [sx, sy]

                uia_err = _check_focused_uia_guard(confirm)
                if uia_err is not None:
                    failure_verdict = error(
                        uia_err.reason or "danger_requires_confirm",
                        stopped_at_step=idx,
                        completed_steps=len(completed),
                        completed=completed,
                        **uia_err.observed,
                    )
                    break

                clipboard.paste_text(str(step["value"]), replace=bool(step.get("replace", False)))
                if expect_change:
                    cur_frame, changed_ratio, step_settle_ms = _wait_visual_settle(
                        hwnd, cur_rect, before_type, settle_max_ms=settle_max_ms
                    )

            elif do == "keys":
                if step.get("danger"):
                    mismatch = check_confirm(confirm, str(step["value"]), str(step["value"]))
                    if mismatch:
                        failure_verdict = error(
                            mismatch,
                            element=str(step["value"]),
                            via="keys",
                            danger=True,
                            stopped_at_step=idx,
                            completed_steps=len(completed),
                            completed=completed,
                        )
                        break

                uia_err = _check_focused_uia_guard(confirm)
                if uia_err is not None:
                    failure_verdict = error(
                        uia_err.reason or "danger_requires_confirm",
                        stopped_at_step=idx,
                        completed_steps=len(completed),
                        completed=completed,
                        **uia_err.observed,
                    )
                    break

                before_keys = cur_frame
                native.auto.SendKeys(str(step["value"]))
                matched_text = str(step["value"])
                if expect_change:
                    cur_frame, changed_ratio, step_settle_ms = _wait_visual_settle(
                        hwnd, cur_rect, before_keys, settle_max_ms=settle_max_ms
                    )

            elif do == "scroll":
                focus_match = step.get("match")
                if focus_match:
                    rkey = _step_recipe_key(step, do, focus_match)
                    picked, _, cur_frame, calls, oms, chit, err_msg = _locate_match(
                        hwnd, cur_rect, found.detail, cur_frame,
                        match=focus_match, mode=mode, occurrence=occurrence, recipe_key=rkey,
                        roi_spec=roi_spec, near_last=near_last, last_pos=last_pos,
                        timeout_ms=timeout_ms, use_cache=recipe_cache,
                        prefer_background=not needs_interaction,
                    )
                    ocr_calls_total += calls
                    ocr_total_ms += oms
                    step_ocr_ms += oms
                    step_cache_hit = chit
                    if chit:
                        cache_hits += 1
                    if picked is None:
                        failure_verdict = error(
                            "text_not_found",
                            do=do,
                            match=focus_match,
                            ocr_error=err_msg or None,
                            stopped_at_step=idx,
                            completed_steps=len(completed),
                            completed=completed,
                        )
                        break
                    rx = (picked.bbox[0] + picked.bbox[2]) // 2
                    ry = (picked.bbox[1] + picked.bbox[3]) // 2
                    matched_text = picked.text
                else:
                    rx_frac = float(step.get("rx_frac", 0.5))
                    ry_frac = float(step.get("ry_frac", 0.5))
                    rx = max(0, min(int(round(cur_frame.width * rx_frac)), cur_frame.width - 1))
                    ry = max(0, min(int(round(cur_frame.height * ry_frac)), cur_frame.height - 1))
                    matched_text = f"scroll:{step['value']}"

                sx, sy = _raw_to_screen(rx, ry, cur_rect, cur_frame.size)
                bounds_err = _check_point_bounds(rx, ry, sx, sy, found.label)
                if bounds_err is not None:
                    failure_verdict = error(
                        bounds_err.reason or "target_offscreen",
                        stopped_at_step=idx,
                        completed_steps=len(completed),
                        completed=completed,
                        **bounds_err.observed,
                    )
                    break
                if vision._is_occluded(hwnd, sx, sy):
                    failure_verdict = error(
                        "target_occluded",
                        x=rx, y=ry, screen=[sx, sy], target=found.label,
                        stopped_at_step=idx,
                        completed_steps=len(completed),
                        completed=completed,
                    )
                    break

                before_scroll = cur_frame
                vision._mouse_scroll(sx, sy, str(step["value"]))
                last_pos = (rx, ry)
                raw_pos = [rx, ry]
                screen_pos = [sx, sy]
                if expect_change:
                    cur_frame, changed_ratio, step_settle_ms = _wait_visual_settle(
                        hwnd, cur_rect, before_scroll, settle_max_ms=settle_max_ms
                    )

            step_ms = round((time.perf_counter() - t_step) * 1000, 1)
            completed.append(
                {
                    "step": idx,
                    "do": do,
                    "matched_text": matched_text,
                    "raw_pos": raw_pos,
                    "screen": screen_pos,
                    "ms": step_ms,
                    "ocr_ms": step_ocr_ms,
                    "settle_ms": step_settle_ms,
                    "cache_hit": step_cache_hit,
                    "changed_ratio": round(changed_ratio, 5),
                }
            )
    finally:
        if needs_interaction:
            borrow_ms = round((time.perf_counter() - t_borrow) * 1000, 1)
            if restore_context:
                restored = vision._restore_user_context(user_ctx, hwnd)

    total_ms = round((time.perf_counter() - t_exec) * 1000, 1)
    after_id = ""
    after_path = ""
    if save_after_snapshot and cur_frame is not None:
        after_id, after_path = _save_diag_snapshot(
            hwnd, found.label, found.detail, cur_rect, cur_frame
        )

    telemetry = {
        "target": found.label,
        "process": found.detail,
        "hwnd": hwnd,
        "restored_context": restored,
        "total_ms": total_ms,
        "borrow_ms": borrow_ms,
        "idle_wait_ms": idle_wait_ms,
        "ocr_total_ms": ocr_total_ms,
        "ocr_calls": ocr_calls_total,
        "cache_hits": cache_hits,
        "after_screenshot_id": after_id,
        "after_path": after_path,
    }

    if failure_verdict is not None:
        failure_verdict.observed.update(telemetry)
        return failure_verdict

    return verified(
        via="fast_loop",
        completed_steps=len(completed),
        steps=completed,
        **telemetry,
    )
