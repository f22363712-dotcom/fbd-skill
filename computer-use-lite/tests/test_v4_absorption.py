"""V4 absorption tests: walk handle cache, targeted readback, and background UIA hit-test."""

from __future__ import annotations

import types

from PIL import Image, ImageDraw

from cu import fast_loop, ocr, vision
from cu.backends import native
from cu.model import Element, RawNode, Target


class _FakeValuePattern:
    IsReadOnly = False

    def __init__(self, initial: str = ""):
        self.Value = initial

    def SetValue(self, val: str) -> None:
        self.Value = val


class _FakeTogglePattern:
    def __init__(self, initial: int = 0):
        self.ToggleState = initial

    def Toggle(self) -> None:
        self.ToggleState = 1 if self.ToggleState == 0 else 0


class _LiveEditControl:
    ControlTypeName = "EditControl"

    def __init__(self, name: str, initial: str = ""):
        self.Name = name
        self._vp = _FakeValuePattern(initial)

    def GetPattern(self, pid):
        if pid == native.auto.PatternId.ValuePattern:
            return self._vp
        return None


class _LiveCheckBoxControl:
    ControlTypeName = "CheckBoxControl"

    def __init__(self, name: str, initial: int = 0):
        self.Name = name
        self._tp = _FakeTogglePattern(initial)

    def GetPattern(self, pid):
        if pid == native.auto.PatternId.TogglePattern:
            return self._tp
        return None


class _LiveButtonControl:
    ControlTypeName = "ButtonControl"

    def __init__(self, name: str):
        self.Name = name
        self.invoked = 0

    def GetPattern(self, pid):
        if pid == native.auto.PatternId.InvokePattern:
            outer = self

            class _Inv:
                def Invoke(self_inner):
                    outer.invoked += 1

            return _Inv()
        return None


def test_walk_cache_hit_and_targeted_readback_avoids_second_walk(monkeypatch):
    native.clear_walk_cache()
    win = Target(backend="native", ident="5001", label="Form", detail="form.exe")
    edit_ctrl = _LiveEditControl("城市", "")
    cb_ctrl = _LiveCheckBoxControl("同意接收通知", 0)
    elems = [
        Element(
            ref="r_city",
            role="Edit",
            name="城市",
            value="",
            rect=(0, 0, 120, 30),
            depth=1,
            confidence="anchored",
            node=RawNode(role="Edit", name="城市", value="", handle=edit_ctrl),
        ),
        Element(
            ref="r_agree",
            role="CheckBox",
            name="同意接收通知",
            value="off",
            rect=(0, 40, 120, 70),
            depth=1,
            confidence="anchored",
            danger=True,
            node=RawNode(role="CheckBox", name="同意接收通知", value="off", handle=cb_ctrl),
        ),
    ]

    walk_calls = []

    def _fake_walk(hwnd, **kwargs):
        walk_calls.append(hwnd)
        return elems, None

    monkeypatch.setattr(native, "find", lambda t: (win, [win], ""))
    monkeypatch.setattr(native, "_guard", lambda h: None)
    monkeypatch.setattr(native, "_window_rect", lambda h: (10, 20, 510, 420))
    monkeypatch.setattr(native, "_walk", _fake_walk)

    # 1. Initial read warms _WALK_CACHE (1 walk total)
    native.read("Form", max_depth=20, max_nodes=400)
    assert walk_calls == [5001]

    # 2. act("fill") hits cache AND verifies via targeted readback -> ZERO extra walks!
    v_fill = native.act("Form", "r_city", "fill", value="北京")
    assert v_fill.status == "verified"
    assert v_fill.observed.get("via") == "targeted_readback"
    assert v_fill.observed["value"] == "北京"
    assert walk_calls == [5001]

    # 3. act("check") hits cache AND verifies via targeted readback -> STILL 1 walk total!
    v_chk = native.act("Form", "r_agree", "check", confirm="同意接收通知")
    assert v_chk.status == "verified"
    assert v_chk.observed.get("via") == "targeted_readback"
    assert v_chk.observed["value"] == "on"
    assert walk_calls == [5001]


def test_walk_cache_invalidates_on_drift_ttl_and_structural_click(monkeypatch):
    native.clear_walk_cache()
    win = Target(backend="native", ident="6002", label="Form", detail="form.exe")
    edit_ctrl = _LiveEditControl("城市", "")
    btn_ctrl = _LiveButtonControl("刷新")
    elems = [
        Element(
            ref="r_city",
            role="Edit",
            name="城市",
            value="",
            rect=(0, 0, 120, 30),
            depth=1,
            confidence="anchored",
            node=RawNode(role="Edit", name="城市", value="", handle=edit_ctrl),
        ),
        Element(
            ref="r_btn",
            role="Button",
            name="刷新",
            value=None,
            rect=(0, 50, 100, 80),
            depth=1,
            confidence="anchored",
            node=RawNode(role="Button", name="刷新", handle=btn_ctrl),
        ),
    ]

    now = [100.0]
    rect = [(0, 0, 800, 600)]
    walk_calls = []

    monkeypatch.setattr(native.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(native, "find", lambda t: (win, [win], ""))
    monkeypatch.setattr(native, "_guard", lambda h: None)
    monkeypatch.setattr(native, "_window_rect", lambda h: rect[0])
    monkeypatch.setattr(native, "_walk", lambda hwnd, **kw: walk_calls.append(hwnd) or (elems, None))

    native.read("Form", max_depth=20, max_nodes=400)
    assert len(walk_calls) == 1

    # Rect moved > 4px -> cache invalidated -> triggers fresh pre-walk
    rect[0] = (50, 0, 850, 600)
    native.act("Form", "r_city", "fill", value="上海")
    assert len(walk_calls) == 2

    # Structural click invalidates cache immediately and re-walks after click
    v_click = native.act("Form", "r_btn", "click")
    assert v_click.reason == "no_observable_change"  # mock unchanged elems
    assert btn_ctrl.invoked == 1
    assert len(walk_calls) == 3

    # Advance past 10s TTL -> expired
    now[0] += 15.0
    assert native._get_cached_elements(6002, "r_city", max_depth=20, max_nodes=400) is None


def test_try_background_uia_click_handles_pid_danger_and_invoke(monkeypatch):
    # Cross-PID element must be ignored cleanly
    monkeypatch.setattr(native._user32, "IsWindow", lambda h: True)
    monkeypatch.setattr(native._user32, "IsIconic", lambda h: False)

    def _fake_gtp(hwnd, pid_ref):
        ctypes_obj = native.ctypes
        ctypes_obj.cast(pid_ref, ctypes_obj.POINTER(native.wt.DWORD)).contents.value = 1111
        return 1

    monkeypatch.setattr(native._user32, "GetWindowThreadProcessId", _fake_gtp)

    cross_el = types.SimpleNamespace(
        CurrentProcessId=2222,
        CurrentControlType=50000,
        CurrentName="确认",
    )
    monkeypatch.setattr(
        native,
        "_uia_client",
        lambda: types.SimpleNamespace(ElementFromPoint=lambda pt: cross_el),
    )
    ok, err, meta = native.try_background_uia_click(123, 50, 50)
    assert ok is False and err is None and meta["reason"] == "cross_pid"

    # Same-PID dangerous Button without confirm -> danger_requires_confirm
    danger_el = types.SimpleNamespace(
        CurrentProcessId=1111,
        CurrentControlType=50000,
        CurrentName="提交申请",
    )
    monkeypatch.setattr(
        native,
        "_uia_client",
        lambda: types.SimpleNamespace(ElementFromPoint=lambda pt: danger_el),
    )
    ok_d, err_d, _ = native.try_background_uia_click(123, 50, 50)
    assert ok_d is False and err_d is not None and err_d.reason == "danger_requires_confirm"

    # Same-PID normal Button with InvokePattern -> invokes in background
    btn = _LiveButtonControl("保存草稿")
    safe_el = types.SimpleNamespace(
        CurrentProcessId=1111,
        CurrentControlType=50000,
        CurrentName="保存草稿",
    )
    monkeypatch.setattr(
        native,
        "_uia_client",
        lambda: types.SimpleNamespace(ElementFromPoint=lambda pt: safe_el),
    )
    monkeypatch.setattr(native, "_resolve_control", lambda el: btn)
    hook_called = []
    ok_s, err_s, meta_s = native.try_background_uia_click(
        123, 50, 50, before_hook=lambda: hook_called.append(True) or "frame0"
    )
    assert ok_s is True and err_s is None
    assert meta_s["via"] == "bg_uia_invoke"
    assert meta_s["before"] == "frame0"
    assert hook_called == [True]
    assert btn.invoked == 1


def test_vision_act_and_fast_loop_use_background_uia_without_foreground_steal(monkeypatch, tmp_path):
    base = Image.new("RGB", (600, 400), "white")
    changed = Image.new("RGB", (600, 400), "white")
    ImageDraw.Draw(changed).rectangle((20, 20, 120, 120), fill="black")
    raw_path = tmp_path / "v4_raw.png"
    base.save(raw_path)

    snap = vision.ScreenshotSnapshot(
        screenshot_id="snap_v4_bg",
        hwnd=707,
        target_label="Bench",
        process="bench.exe",
        window_rect=(0, 0, 600, 400),
        raw_size=(600, 400),
        view_size=(600, 400),
        raw_path=str(raw_path),
        view_path=str(raw_path),
        ocr_items=[],
    )
    vision._store_snapshot(snap)
    monkeypatch.setattr(native, "_guard", lambda h: None)
    monkeypatch.setattr(native, "_window_rect", lambda h: (0, 0, 600, 400))
    monkeypatch.setattr(vision, "_is_occluded", lambda hwnd, sx, sy: False)
    monkeypatch.setattr(
        vision,
        "_wait_user_idle",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not steal idle wait on bg click")),
    )
    monkeypatch.setattr(
        vision,
        "_bring_foreground",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not bring foreground on bg click")),
    )
    monkeypatch.setattr(vision, "_grab_window", lambda *a, **kw: changed)
    monkeypatch.setattr(
        native,
        "try_background_uia_click",
        lambda hwnd, sx, sy, confirm=None, before_hook=None: (
            True,
            None,
            {"via": "bg_uia_invoke", "pattern": "Invoke", "before": before_hook() if before_hook else None},
        ),
    )
    monkeypatch.setattr(vision.time, "sleep", lambda s: None)

    v = vision.act("snap_v4_bg", "click", x=100, y=100)
    assert v.status == "verified"
    assert v.observed["via"] == "bg_uia_invoke"
    assert v.observed["restored_context"] is False

    # Also verify fast_loop skips _mouse_click when try_background_uia_click handles it
    target = Target(backend="native", ident="707", label="Bench", detail="bench.exe")
    monkeypatch.setattr(native, "find", lambda t: (target, [], ""))
    monkeypatch.setattr(fast_loop.vision, "_wait_user_idle", lambda g, m: (True, 2000))
    monkeypatch.setattr(fast_loop.vision, "_capture_user_context", lambda: {})
    monkeypatch.setattr(fast_loop.vision, "_restore_user_context", lambda c, h: True)
    monkeypatch.setattr(fast_loop.vision, "_bring_foreground", lambda h: None)
    monkeypatch.setattr(fast_loop.vision, "_virtual_screen_rect", lambda: (0, 0, 1920, 1080))
    monkeypatch.setattr(
        fast_loop.vision,
        "_mouse_click",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should skip physical click on bg hit")),
    )
    monkeypatch.setattr(
        fast_loop,
        "_wait_visual_settle",
        lambda *a, **kw: (changed, 0.05, 30),
    )
    monkeypatch.setattr(
        ocr,
        "recognize_pil",
        lambda *a, **kw: (
            [ocr.OcrSpan(id=1, ref="b1", text="下一步", bbox=(50, 50, 150, 90))],
            8,
            "",
        ),
    )
    vf = fast_loop.run_plan(
        "Bench", [{"do": "click_text", "match": "下一步"}], save_after_snapshot=False
    )
    assert vf.status == "verified"
    assert vf.observed["completed_steps"] == 1
