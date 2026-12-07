"""Native backend: Windows UI Automation, via the `uiautomation` package.

Scope: real desktop windows. **Not browsers** -- a Chromium-family process
exposes only its window chrome to UIA (no Document, no page content); use the
web backend for those, which is also what Orca's own guide says to do.
"""

from __future__ import annotations

from collections import OrderedDict
import ctypes
import ctypes.wintypes as wt
from dataclasses import dataclass
import json
import math
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable

import uiautomation as auto
from uiautomation.uiautomation import Control as _UIAControl
from uiautomation.uiautomation import _AutomationClient

from .. import clipboard
from ..gate import (
    DANGER_ROLES,
    check_confirm,
    is_dangerous,
    is_denied_app_name,
    is_denied_process,
    is_secret,
)
from ..model import (
    RawNode,
    Target,
    Truncation,
    Verdict,
    error,
    fingerprint,
    unverified,
    verified,
    verify,
)
from ..ref import annotate, resolve

BACKEND = "native"

# A window smaller than this on either axis cannot hold a real UI. Measured
# cases: a minimized window reports rect (0,0,0,0), and the window from the
# incident this skill exists because of reported 237x39 -- while the tool being
# used still returned success. Both must be refused, never acted on.
MIN_DIM = 100

# Chromium-family processes. Seeing one here means the caller chose the wrong
# backend: we would return a shell-only tree that looks plausible and contains
# nothing the caller wants.
BROWSER_PROCESSES = frozenset(
    {"msedge.exe", "chrome.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe"}
)

# Apps that embed Chromium. UIA cannot see their content either -- measured, VS
# Code returned 13 elements and Obsidian 9, none of them the document. Unlike a
# browser there is no web backend to redirect to, so this is a warning rather
# than a refusal: the caller needs to know the tree they got is the window
# chrome, not the app.
CHROMIUM_EMBEDDED = frozenset(
    {
        "code.exe",
        "code - insiders.exe",
        "cursor.exe",
        "obsidian.exe",
        "antigravity ide.exe",
        "gemini.exe",
        "gemini desktop.exe",
        "slack.exe",
        "discord.exe",
        "notion.exe",
        "wechatappex.exe",
        "spotify.exe",
    }
)
CHROMIUM_NOTE = "chromium-embedded: UIA 仅能看到窗口外框，请按需调用 screenshot_window 辅助识别"

SELF_DRAWN_APPS = frozenset({"weixin.exe", "wechat.exe"})
SELF_DRAWN_NOTE = "self-drawn: 微信等自绘界面 UIA 仅暴露少量框架节点，建议按需配合 screenshot_window 与剪贴板输入"

LARGE_TREE_PROCESSES = frozenset({"excel.exe", "et.exe", "winword.exe", "wps.exe"})


def _window_note(process: str) -> str:
    lowered = process.casefold()
    if lowered in CHROMIUM_EMBEDDED:
        return CHROMIUM_NOTE
    if lowered in SELF_DRAWN_APPS:
        return SELF_DRAWN_NOTE
    return ""

# Win32 IUIAutomation TreeScope & PropertyId constants (verified on this host).
TREE_SCOPE_ELEMENT = 1
TREE_SCOPE_CHILDREN = 2
TREE_SCOPE_ELEMENT_AND_CHILDREN = 3
TREE_SCOPE_SUBTREE = 7

PROP_BOUNDING_RECT = 30001
PROP_PROCESS_ID = 30002
PROP_CONTROL_TYPE = 30003
PROP_NAME = 30005
PROP_AUTOMATION_ID = 30011
PROP_IS_PASSWORD = 30019
PROP_NATIVE_HWND = 30020
PROP_IS_OFFSCREEN = 30022
PROP_VALUE_VALUE = 30045
PROP_TOGGLE_STATE = 30086

_TOGGLE_STATE_LABELS = {0: "off", 1: "on", 2: "indeterminate"}
_VALUE_ROLES = frozenset({"Edit", "ComboBox", "Document", "Spinner", "Slider"})

LAST_WALK_STATS: dict[str, object] = {
    "mode": "uninitialized",
    "com_calls": 0,
    "nodes": 0,
    "elapsed_ms": 0.0,
}

_WALK_CACHE_TTL_SEC = 10.0
_MAX_WALK_CACHE = 8
_CACHE_RECT_DRIFT_PX = 4
_BG_INVOKE_ROLES = frozenset(
    {
        "Button",
        "MenuItem",
        "TabItem",
        "Hyperlink",
        "ListItem",
        "CheckBox",
        "RadioButton",
        "SplitButton",
    }
)


@dataclass
class _WalkCacheEntry:
    hwnd: int
    rect: tuple[int, int, int, int] | None
    elements: list
    max_depth: int
    max_nodes: int
    created_at: float


_WALK_CACHE: OrderedDict[int, _WalkCacheEntry] = OrderedDict()


def clear_walk_cache(hwnd: int | None = None) -> None:
    """Clear short-lived UIA walk cache for one HWND or all HWNDs."""
    if hwnd is None:
        _WALK_CACHE.clear()
    else:
        _WALK_CACHE.pop(int(hwnd), None)


def _store_walk_cache(
    hwnd: int, elements: list, max_depth: int, max_nodes: int
) -> None:
    entry = _WalkCacheEntry(
        hwnd=int(hwnd),
        rect=_window_rect(int(hwnd)),
        elements=elements,
        max_depth=max_depth,
        max_nodes=max_nodes,
        created_at=time.monotonic(),
    )
    _WALK_CACHE[int(hwnd)] = entry
    _WALK_CACHE.move_to_end(int(hwnd))
    while len(_WALK_CACHE) > _MAX_WALK_CACHE:
        _WALK_CACHE.popitem(last=False)


def _is_handle_live(element) -> bool:
    """Return True iff element carries a responsive live UIA/Control handle matching role & name."""
    handle = element.node.handle if getattr(element, "node", None) else None
    if handle is None:
        return False
    try:
        if hasattr(handle, "CurrentControlType"):
            live_role = _role_from_ct(handle.CurrentControlType)
            live_name = str(handle.CurrentName or "")
        elif hasattr(handle, "ControlTypeName"):
            live_role = _role(handle)
            live_name = str(handle.Name or "")
        else:
            return False
    except Exception:
        return False

    if live_role != element.role:
        return False
    if element.redacted:
        return True
    el_name = str(element.name or "")
    if live_name == el_name:
        return True
    if el_name and (el_name in live_name or live_name.startswith(el_name.rstrip("."))):
        return True
    return False


def _get_cached_elements(
    hwnd: int, ref: str, *, max_depth: int, max_nodes: int
) -> list | None:
    entry = _WALK_CACHE.get(int(hwnd))
    if entry is None:
        return None
    if (time.monotonic() - entry.created_at) > _WALK_CACHE_TTL_SEC:
        _WALK_CACHE.pop(int(hwnd), None)
        return None
    if entry.max_depth < max_depth or entry.max_nodes < max_nodes:
        return None
    if entry.rect is not None:
        cur_rect = _window_rect(int(hwnd))
        if cur_rect is None or any(
            abs(a - b) > _CACHE_RECT_DRIFT_PX for a, b in zip(cur_rect, entry.rect)
        ):
            _WALK_CACHE.pop(int(hwnd), None)
            return None
    element, _hits = resolve(entry.elements, ref)
    if element is None or not _is_handle_live(element):
        return None
    _WALK_CACHE.move_to_end(int(hwnd))
    return entry.elements

_QUERY_LIMITED = 0x1000
_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32
try:
    _user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    try:
        _user32.SetProcessDPIAware()
    except Exception:
        pass


def _process_name(pid: int) -> str:
    handle = _kernel32.OpenProcess(_QUERY_LIMITED, False, pid)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(len(buf))
        if _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value.rsplit("\\", 1)[-1]
        return ""
    finally:
        _kernel32.CloseHandle(handle)


def _role(control) -> str:
    """`ButtonControl` -> `Button`. Keeps both backends on one vocabulary."""
    name = control.ControlTypeName or ""
    if name.endswith("Control"):
        name = name[: -len("Control")]
    return name or "Unknown"


def _rect(control) -> tuple[float, float, float, float] | None:
    try:
        r = control.BoundingRectangle
    except Exception:
        return None
    if r is None:
        return None
    values = (float(r.left), float(r.top), float(r.right), float(r.bottom))
    # Some windows report an infinite/empty rect rather than a zero one, and
    # converting that to int raises. Degenerate either way -- report it as
    # absent and let the guard refuse.
    if not all(math.isfinite(v) for v in values):
        return None
    return values


def _value(control, role: str, name: str, is_password: bool) -> str | None:
    if is_password or is_secret(role, name, is_password):
        return None
    try:
        pattern = control.GetPattern(auto.PatternId.ValuePattern)
        return None if pattern is None else pattern.Value
    except Exception:
        return None


def _guard(handle: int) -> str | None:
    """Why this window must not be acted on, or None if it is fine."""
    if not handle or not _user32.IsWindow(handle):
        return "window_gone"
    if _user32.IsIconic(handle):
        return "window_minimized"
    rect = _window_rect(handle)
    if rect is None:
        control = auto.ControlFromHandle(handle)
        if control is None or not control.Exists(0, 0):
            return "window_gone"
        rect_f = _rect(control)
        if rect_f is None:
            return "window_degenerate"
        if (rect_f[2] - rect_f[0]) < MIN_DIM or (rect_f[3] - rect_f[1]) < MIN_DIM:
            return "window_degenerate"
        return None
    if (rect[2] - rect[0]) < MIN_DIM or (rect[3] - rect[1]) < MIN_DIM:
        return "window_degenerate"
    return None


def _guard_cached(handle: int, rect: tuple[float, float, float, float] | None) -> str | None:
    if not handle or not _user32.IsWindow(handle):
        return "window_gone"
    if _user32.IsIconic(handle):
        return "window_minimized"
    if rect is None:
        return "window_degenerate"
    if (rect[2] - rect[0]) < MIN_DIM or (rect[3] - rect[1]) < MIN_DIM:
        return "window_degenerate"
    return None


def _node(control, *, budget: list[int], cut: list[bool]) -> RawNode:
    role = _role(control)
    try:
        name = control.Name or ""
        aid = control.AutomationId or ""
        is_password = bool(control.IsPassword)
    except Exception:
        name, aid, is_password = "", "", False

    node = RawNode(
        role=role,
        name=name,
        aid=aid,
        value=_value(control, role, name, is_password),
        rect=_rect(control),
        is_password=is_password,
        handle=control,
    )

    try:
        children = control.GetChildren()
    except Exception:
        # Stale element, or a control that cannot be enumerated: treat as a leaf
        # rather than failing the whole read.
        return node
    for child in children:
        if budget[0] <= 0:
            # Children exist but the budget is spent. This is the one cut the
            # *walker* can see and `annotate` cannot: the node was never added to
            # the tree, so nothing downstream knows it was ever there.
            cut[0] = True
            break
        budget[0] -= 1
        node.children.append(_node(child, budget=budget, cut=cut))
    return node


def _uia_client():
    return _AutomationClient.instance().IUIAutomation


def _create_cache_request(client, scope: int, *, window_list_only: bool = False):
    req = client.CreateCacheRequest()
    req.TreeScope = scope
    req.TreeFilter = client.ControlViewCondition
    if window_list_only:
        for prop_id in (
            PROP_NATIVE_HWND,
            PROP_CONTROL_TYPE,
            PROP_NAME,
            PROP_PROCESS_ID,
            PROP_IS_OFFSCREEN,
            PROP_BOUNDING_RECT,
        ):
            req.AddProperty(prop_id)
        return req
    for prop_id in (
        PROP_CONTROL_TYPE,
        PROP_NAME,
        PROP_AUTOMATION_ID,
        PROP_BOUNDING_RECT,
        PROP_IS_PASSWORD,
        PROP_VALUE_VALUE,
        PROP_TOGGLE_STATE,
    ):
        req.AddProperty(prop_id)
    return req


def _role_from_ct(ct: int | None) -> str:
    if not ct:
        return "Unknown"
    name = auto.ControlTypeNames.get(int(ct), "") or ""
    if name.endswith("Control"):
        name = name[: -len("Control")]
    return name or "Unknown"


def _cached_rect(el) -> tuple[float, float, float, float] | None:
    try:
        r = el.CachedBoundingRectangle
    except Exception:
        return None
    if r is None:
        return None
    values = (float(r.left), float(r.top), float(r.right), float(r.bottom))
    if not all(math.isfinite(v) for v in values):
        return None
    return values


def _cached_value(el, role: str, name: str, is_password: bool) -> str | None:
    if is_password or is_secret(role, name, is_password):
        return None
    try:
        raw = el.GetCachedPropertyValue(PROP_VALUE_VALUE)
    except Exception:
        raw = None
    if role == "CheckBox" and raw in (None, ""):
        try:
            state = el.GetCachedPropertyValue(PROP_TOGGLE_STATE)
            if isinstance(state, int) and state in _TOGGLE_STATE_LABELS:
                return _TOGGLE_STATE_LABELS[state]
        except Exception:
            pass
    if raw is None:
        return None
    text = raw if isinstance(raw, str) else str(raw)
    if text == "" and role not in _VALUE_ROLES:
        return None
    return text


def _iter_cached_children(el) -> list:
    try:
        arr = el.GetCachedChildren()
    except Exception:
        return []
    if not arr:
        return []
    try:
        length = arr.Length
    except Exception:
        return []
    return [arr.GetElement(i) for i in range(length)]


def _resolve_control(handle):
    """Wrap a raw cached IUIAutomationElement lazily only when acting on it."""
    if handle is None:
        return None
    if hasattr(handle, "GetPattern"):
        return handle
    return _UIAControl.CreateControlFromElement(handle)


def _node_from_cached(
    el,
    *,
    depth: int,
    max_depth: int,
    budget: list[int],
    cut: list[bool],
    bounded_req=None,
    com_calls: list[int] | None = None,
) -> RawNode:
    try:
        role = _role_from_ct(el.CachedControlType)
        name = el.CachedName or ""
        aid = el.CachedAutomationId or ""
        is_password = bool(el.CachedIsPassword)
    except Exception:
        role, name, aid, is_password = "Unknown", "", "", False

    node = RawNode(
        role=role,
        name=name,
        aid=aid,
        value=_cached_value(el, role, name, is_password),
        rect=_cached_rect(el),
        is_password=is_password,
        handle=el,
    )

    if depth >= max_depth:
        # Avoid fetching further levels in bounded mode once depth limit is reached.
        if bounded_req is None and _iter_cached_children(el):
            cut[0] = True
        return node

    if bounded_req is not None and depth > 0:
        try:
            el = el.BuildUpdatedCache(bounded_req)
            if com_calls is not None:
                com_calls[0] += 1
        except Exception:
            return node

    children = _iter_cached_children(el)
    for child in children:
        if budget[0] <= 0:
            cut[0] = True
            break
        budget[0] -= 1
        node.children.append(
            _node_from_cached(
                child,
                depth=depth + 1,
                max_depth=max_depth,
                budget=budget,
                cut=cut,
                bounded_req=bounded_req,
                com_calls=com_calls,
            )
        )
    return node


_GWL_EXSTYLE = -20
_WS_EX_TOOLWINDOW = 0x00000080
_DWMWA_CLOAKED = 14


def _is_cloaked(hwnd: int) -> bool:
    try:
        cloaked = ctypes.c_int(0)
        hr = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            wt.HWND(hwnd),
            _DWMWA_CLOAKED,
            ctypes.byref(cloaked),
            ctypes.sizeof(cloaked),
        )
        return hr == 0 and cloaked.value != 0
    except Exception:
        return False


def _list_targets_win32() -> list[Target]:
    out: list[Target] = []
    hwnds: list[int] = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def _enum_cb(hwnd, _lparam):
        hwnds.append(int(hwnd))
        return True

    if not _user32.EnumWindows(_enum_cb, 0):
        return []

    title_buf = ctypes.create_unicode_buffer(512)
    for hwnd in hwnds:
        try:
            if not _user32.IsWindowVisible(hwnd):
                continue
            is_minimized = bool(_user32.IsIconic(hwnd))
            ex_style = _user32.GetWindowLongW(hwnd, _GWL_EXSTYLE)
            if (ex_style & _WS_EX_TOOLWINDOW) and not is_minimized:
                continue
            if not is_minimized and _is_cloaked(hwnd):
                continue
            length = _user32.GetWindowTextW(hwnd, title_buf, len(title_buf))
            if length <= 0:
                continue
            title = title_buf.value
            pid = wt.DWORD(0)
            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            process = _process_name(int(pid.value))
            out.append(
                Target(
                    backend=BACKEND,
                    ident=str(hwnd),
                    label=title,
                    detail=process,
                    note=_window_note(process),
                    guard=_guard(hwnd),
                )
            )
        except Exception:
            continue
    return out


def list_targets() -> list[Target]:
    try:
        targets = _list_targets_win32()
        if targets:
            return targets
    except Exception:
        pass
    return _list_targets_legacy()


def _list_targets_legacy() -> list[Target]:
    out: list[Target] = []
    for control in auto.GetRootControl().GetChildren():
        try:
            handle = control.NativeWindowHandle
            if not handle or _role(control) != "Window":
                continue
            if control.IsOffscreen and not _user32.IsIconic(handle):
                continue
            process = _process_name(control.ProcessId)
            out.append(
                Target(
                    backend=BACKEND,
                    ident=str(handle),
                    label=control.Name or "",
                    detail=process,
                    note=_window_note(process),
                    guard=_guard(handle),
                )
            )
        except Exception:
            continue
    return out


def _format_candidate(target: Target) -> str:
    proc = target.detail or "unknown"
    return f"{target.label} [{proc} hwnd:{target.ident}]"


def find(target: str) -> tuple[Target | None, list[Target], str]:
    """Match `target` against window titles, `hwnd:<id>`, or `process:<exe>`.

    Returns (match, all_candidates, reason). An ambiguous match is an error, not
    a coin flip: acting in the wrong window is exactly the class of mistake this
    skill exists to prevent. `reason` is "" when a match was found, so callers
    never have to handle a missing reason alongside a missing match.
    """
    raw = target.strip()
    targets = list_targets()
    lowered = raw.casefold()

    if lowered.startswith("hwnd:"):
        ident = raw[5:].strip()
        hits = [t for t in targets if t.ident == ident]
        if len(hits) == 1:
            return hits[0], hits, ""
        return None, [], "target_not_found"

    if lowered.startswith("process:"):
        proc_needle = raw[8:].strip().casefold()
        hits = [t for t in targets if t.detail.casefold() == proc_needle]
        if not hits:
            hits = [t for t in targets if proc_needle in t.detail.casefold()]
        if len(hits) == 1:
            return hits[0], hits, ""
        if len(hits) > 1:
            return None, hits, "target_ambiguous"
        return None, [], "target_not_found"

    exact = [t for t in targets if t.label.casefold() == lowered]
    if len(exact) == 1:
        return exact[0], exact, ""
    if len(exact) > 1:
        return None, exact, "target_ambiguous"

    partial = [
        t
        for t in targets
        if lowered in t.label.casefold() or (t.detail and lowered in t.detail.casefold())
    ]
    if not partial:
        return None, [], "target_not_found"
    if len(partial) > 1:
        return None, partial, "target_ambiguous"
    return partial[0], partial, ""


def _walk_legacy_benchmark(handle: int, *, max_depth: int, max_nodes: int):
    """Legacy per-property recursive walk preserved solely for Before-vs-After Eval."""
    control = auto.ControlFromHandle(handle)
    if control is None or not control.Exists(0, 0):
        return None, None
    walker_cut = [False]
    node = _node(control, budget=[max_nodes], cut=walker_cut)
    elements, truncation = annotate(
        node,
        max_depth=max_depth,
        max_nodes=max_nodes,
        danger_roles=DANGER_ROLES,
        is_dangerous=lambda n: is_dangerous(n.name, n.role),
        is_redacted=lambda n: is_secret(n.role, n.name, n.is_password),
    )
    return elements, truncation


def _walk(handle: int, *, max_depth: int, max_nodes: int, process_name: str = ""):
    """Walk the UIA tree using bulk COM cache when available, else bounded fallback."""
    t0 = time.perf_counter()
    walker_cut = [False]
    com_calls = [0]
    mode = "bulk_subtree"
    node: RawNode | None = None

    use_bounded = process_name.casefold() in LARGE_TREE_PROCESSES
    try:
        client = _uia_client()
        if not use_bounded:
            req = _create_cache_request(client, TREE_SCOPE_SUBTREE)
            root_el = client.ElementFromHandleBuildCache(handle, req)
            com_calls[0] = 1
            node = _node_from_cached(
                root_el,
                depth=0,
                max_depth=max_depth,
                budget=[max_nodes],
                cut=walker_cut,
            )
        else:
            mode = "bulk_bounded"
            req = _create_cache_request(client, TREE_SCOPE_ELEMENT_AND_CHILDREN)
            root_el = client.ElementFromHandleBuildCache(handle, req)
            com_calls[0] = 1
            node = _node_from_cached(
                root_el,
                depth=0,
                max_depth=max_depth,
                budget=[max_nodes],
                cut=walker_cut,
                bounded_req=req,
                com_calls=com_calls,
            )
    except Exception:
        node = None

    if node is None:
        mode = "legacy_fallback"
        control = auto.ControlFromHandle(handle)
        if control is None or not control.Exists(0, 0):
            return None, None
        walker_cut = [False]
        node = _node(control, budget=[max_nodes], cut=walker_cut)

    elements, truncation = annotate(
        node,
        max_depth=max_depth,
        max_nodes=max_nodes,
        danger_roles=DANGER_ROLES,
        is_dangerous=lambda n: is_dangerous(n.name, n.role),
        is_redacted=lambda n: is_secret(n.role, n.name, n.is_password),
    )
    if walker_cut[0]:
        from_walker = Truncation(nodes=True, max_nodes=max_nodes)
        truncation = truncation.merge(from_walker) if truncation else from_walker

    LAST_WALK_STATS.update(
        {
            "mode": mode,
            "com_calls": com_calls[0],
            "nodes": len(elements),
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 2),
        }
    )
    return elements, truncation


def read(target: str, *, max_depth: int, max_nodes: int):
    """Returns (target, elements, truncation, problem)."""
    found, candidates, reason = find(target)
    if found is None:
        return (
            None,
            None,
            None,
            error(reason, target=target, candidates=[_format_candidate(t) for t in candidates]),
        )
    if found.guard:
        return None, None, None, error(found.guard, target=found.label)
    elements, truncation = _walk(
        int(found.ident),
        max_depth=max_depth,
        max_nodes=max_nodes,
        process_name=found.detail,
    )
    if elements is None:
        return None, None, None, error("window_gone", target=found.label)
    _store_walk_cache(int(found.ident), elements, max_depth, max_nodes)
    return found, elements, truncation, None


def _parse_scroll_spec(spec: str | None) -> tuple[str, int] | None:
    if not spec:
        return "down", 3
    parts = spec.strip().casefold().split(":", 1)
    direction = parts[0]
    if direction not in ("up", "down", "left", "right"):
        return None
    if len(parts) == 1 or not parts[1]:
        return direction, 3
    try:
        steps = int(parts[1])
    except ValueError:
        return None
    if steps <= 0 or steps > 50:
        return None
    return direction, steps


def _perform(element, do: str, value: str | None) -> tuple[Verdict | None, bool]:
    """Run the action. Returns (error_verdict_or_None, used_positional_or_fallback)."""
    control = _resolve_control(element.node.handle if element.node else None)
    if control is None:
        return error("ref_not_found", ref=element.ref), False
    try:
        if do == "click":
            pattern = control.GetPattern(auto.PatternId.InvokePattern)
            if pattern is not None:
                pattern.Invoke()
                return None, False
            legacy = control.GetPattern(auto.PatternId.LegacyIAccessiblePattern)
            if legacy is not None:
                legacy.DoDefaultAction()
                return None, False
            # Last resort: real mouse movement onto the element's rectangle.
            # Positional, so the caller must not read the result as verified.
            control.Click(simulateMove=False)
            return None, True

        if do == "double_click":
            control.DoubleClick(simulateMove=False)
            return None, True

        if do == "right_click":
            control.RightClick(simulateMove=False)
            return None, True

        if do == "scroll":
            parsed = _parse_scroll_spec(value)
            if parsed is None:
                return error("invalid_scroll_spec", value=value), False
            direction, times = parsed
            if direction == "down":
                control.WheelDown(wheelTimes=times, waitTime=0.05)
            elif direction == "up":
                control.WheelUp(wheelTimes=times, waitTime=0.05)
            else:
                control.SetFocus()
                key_token = "{Left}" if direction == "left" else "{Right}"
                auto.SendKeys(key_token * times)
            return None, True

        if do == "fill":
            pattern = control.GetPattern(auto.PatternId.ValuePattern)
            if pattern is not None:
                if pattern.IsReadOnly:
                    return (
                        error("pattern_unsupported", do=do, role=element.role, read_only=True),
                        False,
                    )
                pattern.SetValue(value or "")
                return None, False
            control.SetFocus()
            clipboard.paste_text(value or "", replace=True)
            return None, True

        if do == "focus":
            control.SetFocus()
            return None, False

        if do == "select":
            pattern = control.GetPattern(auto.PatternId.SelectionItemPattern)
            if pattern is None:
                return error("pattern_unsupported", do=do, role=element.role), False
            pattern.Select()
            return None, False

        if do in ("check", "uncheck"):
            pattern = control.GetPattern(auto.PatternId.TogglePattern)
            if pattern is None:
                return error("pattern_unsupported", do=do, role=element.role), False
            desired = auto.ToggleState.On if do == "check" else auto.ToggleState.Off
            if pattern.ToggleState != desired:
                pattern.Toggle()
                time.sleep(0.05)
            return None, False

        return error("unknown_action", do=do), False
    except Exception as exc:
        return (
            error("action_failed", do=do, detail=f"{type(exc).__name__}: {exc}"),
            False,
        )


def _read_live_value(control) -> tuple[bool, str | None]:
    try:
        pattern = control.GetPattern(auto.PatternId.ValuePattern)
        if pattern is None:
            return False, None
        return True, pattern.Value
    except Exception:
        return False, None


def _read_live_toggle(control) -> tuple[bool, str | None]:
    try:
        pattern = control.GetPattern(auto.PatternId.TogglePattern)
        if pattern is None:
            return False, None
        label = _TOGGLE_STATE_LABELS.get(int(pattern.ToggleState))
        return (label in ("on", "off")), label
    except Exception:
        return False, None


def _verify_single_control(
    control, element, do: str, value: str | None
) -> Verdict | None:
    """Fast 1-COM-call targeted readback verification avoiding full-tree re-walk."""
    if control is None:
        return None
    if do == "fill":
        if element.redacted:
            return unverified("value_redacted", ref=element.ref)
        ok, live_val = _read_live_value(control)
        if not ok:
            return None
        element.value = live_val
        if live_val != (value or ""):
            return error("value_mismatch", expected=value, observed=live_val)
        return verified(ref=element.ref, value=live_val, via="targeted_readback")

    if do in ("check", "uncheck"):
        ok, live_state = _read_live_toggle(control)
        if not ok or live_state is None:
            return None
        element.value = live_state
        expected_state = "on" if do == "check" else "off"
        if live_state != expected_state:
            return error("state_mismatch", expected=expected_state, observed=live_state)
        return verified(ref=element.ref, value=live_state, via="targeted_readback")

    if do == "select":
        try:
            pattern = control.GetPattern(auto.PatternId.SelectionItemPattern)
            if pattern is not None and getattr(pattern, "IsSelected", None) is True:
                return verified(ref=element.ref, via="targeted_readback")
        except Exception:
            return None

    return None


def try_background_uia_click(
    hwnd: int,
    sx: int,
    sy: int,
    *,
    confirm: str | None = None,
    before_hook: Callable[[], object] | None = None,
) -> tuple[bool, Verdict | None, dict]:
    """Attempt zero-focus UIA ElementFromPoint pattern invoke before foreground swap."""
    if not hwnd or not _user32.IsWindow(int(hwnd)) or _user32.IsIconic(int(hwnd)):
        return False, None, {"reason": "invalid_hwnd"}
    pid_val = wt.DWORD()
    _user32.GetWindowThreadProcessId(int(hwnd), ctypes.byref(pid_val))
    target_pid = int(pid_val.value)
    if target_pid <= 0:
        return False, None, {"reason": "no_pid"}

    try:
        el = _uia_client().ElementFromPoint(wt.POINT(int(sx), int(sy)))
    except Exception:
        return False, None, {"reason": "hittest_failed"}
    if el is None:
        return False, None, {"reason": "no_element"}

    try:
        if int(el.CurrentProcessId) != target_pid:
            return False, None, {"reason": "cross_pid"}
        role = _role_from_ct(el.CurrentControlType)
        name = str(el.CurrentName or "")
    except Exception:
        return False, None, {"reason": "element_unreadable"}

    if is_dangerous(name, role):
        mismatch = check_confirm(confirm, name, name)
        if mismatch:
            return (
                False,
                error(mismatch, element=name, danger=True, via="bg_uia_hittest"),
                {},
            )

    if role not in _BG_INVOKE_ROLES:
        return False, None, {"reason": "non_invokable_role", "role": role}

    try:
        ctrl = _resolve_control(el)
    except Exception:
        return False, None, {"reason": "resolve_failed", "role": role}
    if ctrl is None:
        return False, None, {"reason": "resolve_none", "role": role}

    def _run_hook() -> object | None:
        return before_hook() if before_hook is not None else None

    try:
        if role == "CheckBox":
            tpat = ctrl.GetPattern(auto.PatternId.TogglePattern)
            if tpat is not None:
                before_res = _run_hook()
                tpat.Toggle()
                _WALK_CACHE.pop(int(hwnd), None)
                return True, None, {
                    "via": "bg_uia_invoke",
                    "pattern": "Toggle",
                    "role": role,
                    "name": name,
                    "before": before_res,
                }

        ipat = ctrl.GetPattern(auto.PatternId.InvokePattern)
        if ipat is not None:
            before_res = _run_hook()
            ipat.Invoke()
            _WALK_CACHE.pop(int(hwnd), None)
            return True, None, {
                "via": "bg_uia_invoke",
                "pattern": "Invoke",
                "role": role,
                "name": name,
                "before": before_res,
            }

        spat = ctrl.GetPattern(auto.PatternId.SelectionItemPattern)
        if spat is not None:
            before_res = _run_hook()
            spat.Select()
            _WALK_CACHE.pop(int(hwnd), None)
            return True, None, {
                "via": "bg_uia_invoke",
                "pattern": "Select",
                "role": role,
                "name": name,
                "before": before_res,
            }

        epat = ctrl.GetPattern(auto.PatternId.ExpandCollapsePattern)
        if epat is not None:
            before_res = _run_hook()
            if getattr(epat, "ExpandCollapseState", 0) == 0:
                epat.Expand()
            else:
                epat.Collapse()
            _WALK_CACHE.pop(int(hwnd), None)
            return True, None, {
                "via": "bg_uia_invoke",
                "pattern": "ExpandCollapse",
                "role": role,
                "name": name,
                "before": before_res,
            }
    except Exception:
        return False, None, {"reason": "pattern_invoke_failed", "role": role}

    return False, None, {"reason": "no_bg_pattern", "role": role}


def _act_once(
    found: Target,
    elements: list,
    ref: str,
    do: str,
    *,
    value: str | None = None,
    confirm: str | None = None,
    max_depth: int = 20,
    max_nodes: int = 400,
) -> Verdict:
    element, hits = resolve(elements, ref)
    if element is None:
        if not hits:
            return error("ref_not_found", ref=ref, target=found.label)
        return error("ref_ambiguous", ref=ref, candidates=[f"{h.role}:{h.name}" for h in hits])

    if element.danger or element.danger_unnameable:
        mismatch = check_confirm(confirm, element.name, element.ref)
        if mismatch:
            return error(
                mismatch,
                ref=element.ref,
                element=element.display_name,
                danger=element.danger,
            )

    # Re-check state: it may have changed between the walk above and now.
    guard = _guard(int(found.ident))
    if guard:
        return error(guard, target=found.label)

    try:
        control = _resolve_control(element.node.handle if element.node else None)
    except Exception:
        control = None
    before = fingerprint(elements)
    failure, fallback_flag = _perform(element, do, value)
    if failure is not None:
        return failure

    if do in ("click", "double_click", "right_click", "scroll"):
        _WALK_CACHE.pop(int(found.ident), None)

    if not fallback_flag and control is not None and do in ("fill", "check", "uncheck", "select"):
        targeted = _verify_single_control(control, element, do, value)
        if targeted is not None:
            return targeted

    after_elements, _after_truncation = _walk(
        int(found.ident),
        max_depth=max_depth,
        max_nodes=max_nodes,
        process_name=found.detail,
    )
    if after_elements is None:
        _WALK_CACHE.pop(int(found.ident), None)
        return unverified("unverifiable_after_action", ref=ref, detail="window_gone")
    _store_walk_cache(int(found.ident), after_elements, max_depth, max_nodes)

    if do == "fill" and fallback_flag:
        return verify(
            do,
            ref,
            value,
            before,
            after_elements,
            redacted=element.redacted,
            clipboard_paste=True,
        )

    if fallback_flag:
        return unverified("synthetic_input", ref=ref, detail=f"{do} fallback")

    return verify(do, ref, value, before, after_elements, redacted=element.redacted)


def act(
    target: str,
    ref: str,
    do: str,
    *,
    value: str | None = None,
    confirm: str | None = None,
    max_depth: int = 20,
    max_nodes: int = 400,
) -> Verdict:
    """Resolve, authorise, act and verify -- all inside this one call.

    Uses short-lived handle caching when read() was called moments earlier, falling
    back to a fresh walk whenever the cache is absent, stale, or moved.
    """
    found, candidates, reason = find(target)
    if found is None:
        return error(reason, target=target, candidates=[_format_candidate(t) for t in candidates])
    if found.guard:
        return error(found.guard, target=found.label)
    hwnd = int(found.ident)
    elements = _get_cached_elements(hwnd, ref, max_depth=max_depth, max_nodes=max_nodes)
    if elements is None:
        elements, _trunc = _walk(
            hwnd,
            max_depth=max_depth,
            max_nodes=max_nodes,
            process_name=found.detail,
        )
        if elements is None:
            return error("window_gone", target=found.label)
        _store_walk_cache(hwnd, elements, max_depth, max_nodes)
    return _act_once(
        found,
        elements,
        ref,
        do,
        value=value,
        confirm=confirm,
        max_depth=max_depth,
        max_nodes=max_nodes,
    )


def act_batch(
    target: str,
    steps: list[dict],
    *,
    max_depth: int = 20,
    max_nodes: int = 400,
) -> Verdict:
    """Run multiple steps sequentially with per-step fresh resolve, danger gate, and fail-fast."""
    if not isinstance(steps, list) or not steps:
        return error("invalid_batch", detail="steps must be a non-empty list")

    found, candidates, reason = find(target)
    if found is None:
        return error(reason, target=target, candidates=[_format_candidate(t) for t in candidates])
    if found.guard:
        return error(found.guard, target=found.label)

    completed: list[dict] = []
    any_unverified = False
    for idx, step in enumerate(steps):
        if not isinstance(step, dict) or not step.get("ref") or not step.get("do"):
            return error(
                "invalid_batch_step",
                stopped_at_step=idx,
                completed_steps=len(completed),
                completed=completed,
            )
        elements = _get_cached_elements(
            int(found.ident), step["ref"], max_depth=max_depth, max_nodes=max_nodes
        )
        if elements is None:
            elements, _trunc = _walk(
                int(found.ident),
                max_depth=max_depth,
                max_nodes=max_nodes,
                process_name=found.detail,
            )
            if elements is None:
                return error(
                    "window_gone",
                    target=found.label,
                    stopped_at_step=idx,
                    completed_steps=len(completed),
                    completed=completed,
                )
            _store_walk_cache(int(found.ident), elements, max_depth, max_nodes)
        step_verdict = _act_once(
            found,
            elements,
            step["ref"],
            step["do"],
            value=step.get("value"),
            confirm=step.get("confirm"),
            max_depth=max_depth,
            max_nodes=max_nodes,
        )
        if step_verdict.status == "error":
            return error(
                step_verdict.reason or "step_failed",
                stopped_at_step=idx,
                completed_steps=len(completed),
                completed=completed,
                **step_verdict.observed,
            )
        if step_verdict.status == "unverified":
            any_unverified = True
        completed.append(
            {
                "step": idx,
                "ref": step["ref"],
                "do": step["do"],
                "status": step_verdict.status,
                "reason": step_verdict.reason,
            }
        )

    if any_unverified:
        return unverified(
            "batch_partially_unverified",
            completed_steps=len(completed),
            steps=completed,
        )
    return verified(completed_steps=len(completed), steps=completed)


def _bring_foreground(hwnd: int) -> None:
    try:
        if _user32.IsIconic(hwnd):
            _user32.ShowWindow(hwnd, 9)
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
            _user32.ShowWindow(hwnd, 5)
            _user32.SetForegroundWindow(hwnd)
            _user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
            _user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
        finally:
            if attached:
                _user32.AttachThreadInput(cur_tid, fg_tid, False)
    except Exception:
        pass


_APP_ALIASES: dict[str, tuple[str, ...]] = {
    "gemini": ("Gemini", "Gemini Desktop", "Gemini.exe"),
    "gemini desktop": ("Gemini", "Gemini Desktop", "Gemini.exe"),
    "wechat": ("微信", "WeChat", "Weixin.exe", "WeChat.exe"),
    "微信": ("微信", "WeChat", "Weixin.exe", "WeChat.exe"),
    "word": ("Word", "WINWORD.EXE"),
    "excel": ("Excel", "EXCEL.EXE"),
    "obsidian": ("Obsidian", "Obsidian.exe"),
    "notepad": ("记事本", "Notepad", "notepad.exe"),
    "记事本": ("记事本", "Notepad", "notepad.exe"),
    "edge": ("Microsoft Edge", "msedge.exe"),
    "chrome": ("Google Chrome", "chrome.exe"),
}

_START_APPS_CACHE_TTL_SEC = 60.0
_START_APPS_CACHE: tuple[float, list[dict[str, str]]] = (0.0, [])


def _list_start_apps(force_refresh: bool = False) -> list[dict[str, str]]:
    """Query Windows Start Menu apps via Get-StartApps with short in-process caching."""
    global _START_APPS_CACHE
    now = time.monotonic()
    cached_at, cached_items = _START_APPS_CACHE
    if not force_refresh and cached_items and (now - cached_at) < _START_APPS_CACHE_TTL_SEC:
        return list(cached_items)

    ps_cmd = (
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
        "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=10,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"Get-StartApps exited {proc.returncode}")

    raw = (proc.stdout or "").strip()
    if not raw:
        items: list[dict[str, str]] = []
    else:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            parsed = [parsed]
        items = [
            {
                "Name": str(entry.get("Name") or "").strip(),
                "AppID": str(entry.get("AppID") or "").strip(),
            }
            for entry in (parsed or [])
            if isinstance(entry, dict) and entry.get("Name") and entry.get("AppID")
        ]
    _START_APPS_CACHE = (now, items)
    return list(items)


def _find_running_app(app: str, candidates_hints: tuple[str, ...]) -> Target | None:
    """Check if `app` or any of its process/title aliases is already running."""
    probes: list[str] = [app]
    for hint in candidates_hints:
        if hint.casefold().endswith(".exe"):
            probes.append(f"process:{hint}")
        probes.append(hint)
    seen: set[str] = set()
    for probe in probes:
        key = probe.casefold()
        if key in seen:
            continue
        seen.add(key)
        found, _cands, _reason = find(probe)
        if found is not None:
            return found
    return None


def launch_app(app: str, *, wait_sec: float = 10.0) -> Verdict:
    """Launch a Windows desktop application by name/alias/exe path, or wake it if running."""
    query = (app or "").strip()
    if not query:
        return error("invalid_app_name", app=app)
    if is_denied_app_name(query):
        return error("denied_process", app=query)

    alias_hints = _APP_ALIASES.get(query.casefold(), ())
    running = _find_running_app(query, alias_hints)
    if running is not None:
        if is_denied_process(running.detail) or is_denied_app_name(running.label):
            return error("denied_process", app=query, process=running.detail)
        restore_verdict = restore_window(f"hwnd:{running.ident}")
        if restore_verdict.status == "error":
            return restore_verdict
        return verified(
            already_running=True,
            target=running.label,
            hwnd=int(running.ident),
            process=running.detail,
            target_hint=f"hwnd:{running.ident}",
        )

    before_hwnds = {t.ident for t in list_targets()}
    matched_name = query
    app_id = ""
    wait_probes: list[str] = [query, *alias_hints]

    app_path = Path(query)
    if query.casefold().endswith(".exe") and app_path.is_file():
        app_id = str(app_path)
        matched_name = app_path.stem
        wait_probes.insert(0, f"process:{app_path.name}")
        subprocess.Popen([str(app_path)], close_fds=True)
    else:
        try:
            start_apps = _list_start_apps()
        except Exception as exc:
            return error("start_apps_failed", app=query, detail=f"{type(exc).__name__}: {exc}")

        q_cf = query.casefold()
        alias_cfs = [h.casefold() for h in alias_hints if not h.casefold().endswith(".exe")]

        exact = [entry for entry in start_apps if entry["Name"].casefold() == q_cf]
        if not exact and alias_cfs:
            exact = [entry for entry in start_apps if entry["Name"].casefold() in alias_cfs]

        if len(exact) == 1:
            matched = exact[0]
        elif len(exact) > 1:
            return error(
                "app_ambiguous",
                app=query,
                candidates=[entry["Name"] for entry in exact[:10]],
            )
        else:
            substr = [entry for entry in start_apps if q_cf in entry["Name"].casefold()]
            if not substr and alias_cfs:
                substr = [
                    entry
                    for entry in start_apps
                    if any(alias in entry["Name"].casefold() for alias in alias_cfs)
                ]
            if not substr:
                return error("app_not_found", app=query)
            if len(substr) > 1:
                return error(
                    "app_ambiguous",
                    app=query,
                    candidates=[entry["Name"] for entry in substr[:10]],
                )
            matched = substr[0]

        matched_name = matched["Name"]
        app_id = matched["AppID"]
        if is_denied_app_name(matched_name) or is_denied_app_name(app_id):
            return error("denied_process", app=query, matched=matched_name)

        wait_probes.insert(0, matched_name)
        if app_id.casefold().endswith(".exe"):
            exe_name = app_id.replace("\\", "/").rsplit("/", 1)[-1]
            wait_probes.insert(0, f"process:{exe_name}")

        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app_id}"], close_fds=True)

    clamped_wait = max(1.0, min(float(wait_sec), 30.0))
    deadline = time.monotonic() + clamped_wait
    alias_tuples = tuple(wait_probes)

    while time.monotonic() < deadline:
        current_targets = list_targets()
        found = _find_running_app(matched_name, alias_tuples)
        if found is None:
            for t in current_targets:
                if t.ident not in before_hwnds and not is_denied_process(t.detail):
                    label_cf = t.label.casefold()
                    proc_cf = t.detail.casefold()
                    if any(
                        p.casefold().removeprefix("process:") in (label_cf, proc_cf)
                        or p.casefold() in label_cf
                        for p in alias_tuples
                    ):
                        found = t
                        break
        if found is not None:
            if is_denied_process(found.detail) or is_denied_app_name(found.label):
                return error("denied_process", app=query, process=found.detail)
            hwnd = int(found.ident)
            _bring_foreground(hwnd)
            return verified(
                already_running=False,
                launched=matched_name,
                app_id=app_id,
                target=found.label,
                hwnd=hwnd,
                process=found.detail,
                target_hint=f"hwnd:{found.ident}",
            )
        time.sleep(0.3)

    return unverified(
        "launch_timeout",
        launched=matched_name,
        app_id=app_id,
        wait_sec=clamped_wait,
    )


def restore_window(target: str) -> Verdict:
    """Restore a minimized window and bring it to the foreground."""
    found, candidates, reason = find(target)
    if found is None:
        return error(reason, target=target, candidates=[_format_candidate(t) for t in candidates])
    hwnd = int(found.ident)
    _user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    _bring_foreground(hwnd)
    time.sleep(0.08)
    guard = _guard(hwnd)
    if guard:
        return error(guard, target=found.label)
    return verified(target=found.label, hwnd=hwnd, process=found.detail)


def _window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    rect = wt.RECT()
    try:
        dwmapi = ctypes.windll.dwmapi
        hr = dwmapi.DwmGetWindowAttribute(
            wt.HWND(int(hwnd)),
            ctypes.c_uint(9),  # DWMWA_EXTENDED_FRAME_BOUNDS
            ctypes.byref(rect),
            ctypes.sizeof(rect),
        )
        if hr == 0 and (rect.right - rect.left) >= MIN_DIM and (rect.bottom - rect.top) >= MIN_DIM:
            return int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)
    except Exception:
        pass
    if not _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    return int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)


def _grab_bbox(bbox: tuple[int, int, int, int], all_screens: bool = True):
    from PIL import ImageGrab

    return ImageGrab.grab(bbox=bbox, all_screens=all_screens)


def screenshot(
    target: str,
    *,
    out_path: str | None = None,
    max_width: int = 1280,
    bring_to_front: bool = False,
) -> Verdict:
    """Capture an on-demand cropped screenshot of a native window silently by default."""
    found, candidates, reason = find(target)
    if found is None:
        return error(reason, target=target, candidates=[_format_candidate(t) for t in candidates])
    if found.guard:
        return error(found.guard, target=found.label)

    hwnd = int(found.ident)
    if bring_to_front:
        _bring_foreground(hwnd)
        time.sleep(0.1)

    rect = _window_rect(hwnd)
    if rect is None or (rect[2] - rect[0]) < MIN_DIM or (rect[3] - rect[1]) < MIN_DIM:
        return error("window_degenerate", target=found.label)

    from .. import vision

    cx = int((rect[0] + rect[2]) // 2)
    cy = int((rect[1] + rect[3]) // 2)
    img = None
    if not bring_to_front and _user32.IsWindow(hwnd) and vision._get_foreground_hwnd() != hwnd:
        img = vision._print_window(hwnd, rect)
    elif vision._is_occluded(hwnd, cx, cy):
        img = vision._print_window(hwnd, rect)
    if img is None:
        img = _grab_bbox(bbox=rect, all_screens=True)
    if max_width > 0 and img.width > max_width:
        from PIL import Image

        new_h = max(1, round(img.height * (max_width / img.width)))
        img = img.resize((max_width, new_h), Image.Resampling.LANCZOS)

    if out_path:
        dest = Path(out_path)
    else:
        shots_dir = Path(tempfile.gettempdir()) / "computer-use-lite" / "shots"
        shots_dir.mkdir(parents=True, exist_ok=True)
        dest = shots_dir / f"shot_{hwnd}_{int(time.time() * 1000)}.png"
    dest.parent.mkdir(parents=True, exist_ok=True)
    img.save(dest, format="PNG")
    return verified(
        path=str(dest),
        width=img.width,
        height=img.height,
        target=found.label,
        process=found.detail,
        silent_background=not bring_to_front,
    )


def keys(target: str, send: str) -> Verdict:
    """Send keystrokes to a window.

    Always `unverified`: synthetic input has no observable contract, and
    claiming otherwise would be a lie.
    """
    found, _candidates, reason = find(target)
    if found is None:
        return error(reason, target=target)
    if found.guard:
        return error(found.guard, target=found.label)

    # Keystrokes go to whatever has focus, so the danger gate has to be applied
    # to the focused control -- `--send "{Enter}"` on a focused submit button is
    # a submit, however it was spelled.
    try:
        focused = auto.GetFocusedControl()
        if focused is not None:
            role, name = _role(focused), focused.Name or ""
            is_pw = bool(focused.IsPassword)
            if is_secret(role, name, is_pw):
                return error("focused_element_is_secret", element="[redacted]")
            if is_dangerous(name, role):
                return error("danger_requires_confirm", element=name, via="keys")
    except Exception:
        pass

    try:
        _user32.SetForegroundWindow(int(found.ident))
        auto.SendKeys(send)
    except Exception as exc:
        return error("action_failed", do="keys", detail=f"{type(exc).__name__}: {exc}")
    return unverified("synthetic_input")
