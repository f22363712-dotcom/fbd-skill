"""Persistent local Windows-native MCP server for computer-use-lite.

Exposes 14 tools over stdio via FastMCP, running all UIA operations on a single
dedicated COM-initialized worker thread to eliminate cold-start latency and
cross-thread COM errors. Never touches or launches any browser.
"""

from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import comtypes
from mcp.server.fastmcp import FastMCP

from . import fast_loop, vision
from .backends import native
from .model import Verdict, render_read

_START_TIME = time.monotonic()


def _init_com_thread() -> None:
    try:
        comtypes.CoInitialize()
    except Exception:
        pass


_COM_EXECUTOR = ThreadPoolExecutor(
    max_workers=1,
    thread_name_prefix="cu-uia-sta",
    initializer=_init_com_thread,
)


def _run_on_uia(fn, *args, **kwargs):
    return _COM_EXECUTOR.submit(fn, *args, **kwargs).result()


def _verdict_json(verdict: Verdict) -> str:
    return json.dumps(
        {
            "status": verdict.status,
            "reason": verdict.reason,
            "summary": verdict.render(),
            "observed": verdict.observed,
        },
        ensure_ascii=False,
    )


mcp = FastMCP("computer-use-lite")


@mcp.tool()
def list_windows() -> str:
    """列出当前桌面所有可控制的 Windows 原生窗口（不启动浏览器）。"""
    targets = _run_on_uia(native.list_targets)
    return json.dumps(
        {
            "count": len(targets),
            "windows": [
                {
                    "hwnd": t.ident,
                    "label": t.label,
                    "process": t.detail,
                    "note": t.note,
                    "guard": t.guard,
                    "target_hint": f"hwnd:{t.ident}",
                }
                for t in targets
            ],
        },
        ensure_ascii=False,
    )


@mcp.tool()
def restore_window(target: str) -> str:
    """还原最小化的 Windows 窗口并将其置顶，支持窗口标题、hwnd:<id> 或 process:<exe>。"""
    verdict = _run_on_uia(native.restore_window, target)
    return _verdict_json(verdict)


@mcp.tool()
def launch_app(app: str, wait_sec: float = 10.0) -> str:
    """按软件名/别名（如 Gemini、微信、Word）或本地可执行路径启动桌面应用；若已在运行则直接唤醒置顶，绝不重复开启，且屏蔽密码管理器与安全弹窗。"""
    verdict = _run_on_uia(native.launch_app, app, wait_sec=wait_sec)
    return _verdict_json(verdict)


@mcp.tool()
def read_window(
    target: str,
    filter: str = "",
    depth: int = 20,
    max_nodes: int = 400,
) -> str:
    """读取指定 Windows 窗口的控件树与防误点指纹 ref（支持 filter 正则筛选）。"""
    found, elements, truncation, problem = _run_on_uia(
        native.read, target, max_depth=depth, max_nodes=max_nodes
    )
    if problem is not None or found is None or elements is None:
        return _verdict_json(problem) if problem is not None else json.dumps(
            {"status": "error", "reason": "target_not_found", "observed": {"target": target}},
            ensure_ascii=False,
        )
    if filter:
        pattern = re.compile(filter, re.IGNORECASE)
        elements = [el for el in elements if pattern.search(f"{el.role} {el.display_name}")]
    return render_read(found, elements, truncation=truncation)


@mcp.tool()
def act_element(
    target: str,
    ref: str,
    do: str,
    value: str | None = None,
    confirm: str | None = None,
    depth: int = 20,
    max_nodes: int = 400,
) -> str:
    """对窗口内的单个控件执行动作并验真。do 支持 click/fill/focus/select/check/uncheck/double_click/right_click/scroll。"""
    verdict = _run_on_uia(
        native.act,
        target,
        ref,
        do,
        value=value,
        confirm=confirm,
        max_depth=depth,
        max_nodes=max_nodes,
    )
    return _verdict_json(verdict)


@mcp.tool()
def act_batch(
    target: str,
    steps: list[dict[str, Any]],
    depth: int = 20,
    max_nodes: int = 400,
) -> str:
    """连续执行多步桌面动作（每步包含 ref、do、可选 value/confirm）；遇到危险确认或界面变化立即熔断停手。"""
    verdict = _run_on_uia(
        native.act_batch,
        target,
        steps,
        max_depth=depth,
        max_nodes=max_nodes,
    )
    return _verdict_json(verdict)


@mcp.tool()
def send_keys(target: str, send: str) -> str:
    """向目标窗口发送快捷键或按键（如 {Ctrl}s）；焦点在密码框或危险按钮上时自动拦截。"""
    verdict = _run_on_uia(native.keys, target, send)
    return _verdict_json(verdict)


@mcp.tool()
def screenshot_window(
    target: str,
    max_width: int = 1280,
    bring_to_front: bool = False,
) -> str:
    """按需静默抓取指定原生窗口截图（默认纯后台抓图、不弹前台不抢鼠标），返回 PNG 路径。"""
    verdict = _run_on_uia(
        native.screenshot,
        target,
        max_width=max_width,
        bring_to_front=bring_to_front,
    )
    return _verdict_json(verdict)


@mcp.tool()
def vision_observe(
    target: str,
    ocr: bool = True,
    annotate: bool = True,
    max_width: int = 1280,
    bring_to_front: bool = False,
) -> str:
    """默认纯后台静默截取目标窗口（不抢窗口、不动鼠标）并执行本地中英文 WinRT OCR 文字识别与编号标注，返回 screenshot_id、标注图路径及可点文字坐标。"""
    verdict = _run_on_uia(
        vision.observe,
        target,
        ocr=ocr,
        annotate=annotate,
        max_width=max_width,
        bring_to_front=bring_to_front,
    )
    return _verdict_json(verdict)


@mcp.tool()
def vision_zoom(screenshot_id: str, x0: int, y0: int, x1: int, y1: int) -> str:
    """按最新观察图上的区域坐标 [x0,y0,x1,y1] 从原始高分屏底图无损放大裁切，便于看清小图标或小字。"""
    verdict = _run_on_uia(vision.zoom, screenshot_id, x0, y0, x1, y1)
    return _verdict_json(verdict)


@mcp.tool()
def vision_act(
    screenshot_id: str,
    do: str,
    x: int | None = None,
    y: int | None = None,
    ocr_id: int | None = None,
    to_x: int | None = None,
    to_y: int | None = None,
    value: str | None = None,
    confirm: str | None = None,
    restore_context: bool = True,
    idle_grace_ms: int = 1500,
    max_idle_wait_ms: int = 60000,
) -> str:
    """绑定 screenshot_id 执行受控视觉动作；默认耐心等待最多 60 秒直到用户停手 1.5 秒再自动继续（不轻易打断流程），完成后自动归还原窗口与原鼠标位置。"""
    verdict = _run_on_uia(
        vision.act,
        screenshot_id,
        do,
        x=x,
        y=y,
        ocr_id=ocr_id,
        to_x=to_x,
        to_y=to_y,
        value=value,
        confirm=confirm,
        restore_context=restore_context,
        idle_grace_ms=idle_grace_ms,
        max_idle_wait_ms=max_idle_wait_ms,
    )
    return _verdict_json(verdict)


@mcp.tool()
def vision_act_batch(
    screenshot_id: str,
    steps: list[dict[str, Any]],
    restore_context: bool = True,
    idle_grace_ms: int = 1500,
    max_idle_wait_ms: int = 60000,
) -> str:
    """将多步视觉动作打包进一次极短前景借用中连续完成；默认耐心等待最多 60 秒直到用户停手 1.5 秒后自动执行并统一归还原窗口与鼠标。"""
    verdict = _run_on_uia(
        vision.act_batch,
        screenshot_id,
        steps,
        restore_context=restore_context,
        idle_grace_ms=idle_grace_ms,
        max_idle_wait_ms=max_idle_wait_ms,
    )
    return _verdict_json(verdict)


@mcp.tool()
def vision_fast_run(
    target: str,
    steps: list[dict[str, Any]],
    restore_context: bool = True,
    idle_grace_ms: int = 1500,
    max_idle_wait_ms: int = 60000,
    default_timeout_ms: int = 2500,
    recipe_cache: bool = True,
) -> str:
    """V3 本地毫秒级小脑闭环：单次调用内全程本地执行多步 OCR 识别、相对偏移定位、动态变化收敛、菜单配方 ROI 缓存与高危拦截（极少往返云端 LLM）；支持纯后台 wait_text，交互类操作默认耐心等待用户停手 1.5s 后一次性借用并瞬间归还原窗口与鼠标。"""
    verdict = _run_on_uia(
        fast_loop.run_plan,
        target,
        steps,
        restore_context=restore_context,
        idle_grace_ms=idle_grace_ms,
        max_idle_wait_ms=max_idle_wait_ms,
        default_timeout_ms=default_timeout_ms,
        recipe_cache=recipe_cache,
    )
    return _verdict_json(verdict)


@mcp.tool()
def eval_stats() -> str:
    """返回最近一次界面树遍历的 COM 调用次数、耗时与服务运行时长，用于性能监测。"""
    return json.dumps(
        {
            "server_uptime_sec": round(time.monotonic() - _START_TIME, 2),
            "last_walk": dict(native.LAST_WALK_STATS),
        },
        ensure_ascii=False,
    )


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
