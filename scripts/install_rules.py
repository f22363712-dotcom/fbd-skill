#!/usr/bin/env python3
"""Install or uninstall portable FBD global engineering rules across AI coding clients."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
RULES_DIR = REPO_ROOT / "rules"
LANG_FILES = {
    "zh": RULES_DIR / "agent-engineering-constitution.md",
    "en": RULES_DIR / "agent-engineering-constitution.en.md",
}
BEGIN_RE = re.compile(r"<!--\s*fbd-rules:begin[^>]*-->")
END_MARKER = "<!-- fbd-rules:end -->"
BLOCK_RE = re.compile(r"<!--\s*fbd-rules:begin[^>]*-->.*?<!--\s*fbd-rules:end\s*-->", re.DOTALL)


def resolve_default_target(client: str) -> Path:
    """Map a client identifier to its standard rules file path."""
    home = Path.home()
    mapping = {
        "claude": home / ".claude" / "CLAUDE.md",
        "claude-rules": home / ".claude" / "rules" / "fbd-agent-constitution.md",
        "gemini": home / ".gemini" / "GEMINI.md",
        "agents": Path.cwd() / "AGENTS.md",
    }
    if client not in mapping:
        raise ValueError(f"Unsupported client: {client}")
    return mapping[client]


def render_fenced_block(lang: str = "zh") -> str:
    """Wrap the chosen constitution rule file in idempotent HTML comment fences."""
    if lang not in LANG_FILES:
        raise ValueError(f"Unsupported language: {lang}")
    rule_path = LANG_FILES[lang]
    body = rule_path.read_text(encoding="utf-8-sig").strip()
    return f"<!-- fbd-rules:begin lang={lang} -->\n{body}\n{END_MARKER}"


def merge_fenced_content(existing: str, block: str) -> str:
    """Insert or replace the fenced rules block while preserving surrounding user content."""
    if BLOCK_RE.search(existing):
        merged = BLOCK_RE.sub(lambda _: block, existing, count=1)
        return merged.rstrip() + "\n"
    stripped = existing.rstrip()
    if stripped:
        return f"{stripped}\n\n{block}\n"
    return f"{block}\n"


def remove_fenced_content(existing: str) -> tuple[str, bool]:
    """Remove any managed fenced rules block without altering surrounding user content."""
    if not BLOCK_RE.search(existing):
        return existing, False
    cleaned = BLOCK_RE.sub("", existing, count=1)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return (cleaned + "\n" if cleaned else ""), True


def install_rules(
    client: str = "claude",
    target: Path | None = None,
    lang: str = "zh",
    uninstall: bool = False,
    dry_run: bool = False,
) -> dict:
    """Install, update, or uninstall FBD global rules at the target location."""
    dest = (target.expanduser() if target else resolve_default_target(client)).resolve()
    standalone = client == "claude-rules"

    if uninstall:
        if not dest.exists():
            return {
                "ok": True,
                "action": "uninstall",
                "changed": False,
                "client": client,
                "lang": lang,
                "target": str(dest),
                "dry_run": dry_run,
                "bytes": 0,
                "over_8kb_warning": False,
            }
        if standalone:
            if not dry_run:
                dest.unlink()
            return {
                "ok": True,
                "action": "uninstall",
                "changed": True,
                "client": client,
                "lang": lang,
                "target": str(dest),
                "dry_run": dry_run,
                "bytes": 0,
                "over_8kb_warning": False,
            }
        existing = dest.read_text(encoding="utf-8-sig")
        updated, removed = remove_fenced_content(existing)
        if removed and not dry_run:
            dest.write_text(updated, encoding="utf-8")
        final_bytes = len(updated.encode("utf-8"))
        return {
            "ok": True,
            "action": "uninstall",
            "changed": removed,
            "client": client,
            "lang": lang,
            "target": str(dest),
            "dry_run": dry_run,
            "bytes": final_bytes,
            "over_8kb_warning": final_bytes > 8192,
        }

    block = render_fenced_block(lang)
    if standalone:
        new_content = f"{block}\n"
    else:
        existing = dest.read_text(encoding="utf-8-sig") if dest.exists() else ""
        new_content = merge_fenced_content(existing, block)

    if not dry_run:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(new_content, encoding="utf-8")

    final_bytes = len(new_content.encode("utf-8"))
    return {
        "ok": True,
        "action": "install",
        "changed": True,
        "client": client,
        "lang": lang,
        "target": str(dest),
        "dry_run": dry_run,
        "bytes": final_bytes,
        "over_8kb_warning": final_bytes > 8192,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Install or update FBD global engineering rules.")
    parser.add_argument(
        "--client",
        choices=["claude", "claude-rules", "gemini", "agents"],
        default="claude",
        help="Target AI coding client rules convention",
    )
    parser.add_argument(
        "--target",
        type=Path,
        default=None,
        help="Override destination file path",
    )
    parser.add_argument(
        "--lang",
        choices=["zh", "en"],
        default="zh",
        help="Rule language edition (zh or en)",
    )
    parser.add_argument(
        "--uninstall",
        action="store_true",
        help="Remove the managed FBD rules block (or standalone claude-rules file)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Preview action without writing files")
    args = parser.parse_args()

    result = install_rules(
        client=args.client,
        target=args.target,
        lang=args.lang,
        uninstall=args.uninstall,
        dry_run=args.dry_run,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
