"""Backend registry and the `auto` routing rule.

`auto` is deliberately conservative: it never spins up a browser on a guess,
because a typo should not launch a window. It picks the web backend only when
the target names a browser window, looks like a URL, or -- if a browser is
already running -- matches a page it is currently showing. Anything else is a
native window, and `--backend web` is always available to override.
"""

from __future__ import annotations

from . import native, web

BACKENDS = {"native": native, "web": web}


def _looks_like_url(target: str) -> bool:
    lowered = target.casefold()
    return lowered.startswith(("http://", "https://", "file://", "localhost"))


def _matches_a_page(target: str) -> bool:
    """Does a browser that is already running have a page matching `target`?

    A loose, case-insensitive substring test on purpose. This only decides
    *routing*; the real resolution happens in `read`/`act`, which refuse
    ambiguous matches and list the candidates. Being loose here costs nothing
    and being strict would re-implement the matching rules in a second place.

    Asking the browser at all is the fix for a real misroute: an X article at
    `x.com/0xCodila/article/<id>` is neither a browser window nor URL-shaped, so
    `auto` sent it to the native backend, which answered `target_not_found` with
    an empty candidate list while the page sat open in the other backend. The
    refusal was correct and completely unhelpful.
    """
    if not web.running():
        return False
    targets, problem = web.list_targets()
    if problem is not None:
        return False
    needle = target.casefold()
    return any(needle in t.label.casefold() or needle in t.detail.casefold() for t in targets)


def choose(name: str, target: str):
    """Return the backend module to use for `name` ('auto' | 'native' | 'web')."""
    if name in BACKENDS:
        return BACKENDS[name]
    found, _candidates, _reason = native.find(target)
    if found is not None:
        if found.detail.casefold() in native.BROWSER_PROCESSES:
            return web
        return native
    if _looks_like_url(target) or _matches_a_page(target):
        return web
    return native
