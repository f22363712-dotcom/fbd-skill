"""Unit tests for V3 local System-1 fast_loop engine and BMP ROI OCR."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

from cu import fast_loop, ocr
from cu.model import Target


def _blank_img(w: int = 800, h: int = 600, color: str = "white") -> Image.Image:
    return Image.new("RGB", (w, h), color)


def test_cluster_ocr_lines_applies_offset_and_scale():
    raw_lines = [
        {
            "words": [
                {"text": "More", "x": 10, "y": 20, "w": 30, "h": 14},
                {"text": "tools", "x": 45, "y": 20, "w": 35, "h": 14},
            ]
        }
    ]
    spans = ocr.cluster_ocr_lines(
        raw_lines, scale_x=2.0, scale_y=2.0, offset_x=500, offset_y=900
    )
    assert len(spans) == 1
    assert spans[0].text == "More tools"
    assert spans[0].bbox == (520, 940, 660, 968)


def test_recognize_pil_bmp_roi_downscale_and_cleanup(monkeypatch, tmp_path):
    roi_dir = tmp_path / "computer-use-lite" / "roi"
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))

    seen = {}

    def _fake_recognize(path: str, timeout: float = 15.0):
        p = Path(path)
        assert p.suffix == ".bmp"
        assert p.is_file()
        with Image.open(p) as im:
            seen["saved_size"] = im.size
        return {
            "ok": True,
            "ms": 9,
            "lines": [
                {
                    "words": [
                        {"text": "提交", "x": 100, "y": 50, "w": 40, "h": 20},
                    ]
                }
            ],
        }

    monkeypatch.setattr(ocr, "recognize_image", _fake_recognize)

    # Full 2000x1000 image, ROI 1000x500 -> downscaled to max_dim=500 -> 500x250 (2x)
    big = _blank_img(2000, 1000)
    spans, ms, err = ocr.recognize_pil(
        big, roi=(600, 400, 1600, 900), max_dim=500
    )
    assert err == ""
    assert ms == 9
    assert seen["saved_size"] == (500, 250)
    assert len(spans) == 1
    assert spans[0].text == "提交"
    assert spans[0].danger is True
    # 100*2 + 600 = 800, 50*2 + 400 = 500
    assert spans[0].bbox == (800, 500, 880, 540)
    # Temp BMP deleted after call
    assert not any(roi_dir.glob("*.bmp"))


def test_wait_text_runs_silently_without_idle_or_foreground(monkeypatch):
    fast_loop.clear_recipe_cache()
    target = Target(backend="native", ident="101", label="Gemini", detail="gemini.exe")
    monkeypatch.setattr(fast_loop.native, "find", lambda t: (target, [], ""))
    monkeypatch.setattr(fast_loop.native, "_window_rect", lambda h: (0, 0, 800, 600))
    monkeypatch.setattr(
        fast_loop.vision,
        "_wait_user_idle",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not wait idle")),
    )
    monkeypatch.setattr(
        fast_loop.vision,
        "_bring_foreground",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not bring foreground")),
    )
    grab_calls = []

    def _fake_grab(hwnd, rect, prefer_background=False):
        grab_calls.append(prefer_background)
        return _blank_img(800, 600)

    monkeypatch.setattr(fast_loop.vision, "_grab_window", _fake_grab)
    monkeypatch.setattr(
        ocr,
        "recognize_pil",
        lambda img, roi=None, max_dim=1280, timeout=10.0: (
            [ocr.OcrSpan(id=1, ref="r1", text="Deep Research", bbox=(100, 200, 260, 230))],
            11,
            "",
        ),
    )

    v = fast_loop.run_plan(
        "Gemini",
        [{"do": "wait_text", "match": "Deep Research"}],
        save_after_snapshot=False,
    )
    assert v.status == "verified"
    assert v.observed["via"] == "fast_loop"
    assert v.observed["restored_context"] is False
    assert grab_calls == [True]


def test_multi_step_click_relative_keys_type_text_restores_context(monkeypatch):
    fast_loop.clear_recipe_cache()
    target = Target(backend="native", ident="202", label="Gemini", detail="gemini.exe")
    monkeypatch.setattr(fast_loop.native, "find", lambda t: (target, [], ""))
    monkeypatch.setattr(fast_loop.native, "_window_rect", lambda h: (0, 0, 1200, 900))
    monkeypatch.setattr(fast_loop.vision, "_wait_user_idle", lambda g, m: (True, 2000))
    monkeypatch.setattr(fast_loop.vision, "_capture_user_context", lambda: {"prev_hwnd": 999})
    restored_calls = []
    monkeypatch.setattr(
        fast_loop.vision,
        "_restore_user_context",
        lambda ctx, hwnd: restored_calls.append((ctx, hwnd)) or True,
    )
    fg_calls = []
    monkeypatch.setattr(fast_loop.vision, "_bring_foreground", lambda hwnd: fg_calls.append(hwnd))
    monkeypatch.setattr(fast_loop.vision, "_is_occluded", lambda hwnd, sx, sy: False)
    monkeypatch.setattr(fast_loop.vision, "_virtual_screen_rect", lambda: (0, 0, 2520, 1680))
    monkeypatch.setattr(fast_loop.vision, "_grab_window", lambda *a, **kw: _blank_img(1200, 900))
    monkeypatch.setattr(
        fast_loop,
        "_wait_visual_settle",
        lambda *a, **kw: (_blank_img(1200, 900), 0.02, 45),
    )

    clicks = []
    monkeypatch.setattr(fast_loop.vision, "_mouse_click", lambda sx, sy: clicks.append((sx, sy)))
    sent_keys = []
    monkeypatch.setattr(fast_loop.native.auto, "SendKeys", lambda k: sent_keys.append(k))
    pasted = []
    monkeypatch.setattr(
        fast_loop.clipboard,
        "paste_text",
        lambda text, replace=False: pasted.append((text, replace)) or True,
    )
    monkeypatch.setattr(fast_loop, "_check_focused_uia_guard", lambda confirm=None: None)

    def _fake_ocr(img, roi=None, max_dim=1280, timeout=10.0):
        return (
            [
                ocr.OcrSpan(id=1, ref="a1", text="Share screen", bbox=(400, 800, 520, 830)),
                ocr.OcrSpan(id=2, ref="a2", text="More tools", bbox=(300, 680, 400, 710)),
            ],
            12,
            "",
        )

    monkeypatch.setattr(ocr, "recognize_pil", _fake_ocr)

    v = fast_loop.run_plan(
        "Gemini",
        [
            {
                "do": "click_relative",
                "anchor_text": "Share screen",
                "anchor_edge": "left",
                "dx": -30,
                "dy": 0,
            },
            {"do": "click_text", "match": ["More t00", "More tools"]},
            {"do": "keys", "value": "{Right}"},
            {"do": "type_text", "value": "AI时代如何赚钱", "replace": True},
        ],
        save_after_snapshot=False,
    )
    assert v.status == "verified"
    assert v.observed["completed_steps"] == 4
    assert fg_calls == [202]
    assert len(restored_calls) == 1
    assert v.observed["restored_context"] is True
    assert clicks == [(370, 815), (350, 695)]
    assert sent_keys == ["{Right}"]
    assert pasted == [("AI时代如何赚钱", True)]


def test_recipe_cache_hit_and_miss_fallback(monkeypatch, tmp_path):
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    fast_loop.clear_recipe_cache()

    target = Target(backend="native", ident="303", label="App", detail="app.exe")
    monkeypatch.setattr(fast_loop.native, "find", lambda t: (target, [], ""))
    monkeypatch.setattr(fast_loop.native, "_window_rect", lambda h: (0, 0, 1000, 800))
    monkeypatch.setattr(fast_loop.vision, "_grab_window", lambda *a, **kw: _blank_img(1000, 800))

    seen_rois = []
    # First run: element at (100, 100, 200, 130)
    def _ocr_run1(img, roi=None, max_dim=1280, timeout=10.0):
        seen_rois.append(roi)
        return (
            [ocr.OcrSpan(id=1, ref="r1", text="Deep Research", bbox=(100, 100, 200, 130))],
            8,
            "",
        )

    monkeypatch.setattr(ocr, "recognize_pil", _ocr_run1)
    v1 = fast_loop.run_plan(
        "App",
        [{"do": "wait_text", "match": "Deep Research"}],
        save_after_snapshot=False,
    )
    assert v1.status == "verified"
    assert v1.observed["cache_hits"] == 0
    assert seen_rois == [None]

    # Second run: element still inside cached ROI -> cache hit on first ROI probe!
    seen_rois.clear()
    v2 = fast_loop.run_plan(
        "App",
        [{"do": "wait_text", "match": "Deep Research"}],
        save_after_snapshot=False,
    )
    assert v2.status == "verified"
    assert v2.observed["cache_hits"] == 1
    assert len(seen_rois) == 1 and seen_rois[0] is not None

    # Third run: element moved to (700, 600, 820, 630); cached ROI misses -> immediate full-frame fallback
    seen_rois.clear()

    def _ocr_run3(img, roi=None, max_dim=1280, timeout=10.0):
        seen_rois.append(roi)
        if roi is not None:
            return [], 5, ""
        return (
            [ocr.OcrSpan(id=1, ref="r2", text="Deep Research", bbox=(700, 600, 820, 630))],
            10,
            "",
        )

    monkeypatch.setattr(ocr, "recognize_pil", _ocr_run3)
    v3 = fast_loop.run_plan(
        "App",
        [{"do": "wait_text", "match": "Deep Research"}],
        save_after_snapshot=False,
    )
    assert v3.status == "verified"
    assert v3.observed["cache_hits"] == 0
    assert len(seen_rois) == 2 and seen_rois[0] is not None and seen_rois[1] is None


def test_adaptive_visual_settle_exits_early_once_stable(monkeypatch):
    a = _blank_img(400, 300, "white")
    b = _blank_img(400, 300, "white")
    draw = ImageDraw.Draw(b)
    draw.rectangle((40, 40, 140, 140), fill="black")

    frames = iter([b, b, b, b])
    monkeypatch.setattr(fast_loop.vision, "_grab_window", lambda *a, **kw: next(frames, b))

    latest, diff_ratio, elapsed_ms = fast_loop._wait_visual_settle(
        1, (0, 0, 400, 300), a, settle_max_ms=2000, poll_ms=10
    )
    assert diff_ratio > 0.05
    assert elapsed_ms < 500
    assert latest is b


def test_safety_gates_and_danger_abort_restore_context(monkeypatch, tmp_path):
    fast_loop.clear_recipe_cache()
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))

    # 1. Denied sensitive app
    monkeypatch.setattr(
        fast_loop.native,
        "find",
        lambda t: (Target(backend="native", ident="1", label="1Password", detail="1password.exe"), [], ""),
    )
    v_den = fast_loop.run_plan("1Password", [{"do": "wait_text", "match": "Unlock"}])
    assert v_den.status == "error" and v_den.reason == "denied_sensitive_app"

    # 2. Minimized window
    monkeypatch.setattr(
        fast_loop.native,
        "find",
        lambda t: (Target(backend="native", ident="2", label="Gemini", detail="gemini.exe", guard="window_minimized"), [], ""),
    )
    v_min = fast_loop.run_plan("Gemini", [{"do": "wait_text", "match": "Share"}])
    assert v_min.status == "error" and v_min.reason == "window_minimized"

    # 3. user_busy
    monkeypatch.setattr(
        fast_loop.native,
        "find",
        lambda t: (Target(backend="native", ident="3", label="Gemini", detail="gemini.exe"), [], ""),
    )
    monkeypatch.setattr(fast_loop.native, "_window_rect", lambda h: (0, 0, 1000, 800))
    monkeypatch.setattr(fast_loop.vision, "_wait_user_idle", lambda g, m: (False, 120))
    v_busy = fast_loop.run_plan("Gemini", [{"do": "click_text", "match": "Tools"}])
    assert v_busy.status == "error" and v_busy.reason == "user_busy"

    # 4. target_offscreen
    monkeypatch.setattr(fast_loop.vision, "_wait_user_idle", lambda g, m: (True, 2000))
    monkeypatch.setattr(fast_loop.vision, "_capture_user_context", lambda: {"prev_hwnd": 888})
    monkeypatch.setattr(fast_loop.vision, "_restore_user_context", lambda c, h: True)
    monkeypatch.setattr(fast_loop.vision, "_bring_foreground", lambda h: None)
    monkeypatch.setattr(fast_loop.native, "_window_rect", lambda h: (0, 1400, 1000, 2200))
    monkeypatch.setattr(fast_loop.vision, "_grab_window", lambda *a, **kw: _blank_img(1000, 800))
    monkeypatch.setattr(fast_loop.vision, "_virtual_screen_rect", lambda: (0, 0, 2520, 1680))
    monkeypatch.setattr(
        ocr,
        "recognize_pil",
        lambda *a, **kw: (
            [ocr.OcrSpan(id=1, ref="off1", text="Tools", bbox=(100, 400, 200, 440))],
            5,
            "",
        ),
    )
    v_off = fast_loop.run_plan(
        "Gemini", [{"do": "click_text", "match": "Tools"}], save_after_snapshot=False
    )
    assert v_off.status == "error" and v_off.reason == "target_offscreen"

    # 5. Live OCR [DANGER] instant abort still restores context and saves snapshot
    monkeypatch.setattr(fast_loop.native, "_window_rect", lambda h: (0, 0, 1000, 800))
    restored = []
    monkeypatch.setattr(
        fast_loop.vision,
        "_restore_user_context",
        lambda c, h: restored.append(True) or True,
    )
    monkeypatch.setattr(
        ocr,
        "recognize_pil",
        lambda *a, **kw: (
            [ocr.OcrSpan(id=1, ref="d1", text="提交", bbox=(100, 100, 180, 140), danger=True)],
            5,
            "",
        ),
    )
    v_dng = fast_loop.run_plan("Gemini", [{"do": "click_text", "match": "提交"}])
    assert v_dng.status == "error"
    assert v_dng.reason == "danger_requires_confirm"
    assert restored == [True]
    assert v_dng.observed["restored_context"] is True
    assert v_dng.observed["after_screenshot_id"].startswith("snap_")


def test_window_moved_during_plan_aborts(monkeypatch):
    fast_loop.clear_recipe_cache()
    target = Target(backend="native", ident="404", label="Gemini", detail="gemini.exe")
    monkeypatch.setattr(fast_loop.native, "find", lambda t: (target, [], ""))
    rects = iter([(0, 0, 1000, 800), (200, 200, 1200, 1000)])
    monkeypatch.setattr(fast_loop.native, "_window_rect", lambda h: next(rects))
    monkeypatch.setattr(fast_loop.vision, "_wait_user_idle", lambda g, m: (True, 2000))
    monkeypatch.setattr(fast_loop.vision, "_capture_user_context", lambda: {})
    monkeypatch.setattr(fast_loop.vision, "_restore_user_context", lambda c, h: True)
    monkeypatch.setattr(fast_loop.vision, "_bring_foreground", lambda h: None)
    monkeypatch.setattr(fast_loop.vision, "_grab_window", lambda *a, **kw: _blank_img(1000, 800))

    v = fast_loop.run_plan(
        "Gemini", [{"do": "click_text", "match": "Anything"}], save_after_snapshot=False
    )
    assert v.status == "error" and v.reason == "window_moved_or_resized"


def test_cli_fast_subcommand_parses_and_forwards(monkeypatch, capsys):
    from cu.__main__ import main
    from cu.model import verified

    seen = {}

    def _fake_run_plan(target, steps, **kwargs):
        seen["target"] = target
        seen["steps"] = steps
        seen["kwargs"] = kwargs
        return verified(via="fast_loop", completed_steps=1, total_ms=15.0)

    monkeypatch.setattr(fast_loop, "run_plan", _fake_run_plan)
    rc = main(
        [
            "fast",
            "--target",
            "Gemini",
            "--steps-json",
            json.dumps([{"do": "wait_text", "match": "Ready"}]),
            "--no-cache",
            "--timeout-ms",
            "1500",
            "--json",
        ]
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "verified"
    assert seen["target"] == "Gemini"
    assert seen["kwargs"]["recipe_cache"] is False
    assert seen["kwargs"]["default_timeout_ms"] == 1500
