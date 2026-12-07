"""Slice 4 tests: persistent local MCP server tools & real stdio JSON-RPC handshake."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from cu.model import Element, Target, Truncation, verified

ROOT = Path(__file__).resolve().parent.parent


def test_mcp_tools_use_native_only_and_return_clear_results(monkeypatch):
    from cu import mcp_server

    win = Target(backend="native", ident="100", label="记事本", detail="notepad.exe")
    monkeypatch.setattr(mcp_server.native, "list_targets", lambda: [win])
    monkeypatch.setattr(mcp_server.native, "restore_window", lambda t: verified(target=t, hwnd=100))

    el = Element(
        ref="abc123456789",
        role="Button",
        name="保存",
        value=None,
        rect=(0, 0, 50, 20),
        depth=1,
        confidence="anchored",
    )
    monkeypatch.setattr(
        mcp_server.native,
        "read",
        lambda target, max_depth, max_nodes: (win, [el], None, None),
    )
    monkeypatch.setattr(
        mcp_server.native,
        "act",
        lambda *a, **kw: verified(ref="abc123456789"),
    )
    monkeypatch.setattr(
        mcp_server.native,
        "act_batch",
        lambda *a, **kw: verified(completed_steps=2),
    )
    monkeypatch.setattr(
        mcp_server.native,
        "keys",
        lambda target, send: verified(sent=send),
    )
    monkeypatch.setattr(
        mcp_server.native,
        "screenshot",
        lambda target, max_width=1280, bring_to_front=False: verified(
            path="C:\\temp\\shot.png", width=800, height=600
        ),
    )

    wins = json.loads(mcp_server.list_windows())
    assert wins["count"] == 1
    assert wins["windows"][0]["label"] == "记事本"

    res = json.loads(mcp_server.restore_window("记事本"))
    assert res["status"] == "verified"

    read_out = mcp_server.read_window("记事本")
    assert "[target]" in read_out
    assert "abc123456789" in read_out

    act_out = json.loads(mcp_server.act_element("记事本", "abc123456789", "click"))
    assert act_out["status"] == "verified"

    batch_out = json.loads(mcp_server.act_batch("记事本", [{"ref": "abc123456789", "do": "click"}]))
    assert batch_out["status"] == "verified"

    keys_out = json.loads(mcp_server.send_keys("记事本", "{Ctrl}s"))
    assert keys_out["status"] == "verified"

    shot_out = json.loads(mcp_server.screenshot_window("记事本"))
    assert shot_out["status"] == "verified"
    assert shot_out["observed"]["path"] == "C:\\temp\\shot.png"

    stats_out = json.loads(mcp_server.eval_stats())
    assert "last_walk" in stats_out
    assert "server_uptime_sec" in stats_out


def test_mcp_v2_vision_tools_forward_to_vision_module(monkeypatch):
    from cu import mcp_server

    seen_observe = {}

    def _fake_obs(target, ocr=True, annotate=True, max_width=1280, bring_to_front=False):
        seen_observe["bring_to_front"] = bring_to_front
        return verified(screenshot_id="snap_1", ocr_count=3)

    monkeypatch.setattr(mcp_server.vision, "observe", _fake_obs)
    monkeypatch.setattr(
        mcp_server.vision,
        "zoom",
        lambda screenshot_id, x0, y0, x1, y1: verified(path="C:\\temp\\zoom.png"),
    )
    monkeypatch.setattr(
        mcp_server.vision,
        "act",
        lambda *a, **kw: verified(via="visual_diff", after_screenshot_id="snap_2"),
    )
    monkeypatch.setattr(
        mcp_server.vision,
        "act_batch",
        lambda *a, **kw: verified(completed_steps=2, after_screenshot_id="snap_3"),
    )
    monkeypatch.setattr(
        mcp_server.fast_loop,
        "run_plan",
        lambda *a, **kw: verified(via="fast_loop", completed_steps=3, total_ms=42.0),
    )

    obs = json.loads(mcp_server.vision_observe("微信"))
    assert obs["status"] == "verified" and obs["observed"]["screenshot_id"] == "snap_1"
    assert seen_observe["bring_to_front"] is False

    zm = json.loads(mcp_server.vision_zoom("snap_1", 10, 10, 100, 100))
    assert zm["status"] == "verified" and zm["observed"]["path"] == "C:\\temp\\zoom.png"

    va = json.loads(mcp_server.vision_act("snap_1", "click", ocr_id=1))
    assert va["status"] == "verified" and va["observed"]["after_screenshot_id"] == "snap_2"

    vab = json.loads(mcp_server.vision_act_batch("snap_1", [{"do": "click", "x": 10, "y": 10}]))
    assert vab["status"] == "verified" and vab["observed"]["after_screenshot_id"] == "snap_3"

    vfr = json.loads(mcp_server.vision_fast_run("微信", [{"do": "wait_text", "match": "发送"}]))
    assert vfr["status"] == "verified" and vfr["observed"]["via"] == "fast_loop"


def test_mcp_read_window_surfaces_truncation_and_filter(monkeypatch):
    from cu import mcp_server

    win = Target(backend="native", ident="100", label="Excel", detail="excel.exe")
    elems = [
        Element(ref="r1", role="Edit", name="搜索", value="", rect=None, depth=1, confidence="anchored"),
        Element(ref="r2", role="Button", name="导出", value=None, rect=None, depth=1, confidence="anchored"),
    ]
    monkeypatch.setattr(
        mcp_server.native,
        "read",
        lambda target, max_depth, max_nodes: (
            win,
            elems,
            Truncation(nodes=True, max_nodes=400),
            None,
        ),
    )
    filtered = mcp_server.read_window("Excel", filter="导出")
    assert "导出" in filtered
    assert "搜索" not in filtered
    assert "[truncated:" in filtered


def test_mcp_stdio_handshake_lists_all_8_tools():
    payload = (
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "pytest", "version": "1.0"},
                },
            }
        )
        + "\n"
        + json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
        + "\n"
        + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        + "\n"
    )
    proc = subprocess.run(
        [sys.executable, "-m", "cu.mcp_server"],
        cwd=str(ROOT),
        input=payload,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    responses = [
        json.loads(line) for line in proc.stdout.splitlines() if line.strip().startswith("{")
    ]
    tools_resp = next((r for r in responses if r.get("id") == 2), None)
    assert tools_resp is not None
    names = {t["name"] for t in tools_resp["result"]["tools"]}
    assert names == {
        "list_windows",
        "restore_window",
        "launch_app",
        "read_window",
        "act_element",
        "act_batch",
        "send_keys",
        "screenshot_window",
        "eval_stats",
        "vision_observe",
        "vision_zoom",
        "vision_act",
        "vision_act_batch",
        "vision_fast_run",
    }
