"""CLI surface: five verbs, two backends, one vocabulary.

Exit codes are the point of the last line of this docstring:

    0   verified   -- there is positive evidence the action did what was asked
    3   unverified -- the action ran, and we cannot prove what it did
    1   error      -- refused, or failed. Nothing was claimed.

Both 3 and 1 are "not success". A caller that tests `!= 0` gets the
conservative answer, which is the intended default.
"""

from __future__ import annotations

import argparse
import json
import re
import sys

from . import backends, fast_loop, vision
from .model import error, render_read

EXIT_VERIFIED = 0
EXIT_ERROR = 1
EXIT_UNVERIFIED = 3

VERDICT_EXIT = {
    "verified": EXIT_VERIFIED,
    "unverified": EXIT_UNVERIFIED,
    "error": EXIT_ERROR,
}


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--backend",
        choices=["auto", "native", "web"],
        default="auto",
        help="auto routes browsers to the web backend and everything else to UIA",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON instead of text")
    # Depth used to default to 6, which on real pages cut the tree *above* the
    # content: measured on an X article with 3,402 accessibility nodes, depth 6
    # returned 33 rows of empty wrappers while the page held 16,710 characters
    # of text. Depth 20 returned 400 rows of actual content. `--max` is the cap
    # that matters for output size, so a tight depth limit was near-pure loss --
    # and when it did cut, it said nothing. It now says so, either way.
    parser.add_argument("--depth", type=int, default=20, help="tree depth cap (default 20)")
    parser.add_argument("--max", type=int, default=400, help="element count cap (default 400)")


def _target_json(target) -> dict:
    return {
        "backend": target.backend,
        "label": target.label,
        "detail": target.detail,
        "guard": target.guard,
    }


def _element_json(element) -> dict:
    return {
        "ref": element.ref,
        "role": element.role,
        "name": element.display_name,
        "value": None if element.redacted else element.value,
        "depth": element.depth,
        "confidence": element.confidence,
        "danger": element.danger,
        "danger_unnameable": element.danger_unnameable,
        "redacted": element.redacted,
    }


def _truncation_json(truncation) -> dict | None:
    """None when nothing was cut, so a caller can test truthiness directly.

    An empty dict or a `{"depth": false, "nodes": false}` would both work, but
    `null` is the one a JSON caller cannot accidentally read as "something was
    cut" -- and this field exists precisely so a cut can never be silent.
    """
    if not truncation:
        return None
    return {
        "depth": truncation.depth,
        "nodes": truncation.nodes,
        "max_depth": truncation.max_depth,
        "max_nodes": truncation.max_nodes,
    }


def _emit_verdict(verdict, as_json: bool) -> int:
    if as_json:
        print(
            json.dumps(
                {
                    "status": verdict.status,
                    "reason": verdict.reason,
                    "observed": verdict.observed,
                },
                ensure_ascii=False,
            )
        )
    else:
        print(verdict.render())
        for key, value in verdict.observed.items():
            print(f"  {key}: {value}")
    return VERDICT_EXIT[verdict.status]


def _verb_windows(args) -> int:
    native_targets = backends.native.list_targets()
    include_web = getattr(args, "include_web", False)
    if include_web and backends.web.running():
        web_targets, web_error = backends.web.list_targets()
    else:
        web_targets, web_error = [], None

    if args.json:
        print(
            json.dumps(
                {
                    "native": [_target_json(t) for t in native_targets],
                    "web": [_target_json(t) for t in web_targets],
                    "web_error": web_error,
                },
                ensure_ascii=False,
            )
        )
        return EXIT_VERIFIED

    print(f"native ({len(native_targets)})")
    for target in native_targets:
        print(f"  {target.render()}")
    if include_web:
        print(f"web ({len(web_targets)})")
        if web_error:
            print(f"  [{web_error}]  run `cu windows` again after logging in, or use --backend web")
        for target in web_targets:
            print(f"  {target.render()}")
    return EXIT_VERIFIED


def _widen(problem, args, miss: str):
    """On a not-found under `auto`, add what the *other* backend can see.

    `auto` consults one backend at a time, so when it guesses wrong the refusal
    says only "not found" -- and says nothing about the windows or pages that do
    exist, including the ones in the backend it never asked. That was a real
    misroute: an X article at `x.com/0xCodila/article/<id>` is neither a browser
    window nor URL-shaped, so it went to the native backend, which answered
    `target_not_found` with an empty candidate list while the page sat open in
    the other backend.

    Only runs on the failure path, and only for `auto` -- an explicit
    `--backend native` is a decision, not a guess, and must not be second-guessed.
    """
    if args.backend != "auto" or problem.reason != "target_not_found":
        return problem
    if miss == "native":
        other = "web"
        if not backends.web.running():
            # Never start a browser to improve an error message.
            elsewhere = []
        else:
            targets, failure = backends.web.list_targets()
            elsewhere = [] if failure else [t.detail or t.label for t in targets]
    else:
        other = "native"
        elsewhere = [t.label for t in backends.native.list_targets()]
    if not elsewhere:
        return problem
    return error(
        problem.reason,
        target=problem.observed.get("target", args.target),
        elsewhere_in=other,
        elsewhere=elsewhere,
    )


def _verb_read(args) -> int:
    module = backends.choose(args.backend, args.target)
    target, elements, truncation, problem = module.read(
        args.target, max_depth=args.depth, max_nodes=args.max
    )
    if problem is not None:
        return _emit_verdict(_widen(problem, args, module.BACKEND), args.json)

    if args.filter:
        pattern = re.compile(args.filter, re.IGNORECASE)
        elements = [el for el in elements if pattern.search(f"{el.role} {el.display_name}")]

    if args.json:
        print(
            json.dumps(
                {
                    "target": _target_json(target),
                    "elements": [_element_json(el) for el in elements],
                    "truncated": _truncation_json(truncation),
                },
                ensure_ascii=False,
            )
        )
        return EXIT_VERIFIED

    print(render_read(target, elements, truncation=truncation))
    return EXIT_VERIFIED


def _verb_act(args) -> int:
    module = backends.choose(args.backend, args.target)
    verdict = module.act(
        args.target,
        args.ref,
        args.do,
        value=args.value,
        confirm=args.confirm,
        max_depth=args.depth,
        max_nodes=args.max,
    )
    return _emit_verdict(_widen(verdict, args, module.BACKEND), args.json)


def _verb_open(args) -> int:
    # Navigation is inherently a web-backend action: there is no window to load
    # a URL into, so this verb takes no --target and no --backend.
    return _emit_verdict(backends.web.navigate(args.url), args.json)


def _verb_keys(args) -> int:
    module = backends.choose(args.backend, args.target)
    return _emit_verdict(module.keys(args.target, args.send), args.json)


def _verb_restore(args) -> int:
    return _emit_verdict(backends.native.restore_window(args.target), args.json)


def _verb_launch(args) -> int:
    return _emit_verdict(
        backends.native.launch_app(args.app, wait_sec=args.wait_sec), args.json
    )


def _verb_batch(args) -> int:
    steps = json.loads(args.steps_json)
    return _emit_verdict(
        backends.native.act_batch(
            args.target, steps, max_depth=args.depth, max_nodes=args.max
        ),
        args.json,
    )


def _verb_screenshot(args) -> int:
    return _emit_verdict(
        backends.native.screenshot(
            args.target,
            out_path=args.out,
            max_width=args.max_width,
            bring_to_front=args.bring_to_front,
        ),
        args.json,
    )


def _verb_observe(args) -> int:
    return _emit_verdict(
        vision.observe(
            args.target,
            ocr=not args.no_ocr,
            annotate=not args.no_annotate,
            max_width=args.max_width,
            bring_to_front=args.bring_to_front,
        ),
        args.json,
    )


def _verb_zoom(args) -> int:
    return _emit_verdict(
        vision.zoom(args.screenshot_id, args.x0, args.y0, args.x1, args.y1),
        args.json,
    )


def _verb_vact(args) -> int:
    return _emit_verdict(
        vision.act(
            args.screenshot_id,
            args.do,
            x=args.x,
            y=args.y,
            ocr_id=args.ocr_id,
            to_x=args.to_x,
            to_y=args.to_y,
            value=args.value,
            confirm=args.confirm,
            restore_context=not args.no_restore_context,
            idle_grace_ms=args.idle_grace_ms,
            max_idle_wait_ms=args.max_idle_wait_ms,
        ),
        args.json,
    )


def _verb_vbatch(args) -> int:
    steps = json.loads(args.steps_json)
    return _emit_verdict(
        vision.act_batch(
            args.screenshot_id,
            steps,
            restore_context=not args.no_restore_context,
            idle_grace_ms=args.idle_grace_ms,
            max_idle_wait_ms=args.max_idle_wait_ms,
        ),
        args.json,
    )


def _verb_fast(args) -> int:
    steps = json.loads(args.steps_json)
    return _emit_verdict(
        fast_loop.run_plan(
            args.target,
            steps,
            restore_context=not args.no_restore_context,
            idle_grace_ms=args.idle_grace_ms,
            max_idle_wait_ms=args.max_idle_wait_ms,
            default_timeout_ms=args.timeout_ms,
            recipe_cache=not args.no_cache,
        ),
        args.json,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cu",
        description="Minimal computer-use: read a window or page as text, act by ref.",
    )
    sub = parser.add_subparsers(dest="verb", required=True)

    p_windows = sub.add_parser("windows", help="list readable targets")
    p_windows.add_argument("--json", action="store_true")
    p_windows.add_argument(
        "--include-web",
        action="store_true",
        help="also list already-running automation browser tabs (never launches Edge)",
    )
    p_windows.set_defaults(func=_verb_windows)

    p_read = sub.add_parser("read", help="dump the element tree with refs")
    p_read.add_argument("--target", required=True, help="window title or page title/URL")
    p_read.add_argument("--filter", help="regex over 'ROLE name'")
    _add_common(p_read)
    p_read.set_defaults(func=_verb_read)

    p_act = sub.add_parser("act", help="act on one element, then verify")
    p_act.add_argument("--target", required=True)
    p_act.add_argument("--ref", required=True, help="a ref from a read in this same session")
    p_act.add_argument(
        "--do",
        required=True,
        choices=[
            "click",
            "fill",
            "focus",
            "select",
            "check",
            "uncheck",
            "double_click",
            "right_click",
            "scroll",
        ],
    )
    p_act.add_argument("--value", help="text for fill, option for select")
    p_act.add_argument(
        "--confirm",
        help="for a [DANGER] element: its name verbatim, or its ref. Never guess this.",
    )
    _add_common(p_act)
    p_act.set_defaults(func=_verb_act)

    p_open = sub.add_parser("open", help="load a URL in the automation browser")
    p_open.add_argument(
        "--url",
        required=True,
        help="http://, https:// or file:// only -- other schemes are refused",
    )
    p_open.add_argument("--json", action="store_true")
    p_open.set_defaults(func=_verb_open)

    p_keys = sub.add_parser("keys", help="send keystrokes (always unverified)")
    p_keys.add_argument("--target", required=True)
    p_keys.add_argument("--send", required=True)
    _add_common(p_keys)
    p_keys.set_defaults(func=_verb_keys)

    p_restore = sub.add_parser("restore", help="restore a minimized native window")
    p_restore.add_argument("--target", required=True)
    p_restore.add_argument("--json", action="store_true")
    p_restore.set_defaults(func=_verb_restore)

    p_launch = sub.add_parser("launch", help="launch a native app by name/alias or wake if running")
    p_launch.add_argument("--app", required=True)
    p_launch.add_argument("--wait-sec", type=float, default=10.0)
    p_launch.add_argument("--json", action="store_true")
    p_launch.set_defaults(func=_verb_launch)

    p_batch = sub.add_parser("batch", help="execute multiple native actions with fail-fast")
    p_batch.add_argument("--target", required=True)
    p_batch.add_argument("--steps-json", required=True, help="JSON array of {ref, do, value?, confirm?}")
    _add_common(p_batch)
    p_batch.set_defaults(func=_verb_batch)

    p_shot = sub.add_parser("screenshot", help="capture a cropped screenshot of a native window")
    p_shot.add_argument("--target", required=True)
    p_shot.add_argument("--out", help="optional PNG destination path")
    p_shot.add_argument("--max-width", type=int, default=1280)
    p_shot.add_argument("--bring-to-front", action="store_true")
    p_shot.add_argument("--json", action="store_true")
    p_shot.set_defaults(func=_verb_screenshot)

    p_obs = sub.add_parser("observe", help="V2 visual observe with WinRT OCR & SoM annotation")
    p_obs.add_argument("--target", required=True)
    p_obs.add_argument("--no-ocr", action="store_true")
    p_obs.add_argument("--no-annotate", action="store_true")
    p_obs.add_argument("--max-width", type=int, default=1280)
    p_obs.add_argument("--bring-to-front", action="store_true")
    p_obs.add_argument("--json", action="store_true")
    p_obs.set_defaults(func=_verb_observe)

    p_zoom = sub.add_parser("zoom", help="V2 crop full-resolution region from a snapshot")
    p_zoom.add_argument("--screenshot-id", required=True)
    p_zoom.add_argument("--x0", type=int, required=True)
    p_zoom.add_argument("--y0", type=int, required=True)
    p_zoom.add_argument("--x1", type=int, required=True)
    p_zoom.add_argument("--y1", type=int, required=True)
    p_zoom.add_argument("--json", action="store_true")
    p_zoom.set_defaults(func=_verb_zoom)

    p_vact = sub.add_parser("vact", help="V2 visual act bound to a screenshot_id")
    p_vact.add_argument("--screenshot-id", required=True)
    p_vact.add_argument(
        "--do",
        required=True,
        choices=["click", "double_click", "right_click", "type_at", "scroll_at", "drag"],
    )
    p_vact.add_argument("--x", type=int)
    p_vact.add_argument("--y", type=int)
    p_vact.add_argument("--ocr-id", type=int)
    p_vact.add_argument("--to-x", type=int)
    p_vact.add_argument("--to-y", type=int)
    p_vact.add_argument("--value")
    p_vact.add_argument("--confirm")
    p_vact.add_argument("--no-restore-context", action="store_true")
    p_vact.add_argument("--idle-grace-ms", type=int, default=1500)
    p_vact.add_argument("--max-idle-wait-ms", type=int, default=60000)
    p_vact.add_argument("--json", action="store_true")
    p_vact.set_defaults(func=_verb_vact)

    p_vbatch = sub.add_parser("vbatch", help="V2 visual batch actions in one foreground borrow")
    p_vbatch.add_argument("--screenshot-id", required=True)
    p_vbatch.add_argument("--steps-json", required=True)
    p_vbatch.add_argument("--no-restore-context", action="store_true")
    p_vbatch.add_argument("--idle-grace-ms", type=int, default=1500)
    p_vbatch.add_argument("--max-idle-wait-ms", type=int, default=60000)
    p_vbatch.add_argument("--json", action="store_true")
    p_vbatch.set_defaults(func=_verb_vbatch)

    p_fast = sub.add_parser("fast", help="V3 local System-1 millisecond fast-loop plan")
    p_fast.add_argument("--target", required=True)
    p_fast.add_argument("--steps-json", required=True)
    p_fast.add_argument("--no-restore-context", action="store_true")
    p_fast.add_argument("--idle-grace-ms", type=int, default=1500)
    p_fast.add_argument("--max-idle-wait-ms", type=int, default=60000)
    p_fast.add_argument("--timeout-ms", type=int, default=2500)
    p_fast.add_argument("--no-cache", action="store_true")
    p_fast.add_argument("--json", action="store_true")
    p_fast.set_defaults(func=_verb_fast)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        return _emit_verdict(error("interrupted"), getattr(args, "json", False))
    except Exception as exc:
        return _emit_verdict(
            error("internal_error", detail=f"{type(exc).__name__}: {exc}"),
            getattr(args, "json", False),
        )


if __name__ == "__main__":
    sys.exit(main())
