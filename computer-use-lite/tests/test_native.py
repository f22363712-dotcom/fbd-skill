"""Slice 2 & 3 tests for Windows native bulk-cache walker, actions, batch, and screenshot."""

from __future__ import annotations

import types

import pytest

from cu.backends import native


class _Rect:
    def __init__(self, left=0, top=0, right=200, bottom=200):
        self.left = left
        self.top = top
        self.right = right
        self.bottom = bottom


class _FakeElementArray:
    def __init__(self, items):
        self._items = list(items)

    @property
    def Length(self):
        return len(self._items)

    def GetElement(self, idx):
        return self._items[idx]


class _FakeCOMElement:
    def __init__(
        self,
        *,
        control_type=50000,
        name="",
        aid="",
        is_password=False,
        value=None,
        toggle_state=None,
        rect=None,
        hwnd=0,
        pid=1234,
        is_offscreen=False,
        children=None,
    ):
        self.CachedControlType = control_type
        self.CachedName = name
        self.CachedAutomationId = aid
        self.CachedIsPassword = is_password
        self._value = value
        self._toggle_state = toggle_state
        self.CachedBoundingRectangle = rect or _Rect()
        self.CachedNativeWindowHandle = hwnd
        self.CachedProcessId = pid
        self.CachedIsOffscreen = is_offscreen
        self._children = list(children or [])
        self.build_updated_calls = 0

    def GetCachedPropertyValue(self, prop_id):
        if prop_id == native.PROP_VALUE_VALUE:
            return self._value
        if prop_id == native.PROP_TOGGLE_STATE:
            return self._toggle_state
        return None

    def GetCachedChildren(self):
        return _FakeElementArray(self._children)

    def BuildUpdatedCache(self, req):
        self.build_updated_calls += 1
        return self


class _FakeCacheRequest:
    def __init__(self):
        self.TreeScope = 0
        self.TreeFilter = None
        self.props = []

    def AddProperty(self, prop_id):
        self.props.append(prop_id)


class _FakeClient:
    def __init__(self, root_el):
        self.root_el = root_el
        self.ControlViewCondition = object()
        self.scopes_requested = []

    def CreateCacheRequest(self):
        return _FakeCacheRequest()

    def ElementFromHandleBuildCache(self, handle, req):
        self.scopes_requested.append(req.TreeScope)
        return self.root_el


def test_bulk_subtree_uses_single_com_call_and_respects_caps(monkeypatch):
    children = [
        _FakeCOMElement(control_type=50000, name=f"Btn {i}", aid=f"b{i}") for i in range(10)
    ]
    root = _FakeCOMElement(control_type=50032, name="Main", hwnd=42, children=children)
    client = _FakeClient(root)
    monkeypatch.setattr(native, "_uia_client", lambda: client)

    elements, truncation = native._walk(42, max_depth=20, max_nodes=5, process_name="notepad.exe")
    assert elements is not None
    assert len(elements) == 5
    assert truncation is not None and truncation.nodes is True
    assert native.LAST_WALK_STATS["mode"] == "bulk_subtree"
    assert native.LAST_WALK_STATS["com_calls"] == 1
    assert client.scopes_requested == [native.TREE_SCOPE_SUBTREE]


def test_large_tree_process_uses_bounded_scope_not_subtree(monkeypatch):
    cells = [_FakeCOMElement(control_type=50029, name=f"A{i}") for i in range(8)]
    sheet = _FakeCOMElement(control_type=50026, name="Sheet1", children=cells)
    root = _FakeCOMElement(control_type=50032, name="Book1 - Excel", hwnd=77, children=[sheet])
    client = _FakeClient(root)
    monkeypatch.setattr(native, "_uia_client", lambda: client)

    elements, truncation = native._walk(77, max_depth=20, max_nodes=4, process_name="EXCEL.EXE")
    assert elements is not None
    assert len(elements) == 4
    assert truncation is not None and truncation.nodes is True
    assert native.LAST_WALK_STATS["mode"] == "bulk_bounded"
    assert native.TREE_SCOPE_SUBTREE not in client.scopes_requested
    assert client.scopes_requested[0] == native.TREE_SCOPE_ELEMENT_AND_CHILDREN


def test_cached_password_never_leaks_value(monkeypatch):
    pw = _FakeCOMElement(
        control_type=50004,
        name="登录密码",
        is_password=True,
        value="TopSecret123",
    )
    root = _FakeCOMElement(control_type=50032, name="Login", hwnd=99, children=[pw])
    client = _FakeClient(root)
    monkeypatch.setattr(native, "_uia_client", lambda: client)

    elements, _ = native._walk(99, max_depth=10, max_nodes=100, process_name="app.exe")
    assert elements is not None
    pw_el = next(el for el in elements if el.role == "Edit")
    assert pw_el.redacted is True
    assert pw_el.value is None
    assert pw_el.name == ""


def test_cached_checkbox_toggle_state_maps_when_value_missing(monkeypatch):
    cb_on = _FakeCOMElement(control_type=50002, name="同意接收通知", value=None, toggle_state=1)
    cb_off = _FakeCOMElement(control_type=50002, name="备份选项", value="", toggle_state=0)
    root = _FakeCOMElement(control_type=50032, name="Form", hwnd=55, children=[cb_on, cb_off])
    client = _FakeClient(root)
    monkeypatch.setattr(native, "_uia_client", lambda: client)

    elements, _ = native._walk(55, max_depth=10, max_nodes=100, process_name="app.exe")
    assert elements is not None
    by_name = {el.name: el for el in elements}
    assert by_name["同意接收通知"].value == "on"
    assert by_name["备份选项"].value == "off"


def test_bulk_cache_falls_back_to_legacy_walk_on_com_error(monkeypatch):
    monkeypatch.setattr(native, "_uia_client", lambda: (_ for _ in ()).throw(RuntimeError("no com")))
    fake_control = types.SimpleNamespace(
        ControlTypeName="WindowControl",
        Name="FallbackWindow",
        AutomationId="",
        IsPassword=False,
        BoundingRectangle=_Rect(),
        Exists=lambda *a: True,
        GetPattern=lambda *a: None,
        GetChildren=lambda: [],
    )
    monkeypatch.setattr(native.auto, "ControlFromHandle", lambda h: fake_control)

    elements, truncation = native._walk(88, max_depth=10, max_nodes=50, process_name="notepad.exe")
    assert elements is not None
    assert len(elements) == 1
    assert elements[0].name == "FallbackWindow"
    assert truncation is None
    assert native.LAST_WALK_STATS["mode"] == "legacy_fallback"


# -- Slice 3: restore, new actions, clipboard fill, batch abort, screenshot --


def test_restore_window_unminimizes_and_focuses(monkeypatch):
    calls = []
    minimized = [True]
    win = native.Target(
        backend="native", ident="4242", label="微信", detail="Weixin.exe", guard="window_minimized"
    )
    monkeypatch.setattr(native, "find", lambda t: (win, [win], ""))
    monkeypatch.setattr(
        native._user32,
        "ShowWindow",
        lambda hwnd, cmd: calls.append(("ShowWindow", hwnd, cmd)) or minimized.__setitem__(0, False) or True,
    )
    monkeypatch.setattr(
        native._user32,
        "SetForegroundWindow",
        lambda hwnd: calls.append(("SetForegroundWindow", hwnd)) or True,
    )
    monkeypatch.setattr(native, "_guard", lambda hwnd: "window_minimized" if minimized[0] else None)

    verdict = native.restore_window("微信")
    assert verdict.status == "verified"
    assert ("ShowWindow", 4242, 9) in calls
    assert ("SetForegroundWindow", 4242) in calls


def test_new_actions_uncheck_double_right_scroll_and_invalid_scroll(monkeypatch):
    class _TogglePattern:
        def __init__(self, state):
            self.ToggleState = state

        def Toggle(self):
            self.ToggleState = 0 if self.ToggleState == 1 else 1

    toggle_on = _TogglePattern(1)
    actions_log = []

    class _FakeControl:
        def __init__(self, toggle=None):
            self._toggle = toggle

        def GetPattern(self, pid):
            if pid == native.auto.PatternId.TogglePattern:
                return self._toggle
            return None

        def DoubleClick(self, simulateMove=False):
            actions_log.append(("double_click", simulateMove))

        def RightClick(self, simulateMove=False):
            actions_log.append(("right_click", simulateMove))

        def SetFocus(self):
            actions_log.append(("focus",))

        def WheelDown(self, wheelTimes=3, waitTime=0.05):
            actions_log.append(("wheel_down", wheelTimes))

        def WheelUp(self, wheelTimes=3, waitTime=0.05):
            actions_log.append(("wheel_up", wheelTimes))

    from cu.model import Element, RawNode

    cb_el = Element(
        ref="r1",
        role="CheckBox",
        name="同意",
        value="on",
        rect=(0, 0, 100, 30),
        depth=1,
        confidence="anchored",
        node=RawNode(role="CheckBox", name="同意", handle=_FakeControl(toggle=toggle_on)),
    )
    err, pos = native._perform(cb_el, "uncheck", None)
    assert err is None and pos is False
    assert toggle_on.ToggleState == 0

    btn_el = Element(
        ref="r2",
        role="Button",
        name="双击区",
        value=None,
        rect=(0, 0, 100, 30),
        depth=1,
        confidence="anchored",
        node=RawNode(role="Button", name="双击区", handle=_FakeControl()),
    )
    err2, pos2 = native._perform(btn_el, "double_click", None)
    assert err2 is None and pos2 is True
    err3, pos3 = native._perform(btn_el, "right_click", None)
    assert err3 is None and pos3 is True
    err4, pos4 = native._perform(btn_el, "scroll", "down:5")
    assert err4 is None and pos4 is True
    err_bad, _ = native._perform(btn_el, "scroll", "diagonal:9")
    assert err_bad is not None and err_bad.reason == "invalid_scroll_spec"
    assert ("double_click", False) in actions_log
    assert ("right_click", False) in actions_log
    assert ("wheel_down", 5) in actions_log


def test_fill_falls_back_to_clipboard_paste_when_value_pattern_absent(monkeypatch):
    from cu import clipboard
    from cu.model import Element, RawNode

    pasted = []

    class _NoValueControl:
        def GetPattern(self, pid):
            return None

        def SetFocus(self):
            pasted.append("focused")

    monkeypatch.setattr(
        clipboard,
        "paste_text",
        lambda text, replace=True: pasted.append(("paste", text, replace)),
    )
    el = Element(
        ref="r_text",
        role="Edit",
        name="多行正文",
        value=None,
        rect=(0, 0, 200, 80),
        depth=1,
        confidence="anchored",
        node=RawNode(role="Edit", name="多行正文", handle=_NoValueControl()),
    )
    err, used_fallback = native._perform(el, "fill", "第一行中文\n第二行")
    assert err is None
    assert used_fallback is True
    assert pasted == ["focused", ("paste", "第一行中文\n第二行", True)]


def test_fill_still_refuses_readonly_value_pattern():
    from cu.model import Element, RawNode

    class _ReadOnlyPattern:
        IsReadOnly = True

    class _ReadOnlyControl:
        def GetPattern(self, pid):
            return _ReadOnlyPattern() if pid == native.auto.PatternId.ValuePattern else None

    el = Element(
        ref="r_ro",
        role="Edit",
        name="只读编号",
        value="123",
        rect=(0, 0, 100, 25),
        depth=1,
        confidence="anchored",
        node=RawNode(role="Edit", name="只读编号", handle=_ReadOnlyControl()),
    )
    err, _ = native._perform(el, "fill", "999")
    assert err is not None and err.reason == "pattern_unsupported"
    assert err.observed.get("read_only") is True


def test_act_batch_aborts_immediately_at_step2_on_danger_or_drift(monkeypatch):
    from cu.model import Element, RawNode

    calls = []
    win = native.Target(backend="native", ident="10", label="Form", detail="app.exe")

    def _make_tree(city_val=""):
        return [
            Element(
                ref="ref_city",
                role="Edit",
                name="城市",
                value=city_val,
                rect=(0, 0, 100, 25),
                depth=1,
                confidence="anchored",
                node=RawNode(role="Edit", name="城市", value=city_val, handle=object()),
            ),
            Element(
                ref="ref_submit",
                role="Button",
                name="提交申请",
                value=None,
                rect=(0, 30, 100, 60),
                depth=1,
                confidence="anchored",
                danger=True,
                node=RawNode(role="Button", name="提交申请", handle=object()),
            ),
            Element(
                ref="ref_note",
                role="Edit",
                name="备注",
                value="",
                rect=(0, 70, 100, 95),
                depth=1,
                confidence="anchored",
                node=RawNode(role="Edit", name="备注", value="", handle=object()),
            ),
        ]

    state = {"city": ""}
    monkeypatch.setattr(native, "find", lambda t: (win, [win], ""))
    monkeypatch.setattr(native, "_guard", lambda h: None)
    monkeypatch.setattr(
        native, "_walk", lambda h, **kw: (_make_tree(state["city"]), None)
    )

    def _fake_perform(el, do, value):
        calls.append((el.ref, do, value))
        if el.ref == "ref_city" and do == "fill":
            state["city"] = value
        return None, False

    monkeypatch.setattr(native, "_perform", _fake_perform)

    # Case A: Step 2 hits unconfirmed DANGER -> Step 3 NEVER executes
    verdict = native.act_batch(
        "Form",
        [
            {"ref": "ref_city", "do": "fill", "value": "上海"},
            {"ref": "ref_submit", "do": "click"},
            {"ref": "ref_note", "do": "fill", "value": "不应执行"},
        ],
    )
    assert verdict.status == "error"
    assert verdict.reason == "danger_requires_confirm"
    assert verdict.observed["stopped_at_step"] == 1
    assert verdict.observed["completed_steps"] == 1
    assert [c[0] for c in calls] == ["ref_city"]

    # Case B: Step 2 ref missing (drift) -> Step 3 NEVER executes
    calls.clear()
    verdict_drift = native.act_batch(
        "Form",
        [
            {"ref": "ref_city", "do": "fill", "value": "北京"},
            {"ref": "ref_missing", "do": "click"},
            {"ref": "ref_note", "do": "fill", "value": "不应执行"},
        ],
    )
    assert verdict_drift.status == "error"
    assert verdict_drift.reason == "ref_not_found"
    assert verdict_drift.observed["stopped_at_step"] == 1
    assert [c[0] for c in calls] == ["ref_city"]


def test_screenshot_crops_resizes_and_read_never_captures(monkeypatch, tmp_path):
    from PIL import Image

    win = native.Target(
        backend="native",
        ident="777",
        label="Gemini",
        detail="gemini.exe",
        note=native.CHROMIUM_NOTE,
    )
    monkeypatch.setattr(native, "find", lambda t: (win, [win], ""))
    monkeypatch.setattr(native, "_guard", lambda h: None)
    monkeypatch.setattr(native._user32, "SetForegroundWindow", lambda h: True)
    monkeypatch.setattr(
        native,
        "_window_rect",
        lambda h: (10, 20, 1930, 1100),  # 1920x1080 -> should resize <= 1280
    )

    grabbed_bboxes = []

    def _fake_grab(bbox=None, all_screens=True):
        grabbed_bboxes.append(bbox)
        return Image.new("RGB", (bbox[2] - bbox[0], bbox[3] - bbox[1]), color="white")

    monkeypatch.setattr(native, "_grab_bbox", _fake_grab)

    out_file = tmp_path / "shot.png"
    verdict = native.screenshot("Gemini", out_path=str(out_file), max_width=1280)
    assert verdict.status == "verified"
    assert grabbed_bboxes == [(10, 20, 1930, 1100)]
    assert out_file.is_file()
    assert verdict.observed["width"] == 1280
    assert verdict.observed["height"] == 720
    assert "外框" in native.CHROMIUM_NOTE or "screenshot" in native.CHROMIUM_NOTE


def test_list_targets_keeps_minimized_window_and_flags_weixin_note(monkeypatch):
    def _fake_win32():
        return [
            native.Target(
                backend="native",
                ident="5555",
                label="CU Eval 靶场",
                detail="powershell.exe",
                note="",
                guard="window_minimized",
            ),
            native.Target(
                backend="native",
                ident="6666",
                label="微信",
                detail="Weixin.exe",
                note=native._window_note("Weixin.exe"),
                guard=None,
            ),
        ]

    monkeypatch.setattr(native, "_list_targets_win32", _fake_win32)
    targets = native.list_targets()
    assert len(targets) == 2
    assert targets[0].ident == "5555"
    assert targets[0].guard == "window_minimized"
    assert targets[1].detail == "Weixin.exe"
    assert "自绘" in targets[1].note or "screenshot" in targets[1].note

