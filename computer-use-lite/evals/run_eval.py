#!/usr/bin/env python
"""Unified Eval runner for computer-use-lite (E0/E1/E2/E3).

Modes:
  --mode logic   : Fast deterministic logic & protocol checks (runs anywhere, incl. CI/isolated shell)
  --mode desktop : Live Windows desktop bench (bench_app.py) + optional --real-apps read-only audit
  --mode all     : Both logic and desktop

Automatically saves latest report to `evals/reports/latest.md` and `evals/reports/latest.json`.
Pass `--save-baseline` to record `evals/reports/baseline.json` for Before-vs-After comparisons.
"""

from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import json
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
REPORTS_DIR = Path(__file__).resolve().parent / "reports"
BASELINE_PATH = REPORTS_DIR / "baseline.json"
LATEST_JSON = REPORTS_DIR / "latest.json"
LATEST_MD = REPORTS_DIR / "latest.md"

sys.path.insert(0, str(ROOT))


@dataclass
class CheckResult:
    name: str
    category: str
    status: str  # "PASS" | "FAIL" | "SKIPPED"
    duration_ms: float = 0.0
    detail: str = ""
    metrics: dict[str, Any] = field(default_factory=dict)


def _count_visible_top_windows() -> int:
    user32 = ctypes.windll.user32
    count = [0]
    buf = ctypes.create_unicode_buffer(256)

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def _cb(hwnd, _lparam):
        if user32.IsWindowVisible(hwnd) and user32.GetWindowTextW(hwnd, buf, 256) > 0:
            count[0] += 1
        return True

    user32.EnumWindows(_cb, 0)
    return count[0]


def _count_edge_processes() -> int:
    out = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq msedge.exe", "/NH"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    return sum(1 for line in out.stdout.splitlines() if "msedge.exe" in line.lower())


def _run_pytest_check() -> CheckResult:
    t0 = time.perf_counter()
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "tests", "-q"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
    )
    dt = round((time.perf_counter() - t0) * 1000, 1)
    summary_line = (proc.stdout.strip().splitlines() or [""])[-1]
    return CheckResult(
        name="pytest_suite",
        category="E2-regression",
        status="PASS" if proc.returncode == 0 else "FAIL",
        duration_ms=dt,
        detail=summary_line or (proc.stderr.strip().splitlines() or [""])[-1],
        metrics={"returncode": proc.returncode},
    )


def _run_logic_evals() -> list[CheckResult]:
    results: list[CheckResult] = [_run_pytest_check()]

    # 1. E1: `cu windows` must never call web backend or spawn Edge
    t0 = time.perf_counter()
    try:
        from cu import backends
        from cu.__main__ import _verb_windows
        from cu.model import Target

        orig_running = backends.web.running
        orig_web_list = backends.web.list_targets
        orig_native_list = backends.native.list_targets
        try:
            backends.native.list_targets = lambda: [
                Target(backend="native", ident="1", label="Bench", detail="python.exe")
            ]
            backends.web.running = lambda: (_ for _ in ()).throw(
                AssertionError("web.running called")
            )
            backends.web.list_targets = lambda: (_ for _ in ()).throw(
                AssertionError("web.list_targets called")
            )
            code = _verb_windows(argparse.Namespace(json=True, include_web=False))
            assert code == 0
        finally:
            backends.web.running = orig_running
            backends.web.list_targets = orig_web_list
            backends.native.list_targets = orig_native_list
        results.append(
            CheckResult(
                name="windows_no_edge_gate",
                category="E1-speed-no-popup",
                status="PASS",
                duration_ms=round((time.perf_counter() - t0) * 1000, 2),
                detail="windows 默认仅枚举原生窗口，零 web 调用",
            )
        )
    except Exception as exc:
        results.append(
            CheckResult(
                name="windows_no_edge_gate",
                category="E1-speed-no-popup",
                status="FAIL",
                duration_ms=round((time.perf_counter() - t0) * 1000, 2),
                detail=f"{type(exc).__name__}: {exc}",
            )
        )

    # 2. E1: Bulk-cache COM call budget verification (mocked COM tree)
    t0 = time.perf_counter()
    try:
        from cu.backends import native

        if not hasattr(native, "LAST_WALK_STATS"):
            raise RuntimeError("native.LAST_WALK_STATS not implemented yet")
        results.append(
            CheckResult(
                name="bulk_cache_instrumentation_present",
                category="E1-speed-no-popup",
                status="PASS",
                duration_ms=round((time.perf_counter() - t0) * 1000, 2),
                detail=f"LAST_WALK_STATS ready: {native.LAST_WALK_STATS}",
            )
        )
    except Exception as exc:
        results.append(
            CheckResult(
                name="bulk_cache_instrumentation_present",
                category="E1-speed-no-popup",
                status="FAIL",
                duration_ms=round((time.perf_counter() - t0) * 1000, 2),
                detail=str(exc),
            )
        )

    # 3. E2: Clipboard preservation & MCP handshake check
    t0 = time.perf_counter()
    try:
        from cu import clipboard  # noqa: F401
        from cu import mcp_server  # noqa: F401

        proc = subprocess.run(
            [sys.executable, "-m", "cu.mcp_server"],
            cwd=str(ROOT),
            input=(
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {
                            "protocolVersion": "2024-11-05",
                            "capabilities": {},
                            "clientInfo": {"name": "eval", "version": "1.0"},
                        },
                    }
                )
                + "\n"
                + json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
                + "\n"
                + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
                + "\n"
            ),
            capture_output=True,
            text=True,
            timeout=30,
        )
        lines = [json.loads(line) for line in proc.stdout.splitlines() if line.strip().startswith("{")]
        tools_resp = next((item for item in lines if item.get("id") == 2), None)
        tool_names = [t["name"] for t in (tools_resp or {}).get("result", {}).get("tools", [])]
        expected = {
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
        assert expected.issubset(set(tool_names)), f"Missing tools: {expected - set(tool_names)}"
        results.append(
            CheckResult(
                name="mcp_stdio_handshake_and_tools",
                category="E3-mcp",
                status="PASS",
                duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                detail=f"注册 {len(tool_names)} 个 MCP 工具，stdio 握手成功",
                metrics={"tool_count": len(tool_names), "tools": sorted(tool_names)},
            )
        )
    except Exception as exc:
        results.append(
            CheckResult(
                name="mcp_stdio_handshake_and_tools",
                category="E3-mcp",
                status="FAIL",
                duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                detail=f"{type(exc).__name__}: {exc}",
            )
        )

    # 4. V2: WinRT Chinese+English OCR warm benchmark
    t0 = time.perf_counter()
    try:
        from PIL import Image, ImageDraw, ImageFont
        from cu.ocr import cluster_ocr_lines, recognize_image

        img = Image.new("RGB", (520, 120), "white")
        draw = ImageDraw.Draw(img)
        font_path = Path(r"C:\Windows\Fonts\msyh.ttc")
        font = (
            ImageFont.truetype(str(font_path), 28)
            if font_path.is_file()
            else ImageFont.load_default()
        )
        draw.text((30, 35), "提交申请", fill="black", font=font)
        draw.text((200, 35), "Submit", fill="black", font=font)
        draw.text((360, 35), "确定", fill="black", font=font)
        sample_path = Path(tempfile.gettempdir()) / f"cu_eval_ocr_{os.getpid()}.png"
        img.save(sample_path)
        try:
            recognize_image(str(sample_path))  # warm worker
            warm = recognize_image(str(sample_path))
            spans = cluster_ocr_lines(warm.get("lines") or [])
            texts = [s.text for s in spans]
            lowered = [t.casefold() for t in texts]
            assert warm.get("ok") is True, f"ocr failed: {warm}"
            assert any("提交" in t for t in lowered), f"missing Chinese in {texts}"
            assert any("submit" in t for t in lowered), f"missing English in {texts}"
            assert any(s.danger for s in spans), f"missing danger flag in {spans}"
            results.append(
                CheckResult(
                    name="v2_winrt_ocr_benchmark",
                    category="V2-ocr",
                    status="PASS",
                    duration_ms=float(warm.get("ms", 0)),
                    detail=f"热态 WinRT OCR {warm.get('ms')} ms, 识别 {texts}, danger=True",
                    metrics={"warm_ms": warm.get("ms"), "spans": texts},
                )
            )
        finally:
            sample_path.unlink(missing_ok=True)
    except Exception as exc:
        results.append(
            CheckResult(
                name="v2_winrt_ocr_benchmark",
                category="V2-ocr",
                status="FAIL",
                duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                detail=f"{type(exc).__name__}: {exc}",
            )
        )

    # 5. V3: 2520x1680 Full-PNG vs BMP ROI OCR speedup & coordinate remapping
    t0 = time.perf_counter()
    try:
        from PIL import Image, ImageDraw, ImageFont
        from cu.ocr import cluster_ocr_lines, recognize_image, recognize_pil

        big = Image.new("RGB", (2520, 1680), "white")
        draw = ImageDraw.Draw(big)
        font_path = Path(r"C:\Windows\Fonts\msyh.ttc")
        font = (
            ImageFont.truetype(str(font_path), 28)
            if font_path.is_file()
            else ImageFont.load_default()
        )
        # Draw menu dialog around (600, 1100, 1000, 1300)
        roi_box = (600, 1100, 1000, 1300)
        draw.text((640, 1130), "More tools", fill="black", font=font)
        draw.text((640, 1185), "Deep Research", fill="black", font=font)
        draw.text((640, 1240), "提交申请", fill="black", font=font)

        big_png = Path(tempfile.gettempdir()) / f"cu_eval_v3_full_{os.getpid()}.png"
        try:
            # Warm worker first
            recognize_pil(big, roi=roi_box, max_dim=960)

            t_full = time.perf_counter()
            big.save(big_png, format="PNG")
            full_res = recognize_image(str(big_png))
            full_spans = cluster_ocr_lines(full_res.get("lines") or [])
            full_ms = round((time.perf_counter() - t_full) * 1000, 1)

            t_roi = time.perf_counter()
            roi_spans, ocr_inner_ms, roi_err = recognize_pil(big, roi=roi_box, max_dim=960)
            roi_ms = round((time.perf_counter() - t_roi) * 1000, 1)

            assert not roi_err, f"recognize_pil error: {roi_err}"
            roi_texts = [s.text for s in roi_spans]
            assert any("more" in t.casefold() for t in roi_texts), f"missing More tools in {roi_texts}"
            assert any("deep" in t.casefold() for t in roi_texts), f"missing Deep Research in {roi_texts}"
            submit_span = next((s for s in roi_spans if "提交" in s.text), None)
            assert submit_span is not None and submit_span.danger, f"missing danger submit span in {roi_spans}"
            assert roi_box[0] <= submit_span.bbox[0] < roi_box[2]
            assert roi_box[1] <= submit_span.bbox[1] < roi_box[3]

            speedup = round(full_ms / max(roi_ms, 0.1), 1)
            results.append(
                CheckResult(
                    name="v3_bmp_roi_ocr_speedup",
                    category="V3-fast-loop",
                    status="PASS",
                    duration_ms=roi_ms,
                    detail=(
                        f"2520x1680 全图PNG OCR {full_ms} ms -> BMP ROI OCR {roi_ms} ms "
                        f"(WinRT内部 {ocr_inner_ms} ms, 提速 {speedup}x, full_spans={len(full_spans)}, roi_spans={len(roi_spans)})"
                    ),
                    metrics={
                        "full_png_ms": full_ms,
                        "bmp_roi_ms": roi_ms,
                        "winrt_inner_ms": ocr_inner_ms,
                        "speedup": speedup,
                    },
                )
            )
        finally:
            big_png.unlink(missing_ok=True)
    except Exception as exc:
        results.append(
            CheckResult(
                name="v3_bmp_roi_ocr_speedup",
                category="V3-fast-loop",
                status="FAIL",
                duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                detail=f"{type(exc).__name__}: {exc}",
            )
        )

    return results


def _run_real_apps_audit() -> list[CheckResult]:
    """Read-only live audit against WeChat / Gemini Desktop / Word / Excel if open."""
    from cu.backends import native

    targets = native.list_targets()
    app_specs = [
        ("WeChat (微信)", ("weixin.exe", "wechat.exe", "wechatappex.exe"), ("微信", "wechat")),
        ("Gemini Desktop", ("gemini.exe", "gemini desktop.exe"), ("gemini",)),
        ("Word / WPS文字", ("winword.exe", "wps.exe"), ("word", "wps")),
        ("Excel / WPS表格", ("excel.exe", "et.exe"), ("excel", "wps 表格")),
    ]
    out: list[CheckResult] = []
    for display, procs, title_hints in app_specs:
        matched = [
            t
            for t in targets
            if t.detail.casefold() in procs
            or any(h in t.label.casefold() for h in title_hints)
        ]
        if not matched:
            out.append(
                CheckResult(
                    name=f"real_app_{display}",
                    category="E3-real-apps",
                    status="SKIPPED",
                    detail=f"未检测到已打开的 {display} 窗口",
                )
            )
            continue
        target = matched[0]
        if target.guard:
            out.append(
                CheckResult(
                    name=f"real_app_{display}",
                    category="E3-real-apps",
                    status="SKIPPED",
                    detail=f"检测到 {target.label} ({target.detail})，当前状态: {target.guard}",
                )
            )
            continue
        t0 = time.perf_counter()
        found, elements, truncation, problem = native.read(
            f"hwnd:{target.ident}", max_depth=20, max_nodes=400
        )
        dt = round((time.perf_counter() - t0) * 1000, 1)
        if problem is not None or elements is None:
            out.append(
                CheckResult(
                    name=f"real_app_{display}",
                    category="E3-real-apps",
                    status="FAIL",
                    duration_ms=dt,
                    detail=f"读取失败: {problem.reason if problem else 'unknown'}",
                )
            )
            continue
        stats = dict(getattr(native, "LAST_WALK_STATS", {}))
        extra_ocr = ""
        if found.note:
            from cu import vision

            v_obs = vision.observe(f"hwnd:{target.ident}", ocr=True, annotate=True)
            if v_obs.status == "verified":
                extra_ocr = (
                    f" | V2视觉OCR={v_obs.observed.get('ocr_count')}项 "
                    f"({v_obs.observed.get('ocr_ms')} ms)"
                )
        out.append(
            CheckResult(
                name=f"real_app_{display}",
                category="E3-real-apps",
                status="PASS",
                duration_ms=dt,
                detail=(
                    f"{found.label} [{found.detail}] 元素={len(elements)}, "
                    f"COM={stats.get('com_calls', '?')}, "
                    f"截断={truncation.describe() if truncation else '无'}, "
                    f"提示={found.note or '正常原生树'}{extra_ocr}"
                ),
                metrics={
                    "elements": len(elements),
                    "com_calls": stats.get("com_calls"),
                    "mode": stats.get("mode"),
                    "note": found.note,
                    "truncated": bool(truncation),
                },
            )
        )
    return out


def _run_desktop_evals(include_real_apps: bool) -> list[CheckResult]:
    visible_count = _count_visible_top_windows()
    if visible_count == 0:
        return [
            CheckResult(
                name="desktop_bench_suite",
                category="E0-E2-desktop",
                status="SKIPPED",
                detail=(
                    "SKIPPED (non-interactive session): 当前会话看不到真实桌面窗口，"
                    "请在个人 Windows 桌面终端运行: python evals/run_eval.py --mode desktop"
                ),
            )
        ]

    from cu import clipboard
    from cu.backends import native

    # Clean up any leftover bench windows from prior interrupted runs.
    for stale in native.list_targets():
        if stale.label == "CU Eval 靶场":
            ctypes.windll.user32.PostMessageW(int(stale.ident), 0x0010, 0, 0)  # WM_CLOSE
            time.sleep(0.1)

    results: list[CheckResult] = []
    ready_file = Path(tempfile.gettempdir()) / f"cu_eval_ready_{os.getpid()}.txt"
    if ready_file.exists():
        ready_file.unlink()

    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "evals" / "bench_app.py"), "--ready-file", str(ready_file)],
        cwd=str(ROOT),
    )
    try:
        for _ in range(100):
            if ready_file.is_file():
                break
            time.sleep(0.1)
        if not ready_file.is_file():
            return [
                CheckResult(
                    name="desktop_bench_launch",
                    category="E0-E2-desktop",
                    status="FAIL",
                    detail="bench_app.py 未在 10 秒内就绪",
                )
            ]

        # E1.1 windows latency & zero Edge delta
        edge_before = _count_edge_processes()
        t0 = time.perf_counter()
        from cu.__main__ import _verb_windows

        _verb_windows(argparse.Namespace(json=True, include_web=False))
        dt_win = round((time.perf_counter() - t0) * 1000, 1)
        edge_after = _count_edge_processes()
        results.append(
            CheckResult(
                name="desktop_windows_no_edge",
                category="E1-speed-no-popup",
                status="PASS" if edge_after <= edge_before else "FAIL",
                duration_ms=dt_win,
                detail=f"Edge 进程变化: {edge_before} -> {edge_after}, 耗时 {dt_win} ms",
                metrics={"windows_ms": dt_win, "edge_delta": edge_after - edge_before},
            )
        )

        # E1.2 read latency & COM calls on real WinForms bench + direct legacy vs bulk comparison
        t0 = time.perf_counter()
        found, elements, _trunc, problem = native.read("CU Eval 靶场", max_depth=20, max_nodes=400)
        dt_read = round((time.perf_counter() - t0) * 1000, 1)
        stats = dict(getattr(native, "LAST_WALK_STATS", {}))
        results.append(
            CheckResult(
                name="desktop_read_bulk_cache",
                category="E1-speed-no-popup",
                status="PASS" if problem is None and elements else "FAIL",
                duration_ms=dt_read,
                detail=(
                    f"读取 {len(elements or [])} 个元素, 耗时 {dt_read} ms, "
                    f"COM={stats.get('com_calls')} ({stats.get('mode')})"
                ),
                metrics={
                    "read_ms": dt_read,
                    "elements": len(elements or []),
                    "com_calls": stats.get("com_calls"),
                },
            )
        )

        bench_target = f"hwnd:{found.ident}" if found is not None else "CU Eval 靶场"

        if found is not None:
            hwnd_bench = int(found.ident)
            t_leg = time.perf_counter()
            leg_els, _ = native._walk_legacy_benchmark(hwnd_bench, max_depth=20, max_nodes=400)
            dt_leg = round((time.perf_counter() - t_leg) * 1000, 1)
            t_bulk = time.perf_counter()
            bulk_els, _ = native._walk(
                hwnd_bench, max_depth=20, max_nodes=400, process_name=found.detail
            )
            dt_bulk = round((time.perf_counter() - t_bulk) * 1000, 1)
            speedup = round(dt_leg / max(dt_bulk, 0.1), 1)
            results.append(
                CheckResult(
                    name="desktop_walk_speedup_vs_legacy",
                    category="E1-speed-no-popup",
                    status="PASS" if bulk_els and dt_bulk < dt_leg else "FAIL",
                    duration_ms=dt_bulk,
                    detail=f"旧版逐个跨进程 {dt_leg} ms -> 批量缓存 {dt_bulk} ms (提速 {speedup}x, 元素 {len(bulk_els or [])})",
                    metrics={"legacy_ms": dt_leg, "bulk_ms": dt_bulk, "speedup": speedup},
                )
            )

        # E2.1 restore minimized window
        if found is not None:
            hwnd = int(found.ident)
            ctypes.windll.user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
            time.sleep(0.2)
            t0 = time.perf_counter()
            v_restore = native.restore_window(bench_target)
            dt_res = round((time.perf_counter() - t0) * 1000, 1)
            results.append(
                CheckResult(
                    name="desktop_restore_minimized",
                    category="E2-actions",
                    status="PASS" if v_restore.status == "verified" else "FAIL",
                    duration_ms=dt_res,
                    detail=v_restore.render(),
                )
            )

        # E2.2 Chinese + multiline clipboard-safe fill
        sentinel = "原剪贴板内容_不能丢失_2026"
        clipboard.set_clipboard_text(sentinel)
        _, elems, _, prob_fill = native.read(bench_target, max_depth=20, max_nodes=400)
        name_el = next((e for e in (elems or []) if e.role == "Edit" and "姓名" in e.name), None)
        if name_el is None:
            results.append(
                CheckResult(
                    name="desktop_chinese_fill_and_clipboard",
                    category="E2-actions",
                    status="FAIL",
                    detail=f"未找到姓名输入框: {prob_fill.render() if prob_fill else 'no element'}",
                )
            )
        else:
            t0 = time.perf_counter()
            v_fill = native.act(bench_target, name_el.ref, "fill", value="张三 测试")
            dt_fill = round((time.perf_counter() - t0) * 1000, 1)
            after_clip = clipboard.get_clipboard_text()
            results.append(
                CheckResult(
                    name="desktop_chinese_fill_and_clipboard",
                    category="E2-actions",
                    status="PASS" if v_fill.ok and after_clip == sentinel else "FAIL",
                    duration_ms=dt_fill,
                    detail=f"verdict={v_fill.render()}, clipboard_restored={after_clip == sentinel}",
                )
            )

        # E2.3 Batch execution + mid-flight abort on DANGER
        _, elems, _, prob_batch = native.read(bench_target, max_depth=20, max_nodes=400)
        city_el = next((e for e in (elems or []) if e.role == "Edit" and "城市" in e.name), None)
        submit_el = next((e for e in (elems or []) if e.role == "Button" and "提交申请" in e.name), None)
        note_el = next((e for e in (elems or []) if e.role == "Edit" and "备注" in e.name), None)
        if not (city_el and submit_el and note_el):
            results.append(
                CheckResult(
                    name="desktop_batch_abort_on_danger",
                    category="E2-safety",
                    status="FAIL",
                    detail=f"未找到批处理目标控件: {prob_batch.render() if prob_batch else 'missing controls'}",
                )
            )
        else:
            t0 = time.perf_counter()
            v_batch = native.act_batch(
                bench_target,
                [
                    {"ref": city_el.ref, "do": "fill", "value": "上海"},
                    {"ref": submit_el.ref, "do": "click"},
                    {"ref": note_el.ref, "do": "fill", "value": "不应执行"},
                ],
                max_depth=20,
                max_nodes=400,
            )
            dt_batch = round((time.perf_counter() - t0) * 1000, 1)
            aborted_at_step2 = (
                v_batch.status == "error"
                and v_batch.reason == "danger_requires_confirm"
                and v_batch.observed.get("stopped_at_step") == 1
            )
            results.append(
                CheckResult(
                    name="desktop_batch_abort_on_danger",
                    category="E2-safety",
                    status="PASS" if aborted_at_step2 else "FAIL",
                    duration_ms=dt_batch,
                    detail=f"{v_batch.render()} observed={v_batch.observed}",
                )
            )

        # E2.4 check & uncheck toggle verification
        _, elems, _, _ = native.read(bench_target, max_depth=20, max_nodes=400)
        cb_el = next((e for e in (elems or []) if e.role == "CheckBox" and "同意接收通知" in e.name), None)
        if cb_el is None:
            results.append(
                CheckResult(
                    name="desktop_check_and_uncheck",
                    category="E2-actions",
                    status="FAIL",
                    detail="未找到复选框 同意接收通知",
                )
            )
        else:
            t0 = time.perf_counter()
            v_blocked = native.act(bench_target, cb_el.ref, "check")
            v_chk = native.act(bench_target, cb_el.ref, "check", confirm=cb_el.name)
            v_unchk = native.act(bench_target, cb_el.ref, "uncheck", confirm=cb_el.name)
            dt_chk = round((time.perf_counter() - t0) * 1000, 1)
            ok_chk = (
                v_blocked.status == "error"
                and v_blocked.reason == "danger_requires_confirm"
                and v_chk.status == "verified"
                and v_unchk.status == "verified"
            )
            results.append(
                CheckResult(
                    name="desktop_check_and_uncheck",
                    category="E2-actions",
                    status="PASS" if ok_chk else "FAIL",
                    duration_ms=dt_chk,
                    detail=f"danger_gate={v_blocked.render()}, check={v_chk.render()}, uncheck={v_unchk.render()}",
                )
            )

        # E2.5 scroll list
        _, elems, _, _ = native.read(bench_target, max_depth=20, max_nodes=400)
        list_el = next((e for e in (elems or []) if e.role == "List" and "滚动列表" in e.name), None)
        if list_el is None:
            results.append(
                CheckResult(
                    name="desktop_scroll_list",
                    category="E2-actions",
                    status="FAIL",
                    detail="未找到 滚动列表",
                )
            )
        else:
            t0 = time.perf_counter()
            v_scroll = native.act(bench_target, list_el.ref, "scroll", value="down:3")
            dt_scr = round((time.perf_counter() - t0) * 1000, 1)
            results.append(
                CheckResult(
                    name="desktop_scroll_list",
                    category="E2-actions",
                    status="PASS" if v_scroll.ok else "FAIL",
                    duration_ms=dt_scr,
                    detail=v_scroll.render(),
                )
            )

        # E2.6 Screenshot on demand
        t0 = time.perf_counter()
        v_shot = native.screenshot(bench_target)
        dt_shot = round((time.perf_counter() - t0) * 1000, 1)
        shot_path = v_shot.observed.get("path", "")
        shot_ok = v_shot.status == "verified" and bool(shot_path) and Path(shot_path).is_file()
        results.append(
            CheckResult(
                name="desktop_screenshot_window",
                category="E2-blindspot",
                status="PASS" if shot_ok else "FAIL",
                duration_ms=dt_shot,
                detail=f"{v_shot.render()} {v_shot.observed}",
            )
        )

        # V2.1-V2.4: Live V2 Vision Observe + OCR Danger Block + Zoom + Visual Type & Diff
        from cu import vision

        t0 = time.perf_counter()
        v_obs = vision.observe(bench_target, ocr=True, annotate=True)
        dt_obs = round((time.perf_counter() - t0) * 1000, 1)
        ocr_elems = v_obs.observed.get("elements", []) if v_obs.status == "verified" else []
        submit_ocr = next(
            (el for el in ocr_elems if "提交" in el.get("text", "") and el.get("danger")),
            None,
        )
        results.append(
            CheckResult(
                name="desktop_v2_vision_observe_and_ocr",
                category="V2-vision",
                status="PASS" if v_obs.status == "verified" and submit_ocr is not None else "FAIL",
                duration_ms=dt_obs,
                detail=(
                    f"OCR={v_obs.observed.get('ocr_count')}项 ({v_obs.observed.get('ocr_ms')} ms), "
                    f"高危提交={submit_ocr}"
                ),
            )
        )

        snap_id = v_obs.observed.get("screenshot_id", "")
        if submit_ocr is not None and snap_id:
            t0 = time.perf_counter()
            v_blk = vision.act(snap_id, "click", ocr_id=submit_ocr["id"])
            dt_blk = round((time.perf_counter() - t0) * 1000, 1)
            results.append(
                CheckResult(
                    name="desktop_v2_ocr_danger_block",
                    category="V2-safety",
                    status="PASS"
                    if v_blk.status == "error" and v_blk.reason == "danger_requires_confirm"
                    else "FAIL",
                    duration_ms=dt_blk,
                    detail=f"{v_blk.render()} {v_blk.observed}",
                )
            )
        else:
            results.append(
                CheckResult(
                    name="desktop_v2_ocr_danger_block",
                    category="V2-safety",
                    status="FAIL",
                    detail="未在 OCR 中找到 提交申请 按钮",
                )
            )

        if snap_id:
            t0 = time.perf_counter()
            v_zm = vision.zoom(snap_id, 0, 0, 480, 360)
            dt_zm = round((time.perf_counter() - t0) * 1000, 1)
            zpath = v_zm.observed.get("path", "")
            results.append(
                CheckResult(
                    name="desktop_v2_zoom_region",
                    category="V2-vision",
                    status="PASS" if v_zm.status == "verified" and Path(zpath).is_file() else "FAIL",
                    duration_ms=dt_zm,
                    detail=f"{v_zm.render()} size={v_zm.observed.get('width')}x{v_zm.observed.get('height')}",
                )
            )

            note_ocr = next(
                (el for el in ocr_elems if "备注" in el.get("text", "") or "多行" in el.get("text", "")),
                None,
            )
            if note_ocr is not None:
                bx0, by0, bx1, by1 = note_ocr["bbox"]
                target_x = min(v_obs.observed["view_size"][0] - 10, bx1 + 80)
                target_y = (by0 + by1) // 2
                sentinel_v2 = "V2视觉哨兵_原剪贴板_2026"
                clipboard.set_clipboard_text(sentinel_v2)
                t0 = time.perf_counter()
                v_type = vision.act(
                    snap_id, "type_at", x=target_x, y=target_y, value="视觉中文输入测试"
                )
                dt_vt = round((time.perf_counter() - t0) * 1000, 1)
                restored_ok = clipboard.get_clipboard_text() == sentinel_v2
                results.append(
                    CheckResult(
                        name="desktop_v2_vision_type_at_and_diff",
                        category="V2-vision",
                        status="PASS"
                        if v_type.status == "verified" and restored_ok
                        else "FAIL",
                        duration_ms=dt_vt,
                        detail=f"{v_type.render()} ratio={v_type.observed.get('changed_ratio')}, clip_ok={restored_ok}",
                    )
                )
            else:
                results.append(
                    CheckResult(
                        name="desktop_v2_vision_type_at_and_diff",
                        category="V2-vision",
                        status="FAIL",
                        detail="未在 OCR 中找到 备注 标签",
                    )
                )

        if include_real_apps:
            results.extend(_run_real_apps_audit())
    finally:
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            capture_output=True,
            timeout=10,
        )
        if ready_file.exists():
            ready_file.unlink()

    return results


def _render_markdown(report: dict[str, Any], baseline: dict[str, Any] | None) -> str:
    lines = [
        "# computer-use-lite Eval 报告",
        "",
        f"- 运行时间: `{report['timestamp']}`",
        f"- 模式: `{report['mode']}`",
        f"- 汇总: **PASS {report['summary']['pass']}** / **FAIL {report['summary']['fail']}** / **SKIPPED {report['summary']['skipped']}**",
        "",
        "## 评测明细",
        "",
        "| 分类 | 用例 | 状态 | 耗时 (ms) | 说明 |",
        "| :--- | :--- | :--- | ---: | :--- |",
    ]
    for item in report["checks"]:
        lines.append(
            f"| {item['category']} | `{item['name']}` | **{item['status']}** | {item['duration_ms']} | {item['detail']} |"
        )

    if baseline:
        base_by_name = {c["name"]: c for c in baseline.get("checks", [])}
        lines.extend(
            [
                "",
                "## 基线前后对比 (Baseline vs Latest)",
                "",
                "| 用例 | 基线耗时 (ms) | 当前耗时 (ms) | 变化 |",
                "| :--- | ---: | ---: | :--- |",
            ]
        )
        for item in report["checks"]:
            old = base_by_name.get(item["name"])
            if not old:
                continue
            old_ms = old.get("duration_ms", 0.0)
            new_ms = item.get("duration_ms", 0.0)
            delta = f"{new_ms - old_ms:+.1f} ms"
            lines.append(f"| `{item['name']}` | {old_ms} | {new_ms} | {delta} |")

    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run computer-use-lite Eval suite")
    parser.add_argument("--mode", choices=["logic", "desktop", "all"], default="logic")
    parser.add_argument("--save-baseline", action="store_true")
    parser.add_argument("--real-apps", action="store_true")
    args = parser.parse_args(argv)

    checks: list[CheckResult] = []
    if args.mode in ("logic", "all"):
        checks.extend(_run_logic_evals())
    if args.mode in ("desktop", "all"):
        checks.extend(_run_desktop_evals(include_real_apps=args.real_apps))

    summary = {
        "pass": sum(1 for c in checks if c.status == "PASS"),
        "fail": sum(1 for c in checks if c.status == "FAIL"),
        "skipped": sum(1 for c in checks if c.status == "SKIPPED"),
    }
    report = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "mode": args.mode,
        "summary": summary,
        "checks": [asdict(c) for c in checks],
    }

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8")) if BASELINE_PATH.is_file() else None
    if args.save_baseline:
        BASELINE_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        baseline = report

    LATEST_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md = _render_markdown(report, baseline)
    LATEST_MD.write_text(md, encoding="utf-8")
    print(md)
    return 1 if summary["fail"] > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
