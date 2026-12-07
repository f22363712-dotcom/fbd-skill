"""Slice 1 gate: `cu windows` is native-only by default and never triggers Edge."""

from __future__ import annotations

import argparse
import json

from cu.__main__ import _verb_windows
from cu import backends
from cu.model import Target


def test_windows_default_never_touches_web_backend(monkeypatch, capsys):
    native_win = Target(backend="native", ident="101", label="记事本", detail="notepad.exe")
    monkeypatch.setattr(backends.native, "list_targets", lambda: [native_win])

    def explode_running():
        raise AssertionError("web.running() must not be called by default `cu windows`")

    def explode_list():
        raise AssertionError("web.list_targets() must not be called by default `cu windows`")

    monkeypatch.setattr(backends.web, "running", explode_running)
    monkeypatch.setattr(backends.web, "list_targets", explode_list)

    code = _verb_windows(argparse.Namespace(json=True, include_web=False))
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert len(payload["native"]) == 1
    assert payload["native"][0]["label"] == "记事本"
    assert payload["web"] == []
    assert payload["web_error"] is None


def test_windows_include_web_never_launches_stopped_browser(monkeypatch, capsys):
    monkeypatch.setattr(backends.native, "list_targets", lambda: [])
    monkeypatch.setattr(backends.web, "running", lambda: False)
    monkeypatch.setattr(
        backends.web,
        "list_targets",
        lambda: (_ for _ in ()).throw(AssertionError("must not start browser when not running")),
    )

    code = _verb_windows(argparse.Namespace(json=False, include_web=True))
    assert code == 0
    out = capsys.readouterr().out
    assert "native (0)" in out
    assert "web (0)" in out


def test_windows_include_web_reads_when_browser_already_running(monkeypatch, capsys):
    monkeypatch.setattr(backends.native, "list_targets", lambda: [])
    monkeypatch.setattr(backends.web, "running", lambda: True)
    web_tab = Target(backend="web", ident="https://example.com", label="Example", detail="https://example.com")
    monkeypatch.setattr(backends.web, "list_targets", lambda: ([web_tab], None))

    code = _verb_windows(argparse.Namespace(json=True, include_web=True))
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert len(payload["web"]) == 1
    assert payload["web"][0]["label"] == "Example"
