# Deep Research Orchestrator (Agent-Reach + Subagent Funnel)

An upper-layer deep-research orchestration skill built on top of [Agent-Reach](https://github.com/Panniantong/Agent-Reach). It solves two common issues when using AI agents for multi-platform research:

1. **Shallow summaries**: Single-turn search stops at top-5 titles/snippets instead of reading full posts, comment trees, and video subtitles.
2. **Token burn**: Dumping raw HTML, JSON, and long video transcripts into the primary high-reasoning model drains context and quota fast.

---

## Architecture: High-Thinking Planner + Concurrent `flash`/Hydrogen Scouts

```text
+-----------------------------------------------------------------------+
|  Main Orchestrator (High-Thinking Model, e.g. Neon High / Opus / Pro) |
|  1. Decompose topic into 3-5 orthogonal sub-questions (CN + EN)       |
|  2. Dispatch staggered parallel scouts (respecting browser locks)     |
|  3. Audit gaps & conflicts -> Round-2 targeted follow-up              |
|  4. Synthesize report -> <OUTPUT_DIR>/<topic>_<date>.md               |
+-------------------+-------------------------+-------------------------+
                    |                         |
        (non-browser channels)     (staggered browser channels)
                    v                         v
      +--------------------------+  +--------------------------+
      | reach-scout (flash tier) |  | reach-scout (flash tier) |
      | e.g. Gemini 4 Hydrogen   |  | e.g. Gemini 4 Hydrogen   |
      |                          |  |                          |
      | - Public Web / Exa / GH  |  | - XHS / V2EX / Bilibili  |
      | - Mandatory full-text &  |  | - OpenCLI read-only      |
      |   comment deep reading   |  |   subtitle/summary/reply |
      +-------------+------------+  +-------------+------------+
                    |                             |
                    +--------------+--------------+
                                   |
        Raw transcripts & dumps    |    <=500-word structured
        stay out of vault          |    evidence cards only
                                   v
      ~/.agent-reach/research/     ->   Main Orchestrator Context
```

---

## Prerequisites

1. **[Agent-Reach](https://github.com/Panniantong/Agent-Reach) `>= 1.6.1`** installed and configured (`agent-reach doctor --text` to inspect channel readiness).
2. **(Optional) [OpenCLI](https://github.com/jackwener/OpenCLI) `>= 2.0.0`** for browser-backed walled-garden channels (`xiaohongshu`, `twitter`, `boss`) and read-only Bilibili `subtitle` / `summary` / `comments` fallback.
3. **(Optional)** Your AI client's native web search / Exa / PDF-to-Markdown tools.

---

## Installation

### Antigravity (`~/.gemini/config/`)

1. Copy the skill folder to your global skills directory:
   - `deep-research/` -> `~/.gemini/config/skills/deep-research/`
2. Copy the custom subagent definition to your global agents directory:
   - `deep-research/agents/reach-scout.md` -> `~/.gemini/config/agents/reach-scout.md`

### Claude Code (`~/.claude/`)

Run the repository installer from the `fbd-skill` root:

```bash
python scripts/install_skills.py --skills deep-research
```

Then copy `deep-research/agents/reach-scout.md` into `~/.claude/agents/reach-scout.md` (adjusting `model` if your client uses `haiku` or `sonnet`).

---

## Local Customization (Obsidian / Report Path)

By default, `deep-research` keeps raw scrapes outside your notes in `~/.agent-reach/research/` and writes polished reports to `./research-reports/`.

To route finished reports straight into your Obsidian Inbox (for example `<YOUR_OBSIDIAN_VAULT>/00_Inbox/`), add a short local override note in your personal rules or local copy of `SKILL.md`:

```markdown
- Personal Deep Research `<OUTPUT_DIR>`: `<YOUR_OBSIDIAN_VAULT>/00_Inbox/`
```

Keeping raw transcripts in `~/.agent-reach/research/` and polished Markdown reports (with YAML frontmatter `type: ai-research`, `status: draft`) in `00_Inbox/` prevents noisy scrapes from polluting Obsidian global search while preserving `[[wikilink]]` compounding.
