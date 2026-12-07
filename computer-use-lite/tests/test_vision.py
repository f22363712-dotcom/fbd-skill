"""Slice V2-2 tests: DPI-safe mapping, staleness/occlusion/denied guards, zoom, diff, and visual act."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from cu.ocr import OcrSpan


def test_dpi_safe_coordinate_mapping_within_2px():
    from cu.vision import view_to_screen

    # 2520x1680 raw window at (100, 50), downscaled to 1280x853 view
    sx, sy = view_to_screen(
        640,
        426,
        window_rect=(100, 50, 2620, 1730),
        raw_size=(2520, 1680),
        view_size=(1280, 853),
    )
    assert abs(sx - 1360) <= 2
    assert abs(sy - 890) <= 2


def test_staleness_bounds_moved_occluded_and_denied_guards(monkeypatch, tmp_path):
    from cu import vision
    from cu.backends import native

    raw_img = Image.new("RGB", (800, 600), "white")
    raw_path = tmp_path / "raw.png"
    view_path = tmp_path / "view.png"
    raw_img.save(raw_path)
    raw_img.save(view_path)

    snap = vision.ScreenshotSnapshot(
        screenshot_id="snap_test_1",
        hwnd=101,
        target_label="微信",
        process="Weixin.exe",
        window_rect=(10, 20, 810, 620),
        raw_size=(800, 600),
        view_size=(800, 600),
        raw_path=str(raw_path),
        view_path=str(view_path),
        ocr_items=[
            OcrSpan(id=1, ref="r1", text="设置", bbox=(40, 40, 100, 70), danger=False),
            OcrSpan(id=2, ref="r2", text="删除", bbox=(200, 200, 260, 230), danger=True),
        ],
    )
    vision._store_snapshot(snap)

    # 1. Expired screenshot_id
    v_exp = vision.act("missing_id", "click", x=50, y=50)
    assert v_exp.status == "error" and v_exp.reason == "screenshot_expired"

    # 2. Denied app on observe
    denied_win = native.Target(
        backend="native", ident="999", label="1Password", detail="1Password.exe"
    )
    monkeypatch.setattr(native, "find", lambda t: (denied_win, [denied_win], ""))
    v_den = vision.observe("1Password")
    assert v_den.status == "error" and v_den.reason == "denied_sensitive_app"

    # Common mocks for active snapshot checks
    monkeypatch.setattr(native, "_guard", lambda h: None)
    monkeypatch.setattr(native, "_window_rect", lambda h: (10, 20, 810, 620))
    monkeypatch.setattr(vision, "_bring_foreground", lambda h: None)
    monkeypatch.setattr(vision, "_is_occluded", lambda hwnd, sx, sy: False)
    monkeypatch.setattr(vision, "_wait_user_idle", lambda *a, **kw: (True, 5000))
    monkeypatch.setattr(vision, "_capture_user_context", lambda: {"prev_hwnd": 1, "prev_cursor": (0, 0)})
    monkeypatch.setattr(vision, "_restore_user_context", lambda ctx, h: True)

    # 3. Coordinate out of bounds
    v_oob = vision.act("snap_test_1", "click", x=999, y=50)
    assert v_oob.status == "error" and v_oob.reason == "coord_out_of_bounds"

    # 4. Window moved > 4px
    monkeypatch.setattr(native, "_window_rect", lambda h: (30, 20, 830, 620))
    v_moved = vision.act("snap_test_1", "click", x=50, y=50)
    assert v_moved.status == "error" and v_moved.reason == "window_moved_or_resized"

    # 5. Occluded by another window
    monkeypatch.setattr(native, "_window_rect", lambda h: (10, 20, 810, 620))
    monkeypatch.setattr(vision, "_is_occluded", lambda hwnd, sx, sy: True)
    v_occ = vision.act("snap_test_1", "click", x=50, y=50)
    assert v_occ.status == "error" and v_occ.reason == "target_occluded"


def test_visual_danger_gate_blocks_both_ocr_id_and_xy_hit(monkeypatch, tmp_path):
    from cu import vision
    from cu.backends import native

    raw_img = Image.new("RGB", (800, 600), "white")
    raw_path = tmp_path / "raw2.png"
    raw_img.save(raw_path)

    snap = vision.ScreenshotSnapshot(
        screenshot_id="snap_danger_1",
        hwnd=202,
        target_label="微信",
        process="Weixin.exe",
        window_rect=(0, 0, 800, 600),
        raw_size=(800, 600),
        view_size=(800, 600),
        raw_path=str(raw_path),
        view_path=str(raw_path),
        ocr_items=[
            OcrSpan(id=1, ref="r_send", text="发送", bbox=(300, 400, 360, 430), danger=True),
            OcrSpan(id=2, ref="r_del", text="删除", bbox=(500, 400, 560, 430), danger=True),
        ],
    )
    vision._store_snapshot(snap)
    monkeypatch.setattr(native, "_guard", lambda h: None)
    monkeypatch.setattr(native, "_window_rect", lambda h: (0, 0, 800, 600))
    monkeypatch.setattr(vision, "_bring_foreground", lambda h: None)
    monkeypatch.setattr(vision, "_is_occluded", lambda hwnd, sx, sy: False)
    monkeypatch.setattr(vision, "_wait_user_idle", lambda *a, **kw: (True, 5000))
    monkeypatch.setattr(vision, "_capture_user_context", lambda: {"prev_hwnd": 1, "prev_cursor": (0, 0)})
    monkeypatch.setattr(vision, "_restore_user_context", lambda ctx, h: True)

    # By ocr_id without confirm
    v1 = vision.act("snap_danger_1", "click", ocr_id=1)
    assert v1.status == "error" and v1.reason == "danger_requires_confirm"

    # By (x, y) landing within 8px padding of dangerous "删除"
    v2 = vision.act("snap_danger_1", "click", x=495, y=415)
    assert v2.status == "error" and v2.reason == "danger_requires_confirm"

    # With exact confirm -> proceeds to input & visual diff
    clicked = []
    after_img = Image.new("RGB", (800, 600), "white")
    ImageDraw.Draw(after_img).rectangle((10, 10, 80, 80), fill="black")
    seq = iter([raw_img, after_img])
    monkeypatch.setattr(vision, "_grab_rect", lambda r: next(seq))
    monkeypatch.setattr(vision, "_mouse_click", lambda sx, sy: clicked.append((sx, sy)))
    v3 = vision.act("snap_danger_1", "click", ocr_id=1, confirm="发送")
    assert v3.status == "verified"
    assert clicked == [(330, 415)]


def test_zoom_crops_from_full_resolution_raw_frame(tmp_path):
    from cu import vision

    # Raw 2000x1000 with blue square in right half; view 1000x500
    raw_img = Image.new("RGB", (2000, 1000), "white")
    ImageDraw.Draw(raw_img).rectangle((1200, 200, 1600, 600), fill="blue")
    raw_path = tmp_path / "raw_full.png"
    view_path = tmp_path / "view_small.png"
    raw_img.save(raw_path)
    raw_img.resize((1000, 500)).save(view_path)

    snap = vision.ScreenshotSnapshot(
        screenshot_id="snap_zoom_1",
        hwnd=303,
        target_label="Gemini",
        process="Gemini.exe",
        window_rect=(0, 0, 2000, 1000),
        raw_size=(2000, 1000),
        view_size=(1000, 500),
        raw_path=str(raw_path),
        view_path=str(view_path),
        ocr_items=[],
    )
    vision._store_snapshot(snap)

    res = vision.zoom("snap_zoom_1", 600, 100, 800, 300)
    assert res.status == "verified"
    out = Path(res.observed["path"])
    assert out.is_file()
    with Image.open(out) as cropped:
        # 200x200 in view == 400x400 in raw!
        assert cropped.size == (400, 400)
        assert cropped.getpixel((200, 200)) == (0, 0, 255)


def test_compute_visual_diff_and_all_visual_actions(monkeypatch, tmp_path):
    from cu import clipboard, vision
    from cu.backends import native

    base = Image.new("RGB", (600, 400), "white")
    changed = Image.new("RGB", (600, 400), "white")
    ImageDraw.Draw(changed).rectangle((100, 100, 150, 150), fill="black")

    ratio_zero, bbox_zero = vision.compute_visual_diff(base, base.copy())
    assert ratio_zero == 0.0 and bbox_zero is None

    ratio_pos, bbox_pos = vision.compute_visual_diff(base, changed)
    assert ratio_pos > 0.0005 and bbox_pos == (100, 100, 151, 151)

    raw_path = tmp_path / "act_raw.png"
    base.save(raw_path)
    snap = vision.ScreenshotSnapshot(
        screenshot_id="snap_act_1",
        hwnd=404,
        target_label="剪映",
        process="JianyingPro.exe",
        window_rect=(50, 50, 650, 450),
        raw_size=(600, 400),
        view_size=(600, 400),
        raw_path=str(raw_path),
        view_path=str(raw_path),
        ocr_items=[],
    )
    vision._store_snapshot(snap)

    monkeypatch.setattr(native, "_guard", lambda h: None)
    monkeypatch.setattr(native, "_window_rect", lambda h: (50, 50, 650, 450))
    monkeypatch.setattr(vision, "_bring_foreground", lambda h: None)
    monkeypatch.setattr(vision, "_is_occluded", lambda hwnd, sx, sy: False)
    monkeypatch.setattr(vision, "_wait_user_idle", lambda *a, **kw: (True, 5000))
    monkeypatch.setattr(vision, "_capture_user_context", lambda: {"prev_hwnd": 1, "prev_cursor": (0, 0)})
    monkeypatch.setattr(vision, "_restore_user_context", lambda ctx, h: True)

    events = []
    monkeypatch.setattr(vision, "_mouse_double_click", lambda x, y: events.append(("dbl", x, y)))
    monkeypatch.setattr(vision, "_mouse_right_click", lambda x, y: events.append(("rclick", x, y)))
    monkeypatch.setattr(vision, "_mouse_scroll", lambda x, y, s: events.append(("scroll", x, y, s)))
    monkeypatch.setattr(vision, "_mouse_drag", lambda x0, y0, x1, y1: events.append(("drag", x0, y0, x1, y1)))
    monkeypatch.setattr(vision, "_mouse_click", lambda x, y: events.append(("click", x, y)))
    monkeypatch.setattr(clipboard, "paste_text", lambda text, replace=True: events.append(("paste", text, replace)))

    seq_imgs = iter([base, changed, base, base, base, changed, base, changed, base, changed])
    monkeypatch.setattr(vision, "_grab_rect", lambda r: next(seq_imgs))

    v_dbl = vision.act("snap_act_1", "double_click", x=100, y=100)
    assert v_dbl.status == "verified" and "after_screenshot_id" in v_dbl.observed

    # Identical before/after -> honest unverified!
    v_novis = vision.act("snap_act_1", "right_click", x=100, y=100)
    assert v_novis.status == "unverified" and v_novis.reason == "no_visual_change"

    v_scr = vision.act("snap_act_1", "scroll_at", x=120, y=120, value="down:3")
    assert v_scr.status == "verified"

    v_drag = vision.act("snap_act_1", "drag", x=10, y=20, to_x=200, to_y=20)
    assert v_drag.status == "verified"

    v_type = vision.act("snap_act_1", "type_at", x=300, y=200, value="中文输入测试")
    assert v_type.status == "verified"
    assert ("dbl", 150, 150) in events
    assert ("rclick", 150, 150) in events
    assert ("scroll", 170, 170, "down:3") in events
    assert ("drag", 60, 70, 250, 70) in events
    assert ("click", 350, 250) in events
    assert ("paste", "中文输入测试", False) in events


def test_grab_window_uses_grab_rect_when_unoccluded_and_print_window_when_occluded(monkeypatch):
    from cu import vision

    printed = Image.new("RGB", (100, 100), "blue")
    grabbed = Image.new("RGB", (100, 100), "red")
    monkeypatch.setattr(vision, "_grab_rect", lambda r: grabbed)
    monkeypatch.setattr(vision, "_print_window", lambda h, r: printed)
    monkeypatch.setattr(vision._user32, "IsWindow", lambda h: True)

    monkeypatch.setattr(vision, "_is_occluded", lambda h, x, y: False)
    assert vision._grab_window(123, (0, 0, 100, 100)) is grabbed

    monkeypatch.setattr(vision, "_is_occluded", lambda h, x, y: True)
    assert vision._grab_window(123, (0, 0, 100, 100)) is printed


def test_observe_defaults_to_silent_background_without_bringing_foreground(monkeypatch):
    from cu import ocr as ocr_mod, vision
    from cu.backends import native

    win = native.Target(backend="native", ident="456", label="Gemini", detail="Gemini.exe")
    monkeypatch.setattr(native, "find", lambda t: (win, [win], ""))
    monkeypatch.setattr(native, "_window_rect", lambda h: (0, 0, 800, 600))

    fg_calls = []
    monkeypatch.setattr(vision, "_bring_foreground", lambda h: fg_calls.append(h))

    bg_img = Image.new("RGB", (800, 600), "black")
    grab_calls = []

    def _fake_grab(hwnd, rect, *, prefer_background=False):
        grab_calls.append(prefer_background)
        return bg_img

    monkeypatch.setattr(vision, "_grab_window", _fake_grab)
    monkeypatch.setattr(ocr_mod, "recognize_image", lambda p: {"ok": True, "ms": 10, "lines": []})

    res = vision.observe("Gemini", ocr=True, annotate=False)
    assert res.status == "verified"
    assert res.observed["silent_background"] is True
    assert fg_calls == []
    assert grab_calls == [True]


def test_screenshot_defaults_to_silent_background(monkeypatch, tmp_path):
    from cu import vision
    from cu.backends import native

    win = native.Target(backend="native", ident="456", label="Gemini", detail="Gemini.exe")
    monkeypatch.setattr(native, "find", lambda t: (win, [win], ""))
    monkeypatch.setattr(native, "_window_rect", lambda h: (0, 0, 800, 600))

    fg_calls = []
    monkeypatch.setattr(native, "_bring_foreground", lambda h: fg_calls.append(h))
    monkeypatch.setattr(native._user32, "IsWindow", lambda h: True)
    monkeypatch.setattr(vision, "_get_foreground_hwnd", lambda: 999)
    monkeypatch.setattr(vision, "_print_window", lambda h, r: Image.new("RGB", (800, 600), "white"))

    out_path = tmp_path / "bg.png"
    res = native.screenshot("Gemini", out_path=str(out_path))
    assert res.status == "verified"
    assert res.observed["silent_background"] is True
    assert fg_calls == []
    assert out_path.is_file()


def test_vision_act_yields_when_user_busy(monkeypatch, tmp_path):
    from cu import vision
    from cu.backends import native

    raw = Image.new("RGB", (400, 300), "white")
    p = tmp_path / "busy.png"
    raw.save(p)
    snap = vision.ScreenshotSnapshot(
        screenshot_id="snap_busy",
        hwnd=505,
        target_label="Gemini",
        process="Gemini.exe",
        window_rect=(0, 0, 400, 300),
        raw_size=(400, 300),
        view_size=(400, 300),
        raw_path=str(p),
        view_path=str(p),
    )
    vision._store_snapshot(snap)
    monkeypatch.setattr(native, "_guard", lambda h: None)
    monkeypatch.setattr(native, "_window_rect", lambda h: (0, 0, 400, 300))
    monkeypatch.setattr(vision, "_wait_user_idle", lambda *a, **kw: (False, 180))

    fg_calls = []
    click_calls = []
    monkeypatch.setattr(vision, "_bring_foreground", lambda h: fg_calls.append(h))
    monkeypatch.setattr(vision, "_mouse_click", lambda x, y: click_calls.append((x, y)))

    res = vision.act("snap_busy", "click", x=100, y=100)
    assert res.status == "error"
    assert res.reason == "user_busy"
    assert res.observed["idle_ms"] == 180
    assert fg_calls == []
    assert click_calls == []


def test_vision_act_restores_foreground_window_and_cursor_in_finally(monkeypatch, tmp_path):
    from cu import vision
    from cu.backends import native

    base = Image.new("RGB", (400, 300), "white")
    after = Image.new("RGB", (400, 300), "white")
    ImageDraw.Draw(after).rectangle((10, 10, 60, 60), fill="black")
    p = tmp_path / "restore.png"
    base.save(p)
    snap = vision.ScreenshotSnapshot(
        screenshot_id="snap_restore",
        hwnd=606,
        target_label="Gemini",
        process="Gemini.exe",
        window_rect=(0, 0, 400, 300),
        raw_size=(400, 300),
        view_size=(400, 300),
        raw_path=str(p),
        view_path=str(p),
    )
    vision._store_snapshot(snap)
    monkeypatch.setattr(native, "_guard", lambda h: None)
    monkeypatch.setattr(native, "_window_rect", lambda h: (0, 0, 400, 300))
    monkeypatch.setattr(vision, "_wait_user_idle", lambda *a, **kw: (True, 2500))
    monkeypatch.setattr(vision, "_is_occluded", lambda h, x, y: False)
    monkeypatch.setattr(vision, "_get_foreground_hwnd", lambda: 111)
    monkeypatch.setattr(vision, "_get_cursor_pos", lambda: (900, 700))

    actions = []
    monkeypatch.setattr(vision, "_bring_foreground", lambda h: actions.append(("fg", h)))
    monkeypatch.setattr(vision, "_set_cursor_pos", lambda x, y: actions.append(("cursor", x, y)))
    monkeypatch.setattr(vision._user32, "IsWindow", lambda h: True)
    monkeypatch.setattr(vision._user32, "IsWindowVisible", lambda h: True)
    monkeypatch.setattr(vision._user32, "IsIconic", lambda h: False)
    monkeypatch.setattr(vision, "_mouse_click", lambda x, y: actions.append(("click", x, y)))

    seq = iter([base, after])
    monkeypatch.setattr(vision, "_grab_rect", lambda r: next(seq))

    res = vision.act("snap_restore", "click", x=50, y=50)
    assert res.status == "verified"
    assert res.observed["restored_context"] is True
    assert ("fg", 606) in actions
    assert ("click", 50, 50) in actions
    assert ("cursor", 900, 700) in actions
    assert actions[-1] == ("fg", 111)

    # Also verify restoration runs if occlusion fails mid-borrow
    actions.clear()
    monkeypatch.setattr(vision, "_is_occluded", lambda h, x, y: True)
    res_occ = vision.act("snap_restore", "click", x=50, y=50)
    assert res_occ.status == "error" and res_occ.reason == "target_occluded"
    assert ("cursor", 900, 700) in actions
    assert actions[-1] == ("fg", 111)


def test_vision_act_batch_borrows_once_restores_once_and_aborts_danger_before_focus(
    monkeypatch, tmp_path
):
    from cu import clipboard, vision
    from cu.backends import native

    base = Image.new("RGB", (500, 400), "white")
    after = Image.new("RGB", (500, 400), "white")
    ImageDraw.Draw(after).rectangle((20, 20, 100, 100), fill="black")
    p = tmp_path / "batch.png"
    base.save(p)
    snap = vision.ScreenshotSnapshot(
        screenshot_id="snap_batch",
        hwnd=707,
        target_label="Gemini",
        process="Gemini.exe",
        window_rect=(0, 0, 500, 400),
        raw_size=(500, 400),
        view_size=(500, 400),
        raw_path=str(p),
        view_path=str(p),
        ocr_items=[
            OcrSpan(id=1, ref="r1", text="发送", bbox=(400, 300, 460, 340), danger=True),
        ],
    )
    vision._store_snapshot(snap)
    monkeypatch.setattr(native, "_guard", lambda h: None)
    monkeypatch.setattr(native, "_window_rect", lambda h: (0, 0, 500, 400))
    monkeypatch.setattr(vision, "_wait_user_idle", lambda *a, **kw: (True, 4000))
    monkeypatch.setattr(vision, "_is_occluded", lambda h, x, y: False)
    monkeypatch.setattr(vision, "_get_foreground_hwnd", lambda: 222)
    monkeypatch.setattr(vision, "_get_cursor_pos", lambda: (800, 600))
    monkeypatch.setattr(vision._user32, "IsWindow", lambda h: True)
    monkeypatch.setattr(vision._user32, "IsWindowVisible", lambda h: True)
    monkeypatch.setattr(vision._user32, "IsIconic", lambda h: False)

    events = []
    monkeypatch.setattr(vision, "_bring_foreground", lambda h: events.append(("fg", h)))
    monkeypatch.setattr(vision, "_set_cursor_pos", lambda x, y: events.append(("cursor", x, y)))
    monkeypatch.setattr(vision, "_mouse_click", lambda x, y: events.append(("click", x, y)))
    monkeypatch.setattr(clipboard, "paste_text", lambda t, replace=False: events.append(("paste", t)))

    # 1. Danger step aborts in preflight BEFORE ever calling _bring_foreground!
    res_danger = vision.act_batch(
        "snap_batch",
        [
            {"do": "click", "x": 100, "y": 100},
            {"do": "click", "ocr_id": 1},
        ],
    )
    assert res_danger.status == "error" and res_danger.reason == "danger_requires_confirm"
    assert res_danger.observed["stopped_at_step"] == 1
    assert events == []

    # 2. Valid batch borrows once and restores once
    seq = iter([base, after])
    monkeypatch.setattr(vision, "_grab_rect", lambda r: next(seq))
    res_ok = vision.act_batch(
        "snap_batch",
        [
            {"do": "click", "x": 100, "y": 100, "delay_ms": 0},
            {"do": "type_at", "x": 200, "y": 150, "value": "测试", "delay_ms": 0},
        ],
    )
    assert res_ok.status == "verified"
    assert res_ok.observed["completed_steps"] == 2
    assert res_ok.observed["restored_context"] is True
    assert events.count(("fg", 707)) == 1
    assert events.count(("fg", 222)) == 1
    assert events[-1] == ("fg", 222)


def test_offscreen_point_rejected_before_borrowing_focus_and_grab_uses_print_window(
    monkeypatch, tmp_path
):
    from cu import vision
    from cu.backends import native

    raw = Image.new("RGB", (800, 600), "white")
    p = tmp_path / "offscreen.png"
    raw.save(p)
    snap = vision.ScreenshotSnapshot(
        screenshot_id="snap_offscreen",
        hwnd=808,
        target_label="Gemini",
        process="Gemini.exe",
        window_rect=(100, 1600, 900, 2200),
        raw_size=(800, 600),
        view_size=(800, 600),
        raw_path=str(p),
        view_path=str(p),
    )
    vision._store_snapshot(snap)
    monkeypatch.setattr(native, "_guard", lambda h: None)
    monkeypatch.setattr(native, "_window_rect", lambda h: (100, 1600, 900, 2200))
    monkeypatch.setattr(vision, "_virtual_screen_rect", lambda: (0, 0, 2520, 1680))

    fg_calls = []
    monkeypatch.setattr(vision, "_bring_foreground", lambda h: fg_calls.append(h))

    # Point inside window view that maps to y=1900 (> 1680) must be blocked cleanly
    v = vision.act("snap_offscreen", "click", x=400, y=300)
    assert v.status == "error"
    assert v.reason == "target_offscreen"
    assert v.observed["screen"] == [500, 1900]
    assert fg_calls == []

    # Even if Gemini is foreground when partially offscreen, prefer_background uses PrintWindow
    printed = Image.new("RGB", (800, 600), "blue")
    monkeypatch.setattr(vision._user32, "IsWindow", lambda h: True)
    monkeypatch.setattr(vision, "_get_foreground_hwnd", lambda: 808)
    monkeypatch.setattr(vision, "_print_window", lambda h, r: printed)
    assert vision._grab_window(808, (100, 1600, 900, 2200), prefer_background=True) is printed


def test_wait_user_idle_waits_patiently_until_user_stops(monkeypatch):
    from cu import vision

    samples = iter([100, 200, 1600])
    monkeypatch.setattr(vision, "get_user_idle_ms", lambda: next(samples, 1600))
    sleeps = []
    monkeypatch.setattr(vision.time, "sleep", lambda s: sleeps.append(s))

    ok, idle = vision._wait_user_idle(idle_grace_ms=1500, max_wait_ms=60000)
    assert ok is True
    assert idle == 1600
    assert len(sleeps) == 2
