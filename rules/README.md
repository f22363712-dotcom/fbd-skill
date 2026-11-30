# FBD Global Engineering Rules (`rules/`)

> Portable **always-on discipline** for AI coding and production agents — not a Skill.

Skills tell an agent **how to run a specific workflow** when invoked on demand. Rules live in your client's always-on rule file (`GEMINI.md`, `CLAUDE.md`, `.claude/rules/*.md`, or `AGENTS.md`) and enforce cross-task habits on every turn:

1. **Inspect reality first** before pitching plans or editing code.
2. **Pass cheap pre-gates** and specify **full frontend states** (layout, empty/loading/error/edge) instead of hand-waving UI.
3. **Diagnose retries & cap at 3**, then pivot to a different approach rather than repeating tweaks, with single-node rollback.
4. **Enforce hard script gates & honest "Unverified" reporting**.
5. **Use file handoffs & keep rules `<= 8 KB`** (code gates over prose).
6. **Speak plain language** in user-facing UIs and proposals.

## Rule Files

- Chinese (Primary): [agent-engineering-constitution.md](agent-engineering-constitution.md)
- English: [agent-engineering-constitution.en.md](agent-engineering-constitution.en.md)

## One-Line Installation

The installer wraps rules inside fenced markers (`<!-- fbd-rules:begin ... -->` ... `<!-- fbd-rules:end -->`) so your personal preferences in `GEMINI.md` / `CLAUDE.md` / `AGENTS.md` are **never overwritten**, upgrades are idempotent, and removal is clean.

```bash
# Claude Code global CLAUDE.md (~/.claude/CLAUDE.md)
python scripts/install_rules.py --client claude

# Claude Code standalone rule file (~/.claude/rules/fbd-agent-constitution.md)
python scripts/install_rules.py --client claude-rules

# Antigravity / Gemini global rules (~/.gemini/GEMINI.md)
python scripts/install_rules.py --client gemini

# Current repository AGENTS.md (./AGENTS.md)
python scripts/install_rules.py --client agents

# Install English edition (use --lang zh for Chinese, --dry-run to preview, --uninstall to remove)
python scripts/install_rules.py --client claude --lang en
```
