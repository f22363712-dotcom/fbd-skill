"""Web backend: Edge over CDP, with Playwright doing the acting.

Why not UIA: a Chromium window exposes only its window chrome to UI Automation.
Measured on this machine -- Edge gave up 74 elements and no Document, and stayed
at exactly 74 across 12 seconds of polling. The page content is reachable only
through the browser's own accessibility tree, which is what CDP hands us. Orca's
own guide says the same: use Playwright or CDP for external pages.

Why a dedicated profile: Edge 136+ refuses `--remote-debugging-port` on the
default user-data-dir, and a separate directory also keeps this from locking or
touching the user's real profile. The cost is real and worth stating: the first
run needs a human to log in once, and that login then persists in the profile.
"""

from __future__ import annotations

import os
import subprocess
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from ..gate import DANGER_ROLES, check_confirm, is_dangerous, is_secret
from ..model import (
    RawNode,
    Target,
    Verdict,
    error,
    fingerprint,
    unverified,
    verified,
    verify,
)
from ..ref import annotate, resolve

BACKEND = "web"

PORT = 9333
ATTR = "data-cu-ref"
PROFILE_DIR = Path(os.environ.get("LOCALAPPDATA", ".")) / "computer-use-lite" / "edge-profile"
START_PAGE = Path(__file__).resolve().parent / "start.html"

# The only schemes this backend will load or report. One source of truth, used
# by `_pages` (what counts as content), `_check_url` (what `open` may load) and
# `_open_page` (which tab is disposable).
CONTENT_SCHEMES = ("http://", "https://", "file://")

# Chromium's accessibility roles -> the shared vocabulary. Only the mapped names
# matter for safety: the danger gate arms a fixed set of roles, and `menuitem`
# case-folding to `MenuItem` is what makes that set apply to web pages at all.
ROLE_MAP = {
    "RootWebArea": "Document",
    "WebArea": "Document",
    "button": "Button",
    "link": "Hyperlink",
    "textbox": "Edit",
    "searchbox": "Edit",
    "checkbox": "CheckBox",
    "radio": "RadioButton",
    "switch": "CheckBox",
    "menuitem": "MenuItem",
    "menuitemcheckbox": "MenuItem",
    "menuitemradio": "MenuItem",
    "tab": "TabItem",
    "option": "ListItem",
    "listitem": "ListItem",
    "combobox": "ComboBox",
    "listbox": "List",
    "slider": "Slider",
    "spinbutton": "Spinner",
    "progressbar": "ProgressBar",
    "separator": "Separator",
    "img": "Image",
    "image": "Image",
    "paragraph": "Text",
    "StaticText": "Text",
    "InlineTextBox": "Text",
    "text": "Text",
    "status": "Text",
    "alert": "Text",
    "tooltip": "ToolTip",
    "generic": "Pane",
    "none": "Pane",
    "presentation": "Pane",
    "iframe": "Pane",
    "dialog": "Dialog",
    "alertdialog": "Dialog",
    "group": "Group",
    "form": "Group",
    "region": "Group",
    "navigation": "Group",
    "main": "Group",
    "banner": "Group",
    "complementary": "Group",
    "contentinfo": "Group",
    "article": "Group",
    "table": "Table",
    "grid": "Table",
    "row": "DataItem",
    "cell": "DataItem",
    "gridcell": "DataItem",
    "columnheader": "DataItem",
    "rowheader": "DataItem",
    "list": "List",
    "tree": "Tree",
    "treeitem": "TreeItem",
}


class Unavailable(Exception):
    """The browser itself is not reachable. Carries a reason code."""


def _edge_path() -> str:
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", "")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("ProgramFiles", "")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/Edge/Application/msedge.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return ""


def running() -> bool:
    """Whether an automation browser is already up, without starting one.

    `auto` routing asks this before looking for a page: consulting the web
    backend is only free when the browser is already listening, and a typo must
    never launch a window.
    """
    return _debug_port_live()


def _debug_port_live() -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version", timeout=1) as r:
            return r.status == 200
    except Exception:
        return False


def _start_url() -> str:
    """The page a freshly launched automation Edge opens on.

    Its whole job is to be unmistakable. Edge gives a brand-new profile the same
    default name as the user's real one -- both show up as "个人" -- so the two
    windows are indistinguishable from the title bar, and the login that matters
    has to happen in *this* one. Saying so inside the window is the only place it
    cannot be missed.

    Returned only at launch, never navigated to afterwards, so it does not come
    back once the browser is up and being driven.

    A missing file degrades to the old behaviour -- a plain new-tab page -- rather
    than refusing to start a browser over a doc page. The marker disappears, but
    everything still works.
    """
    return START_PAGE.as_uri() if START_PAGE.is_file() else ""


def ensure_browser() -> None:
    """Make sure an automation Edge is listening. Raises Unavailable if not."""
    if _debug_port_live():
        return
    exe = _edge_path()
    if not exe:
        raise Unavailable("browser_not_found")
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    args = [
        exe,
        f"--remote-debugging-port={PORT}",
        f"--user-data-dir={PROFILE_DIR}",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    if url := _start_url():
        args.append(url)
    subprocess.Popen(
        args,
        close_fds=True,
        creationflags=0x00000008 | 0x00000200,  # DETACHED_PROCESS | NEW_PROCESS_GROUP
    )
    # Bounded poll: we are waiting on a process we just launched, not sleeping.
    for _ in range(60):
        if _debug_port_live():
            return
        time.sleep(0.5)
    raise Unavailable("browser_start_timeout")


@contextmanager
def _session():
    """Attach to the automation browser. Leaves it running on exit.

    Deliberately not calling `browser.close()`: the browser must outlive this
    process so the login in its profile survives to the next invocation.
    """
    ensure_browser()
    with sync_playwright() as pw:
        browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{PORT}")
        contexts = browser.contexts
        if not contexts:
            raise Unavailable("no_browser_context")
        yield contexts[0]


def _title(page) -> str:
    try:
        return page.title() or ""
    except Exception:
        return ""


def _url(page) -> str:
    try:
        return page.url or ""
    except Exception:
        return ""


def _pages(ctx):
    out = []
    for page in ctx.pages:
        try:
            if _url(page).startswith(CONTENT_SCHEMES):
                out.append(page)
        except Exception:
            continue
    return out


def _describe(ctx) -> list[Target]:
    return [
        Target(backend=BACKEND, ident=_url(page), label=_title(page), detail=_url(page))
        for page in _pages(ctx)
    ]


def _find_page(ctx, target: str):
    """Resolve a target string to exactly one page, or explain why not.

    An exact title match is not proof of uniqueness. Two tabs of the same page
    carry the same title *and* the same URL while holding different live state,
    and picking the first of them is the same failure mode as reusing a stale
    element index: it silently acts on the wrong one. So a tie is refused with
    the candidate URLs, which is what the caller needs to close one.
    """
    pages = _pages(ctx)
    needle = target.casefold()
    exact = [p for p in pages if _title(p).casefold() == needle]
    if len(exact) == 1:
        return exact[0], None, []
    if len(exact) > 1:
        return None, "target_ambiguous", [_url(p) for p in exact]
    partial = [p for p in pages if needle in _title(p).casefold() or needle in _url(p).casefold()]
    if not partial:
        # List where the pages actually are rather than returning an empty list.
        # A client-side redirect moves a tab *after* `open` read its URL back --
        # measured on X, `i/article/<id>` became `<handle>/article/<id>` seconds
        # later, so the URL `open` reported as verified no longer resolved. No
        # wait in `navigate` can catch that, because the redirect happens after
        # any wait returns. What the tool can do is answer "not found" with the
        # list that shows where it went.
        return None, "target_not_found", [_url(p) for p in pages]
    if len(partial) > 1:
        return None, "target_ambiguous", [_url(p) for p in partial]
    return partial[0], None, []


def list_targets() -> tuple[list[Target], str | None]:
    try:
        with _session() as ctx:
            return _describe(ctx), None
    except Unavailable as exc:
        return [], str(exc)
    except PlaywrightError as exc:
        return [], f"browser_error: {type(exc).__name__}"


def _check_url(url: str) -> str | None:
    """Scheme allowlist for `open`. Returns an error reason, or None if fine.

    `javascript:` is the one that matters: navigating to it runs code in the
    page, which is the opposite of "visit a page". `data:` and `blob:` are
    refused because they have no origin to reason about. Everything outside
    CONTENT_SCHEMES is refused by default rather than by enumeration.
    """
    if not url.strip():
        return "url_empty"
    if not url.strip().casefold().startswith(CONTENT_SCHEMES):
        return "url_scheme_refused"
    return None


def _pick_page(ctx, url: str):
    """Which tab to navigate: one already at this URL, else a browser-internal
    one (a new-tab page, which is disposable), else a new tab.

    Preferring the tab already at the URL is what keeps `open` from creating a
    second tab for a page that is already open -- and since two tabs of the same
    page are indistinguishable by title and URL while holding different state,
    that duplicate would become an ambiguity the caller has to resolve. Note it
    only picks the tab; it never decides whether to navigate.
    """
    for page in ctx.pages:
        if _url(page) == url:
            return page
    for page in ctx.pages:
        if not _url(page).startswith(CONTENT_SCHEMES):
            return page
    return ctx.new_page()


def navigate(url: str) -> Verdict:
    """Load a URL in the automation browser, and prove it loaded.

    Evidence, not "the call returned": the URL is read back off the live page
    and must be the one that was asked for. A page that redirects elsewhere --
    a login wall is the usual case -- comes back `unverified (landed elsewhere)`
    with both URLs, rather than being counted as a success.

    What `verified` covers, precisely: the tab's URL equalled the requested URL
    when this was read, after the settle below. It does **not** promise the URL
    is now the tab's identity. A single-page app can redirect by script seconds
    later, after every wait here has returned -- measured on X, `/i/article/<id>`
    became `/<handle>/article/<id>` about four seconds after load. So treat the
    returned URL as an observation with a timestamp, not a handle: re-read
    `windows` before reusing it as a `--target`, and if a later `read` reports
    `target_not_found`, its candidate list shows where the page went.
    """
    problem = _check_url(url)
    if problem is not None:
        return error(problem, url=url)
    try:
        with _session() as ctx:
            page = _pick_page(ctx, url)
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=30000)
            except PlaywrightTimeoutError:
                return unverified("load_timeout", url=url, landed=_url(page), title=_title(page))
            except PlaywrightError as exc:
                return error(
                    "navigation_failed",
                    url=url,
                    detail=f"{type(exc).__name__}: {exc}"[:160],
                )
            try:
                # Pages that poll or hold a socket open never go idle, so a
                # failure here is expected, not an error. Bounded, not a sleep.
                page.wait_for_load_state("networkidle", timeout=4000)
            except PlaywrightTimeoutError:
                pass
            landed, title = _url(page), _title(page)
            if not landed:
                return error("navigation_failed", url=url, detail="no url after load")
            if landed != url:
                return unverified("landed_elsewhere", requested=url, landed=landed, title=title)
            return verified(url=landed, title=title)
    except Unavailable as exc:
        return error(str(exc), url=url)
    except PlaywrightError as exc:
        return error("browser_error", detail=type(exc).__name__)


def _role(ax_role: str) -> str:
    if not ax_role:
        return "Unknown"
    if ax_role in ROLE_MAP:
        return ROLE_MAP[ax_role]
    return ax_role[:1].upper() + ax_role[1:]


def _axval(ax: dict, key: str) -> str | None:
    value = ax.get(key)
    return value.get("value") if isinstance(value, dict) else None


def _visible_children(ax: dict, by_id: dict) -> list[dict]:
    """Children with ignored nodes spliced out rather than dropping their
    subtrees -- an ignored wrapper still has a visible child.

    `InlineTextBox` is dropped outright: Chromium emits a text node *and* its
    inline box as separate AX nodes carrying identical text, so keeping both
    doubles the Text rows and adds nothing. Measured: 32 of 57 elements on a
    small form fixture were duplicated Text rows.
    """
    out: list[dict] = []
    for child_id in ax.get("childIds") or []:
        child = by_id.get(child_id)
        if child is None:
            continue
        if child.get("ignored"):
            out.extend(_visible_children(child, by_id))
        elif (child.get("role") or {}).get("value") != "InlineTextBox":
            out.append(child)
    return out


def _node(ax: dict, by_id: dict) -> RawNode:
    props = {p.get("name"): (p.get("value") or {}).get("value") for p in ax.get("properties") or []}
    node = RawNode(
        role=_role(_axval(ax, "role") or ""),
        name=_axval(ax, "name") or "",
        value=_axval(ax, "value"),
        # Chromium marks password inputs, and also withholds their value from
        # the AX tree outright. Two independent protections; keep both.
        is_password=bool(props.get("protected")),
        handle=ax.get("backendDOMNodeId"),
    )
    for child in _visible_children(ax, by_id):
        node.children.append(_node(child, by_id))
    return node


def _walk(cdp) -> RawNode:
    """Build the *whole* accessibility tree, uncapped.

    Deliberately no depth or node cap here. `Accessibility.getFullAXTree` has
    already materialised and shipped the entire tree over the wire by the time
    this runs, so capping here saves Python objects and nothing else -- while
    costing the one thing that matters: `annotate` can no longer tell a real leaf
    from a branch that was cut off, so it cannot report what it dropped.

    Capping is `annotate`'s job, and it does it out loud. Measured cost of not
    capping first: the X article page is 3402 AX nodes, walked in well under a
    second.
    """
    # The DOM domain has to be primed before backend node ids can be pushed to
    # the frontend, which is what later lets us tag the exact element.
    cdp.send("DOM.getDocument")
    tree = cdp.send("Accessibility.getFullAXTree")
    by_id = {n["nodeId"]: n for n in tree["nodes"]}
    roots = [n for n in tree["nodes"] if not n.get("parentId")]
    if not roots:
        return RawNode(role="Document", name="")
    if len(roots) == 1:
        return _node(roots[0], by_id)
    synthetic = RawNode(role="Document", name="")
    for root in roots:
        synthetic.children.append(_node(root, by_id))
    return synthetic


def _annotate(root: RawNode, *, max_depth: int, max_nodes: int):
    return annotate(
        root,
        max_depth=max_depth,
        max_nodes=max_nodes,
        danger_roles=DANGER_ROLES,
        is_dangerous=lambda n: is_dangerous(n.name, n.role),
        is_redacted=lambda n: is_secret(n.role, n.name, n.is_password),
    )


def read(target: str, *, max_depth: int, max_nodes: int):
    """Returns (target, elements, truncation, problem)."""
    try:
        with _session() as ctx:
            page, reason, candidates = _find_page(ctx, target)
            if page is None:
                return (
                    None,
                    None,
                    None,
                    error(reason, target=target, candidates=candidates),
                )
            found = Target(backend=BACKEND, ident=_url(page), label=_title(page), detail=_url(page))
            cdp = ctx.new_cdp_session(page)
            try:
                root = _walk(cdp)
            finally:
                cdp.detach()
            elements, truncation = _annotate(root, max_depth=max_depth, max_nodes=max_nodes)
            return found, elements, truncation, None
    except Unavailable as exc:
        return None, None, None, error(str(exc), target=target)
    except PlaywrightError as exc:
        return None, None, None, error("browser_error", detail=type(exc).__name__)


def _perform(page, cdp, element, do: str, value: str | None) -> Verdict | None:
    """Tag the exact element, then let Playwright act on the tag.

    Tagging is what keeps this content-addressed rather than positional: the
    attribute identifies the node, and Playwright re-resolves the locator at
    action time, so a layout shift between the walk and the click cannot make
    this hit a neighbour. The tag is set on one element and removed again.
    """
    backend_id = element.node.handle if element.node else None
    if not backend_id:
        return error("element_unaddressable", ref=element.ref)
    try:
        node_ids = cdp.send(
            "DOM.pushNodesByBackendIdsToFrontend", {"backendNodeIds": [backend_id]}
        )["nodeIds"]
    except PlaywrightError as exc:
        return error("element_unaddressable", ref=element.ref, detail=str(exc)[:80])
    if not node_ids or not node_ids[0]:
        return error("element_unaddressable", ref=element.ref)
    node_id = node_ids[0]

    cdp.send("DOM.setAttributeValue", {"nodeId": node_id, "name": ATTR, "value": element.ref})
    locator = page.locator(f'[{ATTR}="{element.ref}"]')
    try:
        count = locator.count()
        if count == 0:
            return error("ref_not_found", ref=element.ref)
        if count > 1:
            return error("ref_ambiguous", ref=element.ref, count=count)

        if do == "click":
            locator.click(timeout=5000)
        elif do == "fill":
            locator.fill(value or "", timeout=5000)
        elif do == "focus":
            locator.focus(timeout=5000)
        elif do == "select":
            locator.select_option(value or "", timeout=5000)
        elif do == "check":
            if not locator.is_checked():
                locator.check(timeout=5000)
        else:
            return error("unknown_action", do=do)
        return None
    except PlaywrightTimeoutError:
        return error("action_timeout", do=do, ref=element.ref)
    except PlaywrightError as exc:
        return error("action_failed", do=do, detail=f"{type(exc).__name__}: {exc}"[:160])
    finally:
        try:
            cdp.send("DOM.removeAttribute", {"nodeId": node_id, "name": ATTR})
        except PlaywrightError:
            pass


def act(
    target: str,
    ref: str,
    do: str,
    *,
    value: str | None = None,
    confirm: str | None = None,
    max_depth: int = 6,
    max_nodes: int = 400,
) -> Verdict:
    try:
        with _session() as ctx:
            page, reason, candidates = _find_page(ctx, target)
            if page is None:
                return error(reason, target=target, candidates=candidates)
            found = Target(backend=BACKEND, ident=_url(page), label=_title(page), detail=_url(page))
            cdp = ctx.new_cdp_session(page)
            try:
                root = _walk(cdp)
                elements, _ = _annotate(root, max_depth=max_depth, max_nodes=max_nodes)

                element, hits = resolve(elements, ref)
                if element is None:
                    if not hits:
                        return error("ref_not_found", ref=ref, target=found.label)
                    return error(
                        "ref_ambiguous",
                        ref=ref,
                        candidates=[f"{h.role}:{h.name}" for h in hits],
                    )

                if element.danger or element.danger_unnameable:
                    mismatch = check_confirm(confirm, element.name, element.ref)
                    if mismatch:
                        return error(
                            mismatch,
                            ref=element.ref,
                            element=element.display_name,
                            danger=element.danger,
                        )

                if _url(page) != found.detail:
                    return error("page_navigated", ref=ref, was=found.detail, now=_url(page))

                before = fingerprint(elements)
                failure = _perform(page, cdp, element, do, value)
                if failure is not None:
                    return failure

                root = _walk(cdp)
                after, _ = _annotate(root, max_depth=max_depth, max_nodes=max_nodes)
            finally:
                cdp.detach()

            return verify(do, ref, value, before, after, redacted=element.redacted)
    except Unavailable as exc:
        return error(str(exc), target=target)
    except PlaywrightError as exc:
        return error("browser_error", detail=type(exc).__name__)


_FOCUSED_JS = """() => {
  const a = document.activeElement;
  if (!a) return null;
  const tag = (a.tagName || '').toLowerCase();
  const type = (a.getAttribute('type') || '').toLowerCase();
  const password = tag === 'input' && type === 'password';
  let role = a.getAttribute('role');
  if (!role) {
    if (tag === 'a') role = 'link';
    else if (tag === 'button') role = 'button';
    else if (tag === 'select') role = 'combobox';
    else if (tag === 'textarea') role = 'textbox';
    else if (tag === 'input') {
      if (type === 'checkbox') role = 'checkbox';
      else if (type === 'radio') role = 'radio';
      else if (type === 'submit' || type === 'button' || type === 'reset') role = 'button';
      else role = 'textbox';
    } else role = tag;
  }
  // A password field's value is never read. The guard only needs to know the
  // focus is there; the secret itself should not enter this process at all.
  const name = password ? '' : (a.getAttribute('aria-label') || a.value || a.textContent || '');
  return {role: role, name: String(name).trim().slice(0, 120), password: password};
}"""


def keys(target: str, send: str) -> Verdict:
    """Send keystrokes to the page. Always `unverified`: synthetic input has no
    observable contract to prove anything against."""
    try:
        with _session() as ctx:
            page, reason, candidates = _find_page(ctx, target)
            if page is None:
                return error(reason, target=target, candidates=candidates)
            focused = page.evaluate(_FOCUSED_JS)
            if focused:
                # `_role` is load-bearing here. The DOM reports tag names in
                # lower case ('button'), while DANGER_ROLES is capitalised -- so
                # without this mapping the danger branch never fired for a real
                # <button>, which is precisely the case it exists for.
                role = _role(focused["role"])
                if is_secret(role, focused["name"], bool(focused.get("password"))):
                    return error("focused_element_is_secret", element="[redacted]")
                if is_dangerous(focused["name"], role):
                    return error("danger_requires_confirm", element=focused["name"], via="keys")
            try:
                page.keyboard.press(send)
            except PlaywrightError:
                page.keyboard.type(send)
            return unverified("synthetic_input")
    except Unavailable as exc:
        return error(str(exc), target=target)
    except PlaywrightError as exc:
        return error("browser_error", detail=type(exc).__name__)
