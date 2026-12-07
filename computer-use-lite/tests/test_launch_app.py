"""Unit tests for native.launch_app and MCP launch_app integration (fully mocked)."""

from __future__ import annotations

import json
import subprocess

from cu.backends import native
from cu.gate import is_denied_app_name
from cu.model import Target, verified


def test_is_denied_app_name_matches_stems_and_paths():
    assert is_denied_app_name("1password") is True
    assert is_denied_app_name("Bitwarden.exe") is True
    assert is_denied_app_name(r"C:\Apps\KeePassXC\KeePassXC.exe") is True
    assert is_denied_app_name("LockApp") is True
    assert is_denied_app_name("Gemini") is False
    assert is_denied_app_name("微信") is False


def test_launch_app_denies_sensitive_apps(monkeypatch):
    monkeypatch.setattr(native, "list_targets", lambda: [])
    v = native.launch_app("1password")
    assert v.status == "error"
    assert v.reason == "denied_process"

    v2 = native.launch_app("")
    assert v2.status == "error"
    assert v2.reason == "invalid_app_name"


def test_launch_app_wakes_already_running_window_without_spawning(monkeypatch):
    win = Target(backend="native", ident="396400", label="Gemini", detail="Gemini.exe")
    monkeypatch.setattr(native, "find", lambda probe: (win, [win], "") if "Gemini" in probe else (None, [], "target_not_found"))
    monkeypatch.setattr(native, "restore_window", lambda t: verified(target="Gemini", hwnd=396400))

    called = {"popen": False}
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: called.__setitem__("popen", True))

    v = native.launch_app("gemini")
    assert v.status == "verified"
    assert v.observed["already_running"] is True
    assert v.observed["hwnd"] == 396400
    assert v.observed["process"] == "Gemini.exe"
    assert called["popen"] is False


def test_launch_app_launches_via_start_apps_and_polls_ready(monkeypatch):
    monkeypatch.setattr(native, "find", lambda probe: (None, [], "target_not_found"))
    monkeypatch.setattr(
        native,
        "_list_start_apps",
        lambda force_refresh=False: [
            {"Name": "Gemini", "AppID": "com.google.gemini.windows"},
            {"Name": "Obsidian", "AppID": "md.obsidian"},
        ],
    )

    spawned: list[list[str]] = []

    class _DummyProc:
        pass

    def fake_popen(cmd, **kw):
        spawned.append(list(cmd))
        return _DummyProc()

    monkeypatch.setattr(subprocess, "Popen", fake_popen)

    win = Target(backend="native", ident="8888", label="Gemini", detail="Gemini.exe")
    calls = {"n": 0}

    def fake_list_targets():
        calls["n"] += 1
        return [] if calls["n"] < 2 else [win]

    monkeypatch.setattr(native, "list_targets", fake_list_targets)
    monkeypatch.setattr(native, "_bring_foreground", lambda hwnd: None)
    monkeypatch.setattr(native.time, "sleep", lambda s: None)

    v = native.launch_app("Gemini", wait_sec=5.0)
    assert v.status == "verified"
    assert v.observed["already_running"] is False
    assert v.observed["app_id"] == "com.google.gemini.windows"
    assert v.observed["hwnd"] == 8888
    assert spawned == [["explorer.exe", r"shell:AppsFolder\com.google.gemini.windows"]]


def test_launch_app_handles_ambiguous_not_found_and_timeout(monkeypatch):
    monkeypatch.setattr(native, "find", lambda probe: (None, [], "target_not_found"))
    monkeypatch.setattr(
        native,
        "_list_start_apps",
        lambda force_refresh=False: [
            {"Name": "微信", "AppID": r"D:\WeChat\Weixin.exe"},
            {"Name": "微信输入法", "AppID": "wetype"},
        ],
    )

    v_amb = native.launch_app("微信工具")
    assert v_amb.status == "error" and v_amb.reason == "app_not_found"

    # Substring hitting multiple StartApps when alias/exact doesn't narrow
    monkeypatch.setattr(
        native,
        "_list_start_apps",
        lambda force_refresh=False: [
            {"Name": "Custom App One", "AppID": "app.1"},
            {"Name": "Custom App Two", "AppID": "app.2"},
        ],
    )
    v_multi = native.launch_app("Custom App")
    assert v_multi.status == "error" and v_multi.reason == "app_ambiguous"
    assert v_multi.observed["candidates"] == ["Custom App One", "Custom App Two"]

    # Single match but window never shows up before timeout
    monkeypatch.setattr(
        native,
        "_list_start_apps",
        lambda force_refresh=False: [{"Name": "SoloApp", "AppID": "solo.id"}],
    )
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: object())
    monkeypatch.setattr(native, "list_targets", lambda: [])
    ticks = iter([0.0, 0.2, 2.0])
    monkeypatch.setattr(native.time, "monotonic", lambda: next(ticks, 5.0))
    monkeypatch.setattr(native.time, "sleep", lambda s: None)

    v_timeout = native.launch_app("SoloApp", wait_sec=1.0)
    assert v_timeout.status == "unverified"
    assert v_timeout.reason == "launch_timeout"


def test_mcp_launch_app_forwards(monkeypatch):
    from cu import mcp_server

    monkeypatch.setattr(
        mcp_server.native,
        "launch_app",
        lambda app, wait_sec=10.0: verified(already_running=True, target=app, hwnd=123),
    )
    res = json.loads(mcp_server.launch_app("Gemini", wait_sec=8.0))
    assert res["status"] == "verified"
    assert res["observed"]["target"] == "Gemini"
    assert res["observed"]["hwnd"] == 123
