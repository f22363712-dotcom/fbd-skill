# FBD Skill Collection

A curated set of [Claude Code](https://claude.ai/code) skills that turn probabilistic AI into reliable, auditable workflows.

> 👉 [中文版说明 →](docs/README_CN.md)

## Overview

This repository follows a **Router → Executor** two-layer architecture:

```
project-compass (Router) — identifies the stage and routes to the right skill
    │
    ├── sop-creator        — state-machine SOP generator
    ├── actor-reader       — structured deep reading (ACTOR framework)
    ├── socratic-discuss   — Socratic discussion partner
    ├── skill-review       — 8-dimension skill quality auditor
    ├── postmortem-note    — structured postmortem notes
    ├── repo-steward       — evidence-led repository reflection and dissent
    ├── human-elite-english — human, professionally sharp English with style TDD
    ├── project-challenge-lab — controlled project experiments and personalized first slices
    ├── gate               — agent-output judgment gate: decisions, blast radius, provenance
    ├── hackathon-practice — online hackathon evidence-delivery operating standard
    ├── recall-loop        — retrieval practice + spaced repetition + timed mock exams
    ├── memory-dreaming    — file-system progressive memory + out-of-band Dreaming consolidation
    ├── deep-research      — multi-platform deep research orchestrator (Agent-Reach + flash scouts)
    ├── ui-taste-elevation — starter CRAP + 8pt UI taste guide (Pro on SkillPay)
    ├── code-video-generator — starter code-driven 60fps HTML5 motion spec (Pro on SkillPay)
    ├── computer-use-lite  — Windows native dual-engine desktop MCP server & CLI (UIA + WinRT OCR + V3 fast-loop)
    ├── gemini             — Antigravity local hands + Gemini App MCP reasoning brain (cross-review & audits)
    ├── gemini-research    — Antigravity collector + Gemini App MCP Deep Research & NotebookLM synthesis
    └── ...                — routes to external skills (grill-me, tdd, diagnose, etc.)
```

## Skills

| Skill | Description |
|-------|-------------|
| [project-compass](project-compass/SKILL.md) | Project navigator — routes to the right next skill for your current stage |
| [sop-creator](sop-creator/SKILL.md) | Deterministic state-machine SOP generator — turns probabilistic AI into reliable automation pipelines |
| [actor-reader](actor-reader/SKILL.md) | ACTOR 5-step reading framework — your AI reading coach for deep internalization |
| [socratic-discuss](socratic-discuss/SKILL.md) | Socratic discussion companion — structured dialogue for deeper understanding |
| [skill-review](skill-review/SKILL.md) | Meta-skill auditor — evaluates skills across 8 dimensions with scored reports |
| [postmortem-note](postmortem-note/SKILL.md) | Structured postmortem notes — turns non-trivial fixes into searchable knowledge |
| [repo-steward](repo-steward/SKILL.md) | Quiet repository steward — reconstructs decisions, surfaces contradictions, and asks only decision-changing questions |
| [human-elite-english](human-elite-english/SKILL.md) | English writing and audit workflow — combines human voice, restrained expertise, nine-gate style TDD, and a deterministic checker |
| [article](article/SKILL.md) | Automatic article-writing workflow — turns materials into discussion, outline, draft, TDD checks, template cleanup, and final delivery |
| [project-challenge-lab](project-challenge-lab/SKILL.md) | Evidence-first project challenger — compares a candidate with a controlled baseline, then turns a supported winner into a personalized first slice |
| [gate](gate/SKILL.md) | Agent-output judgment gate — converts any delivery into a list of decisions a human must actually make, ranks them by blast radius, and reclaims decision provenance |
| [hackathon-practice](hackathon-practice/SKILL.md) | Online hackathon operating standard — turns event research, topic choice, time gates, continuity, delivery, and retrospectives into evidence-led practice |
| [recall-loop](recall-loop/SKILL.md) | Retrieval-practice loop — spaced repetition scheduling, Socratic questioning, and timed mock exams; the AI quizzes, never summarizes |
| [memory-dreaming](memory-dreaming/SKILL.md) | File-system progressive memory & Dreaming GC — maintains lean on-demand project memory and promotes recurring pitfalls into code gates or skills |
| [deep-research](deep-research/SKILL.md) | Multi-platform deep research orchestrator — splits queries, runs parallel flash/Hydrogen scouts with mandatory deep reading, cross-verifies gaps, and delivers structured reports |
| [ui-taste-elevation](ui-taste-elevation/SKILL.md) | Starter UI taste guide — applies CRAP principles, 8pt spacing rhythm, and AI-slop cleanup (Pro themes & blind Critic on SkillPay) |
| [code-video-generator](code-video-generator/SKILL.md) | Starter code-driven motion spec — deterministic single-file HTML5 Canvas animations with delta-time & zero-GC rules (Pro 60fps HTML master on SkillPay) |
| [computer-use-lite](computer-use-lite/SKILL.md) | Windows native desktop dual-engine MCP & CLI — cached UIA tree, WinRT OCR vision, pre-click background UIA probe, and local millisecond `vision_fast_run` loop ([Quick Start](computer-use-lite/README.md)) |
| [gemini](gemini/SKILL.md) | Engineering routing skill — pairs Antigravity local file/test/browser hands with `gemini-app` MCP dual-model cross-review, architecture verdicts, security audits, and UI triage |
| [gemini-research](gemini-research/SKILL.md) | Research routing skill — routes web-heavy synthesis, Deep Research, NotebookLM grounding, and locally collected sources through `gemini-app` MCP with strict citation & polling guardrails |

## Installation

Clone the repository anywhere, then run the installer. It places each bundled skill at Claude Code's expected `~/.claude/skills/<skill-name>/SKILL.md` path.

```bash
git clone https://github.com/f22363712-dotcom/fbd-skill.git
cd fbd-skill
python scripts/install_skills.py
```

Re-run with `--update` after pulling changes:

```bash
git pull
python scripts/install_skills.py --update
```

On Windows (PowerShell):

```powershell
git clone https://github.com/f22363712-dotcom/fbd-skill.git
Set-Location .\fbd-skill
python .\scripts\install_skills.py
```

Install only the two navigation and repository-review skills:

```bash
python scripts/install_skills.py --skills project-compass,repo-steward
```

`project-compass` contains routes to 15 external skills that are not bundled here. When a target is unavailable it reports the missing dependency and offers a fallback; see [skill_catalog.json](skill_catalog.json) for the exact split.

## Global Rules (`rules/` — Non-Skill Always-On Constitution)

Unlike on-demand skills, [`rules/`](rules/README.md) provides a slim (`< 4 KB`) cross-task engineering constitution (research-first verification, full-detail frontend specs, 3-try diagnostic retry with forced approach pivot, single-node rollback, file handoffs, and plain-language UIs).

Install safely via fenced comment markers (preserves your existing private rules, idempotent updates, clean `--uninstall`):

```bash
python scripts/install_rules.py --client claude        # ~/.claude/CLAUDE.md
python scripts/install_rules.py --client claude-rules  # ~/.claude/rules/fbd-agent-constitution.md
python scripts/install_rules.py --client gemini        # ~/.gemini/GEMINI.md
python scripts/install_rules.py --client agents        # ./AGENTS.md
python scripts/install_rules.py --client claude --lang en
```

## Usage

Invoke skills via slash commands in Claude Code:

- `/project-compass` — navigate to the right skill
- `/sop-creator` — generate an SOP workflow
- `/actor-reader` — start ACTOR reading framework
- `/socratic-discuss` — start a Socratic discussion
- `/skill-review` — review a skill's quality
- `/postmortem-note` — write a postmortem after a complex fix
- `/repo-steward` — review repository history, evidence, and stop/continue signals
- `/human-elite-english` — draft or audit publish-ready English copy
- `/article` — write an article or blog post with discussion-first drafting and TDD checks
- `/project-challenge-lab` — challenge a project direction, run a controlled comparison, and define a supported first slice
- `/hackathon-practice` — prepare, run, or retrospect an online hackathon with evidence and time gates
- `/memory-dreaming` — initialize project file-system memory or run Dreaming consolidation (prune, merge, promote)
- `/deep-research` — orchestrate multi-platform deep research with concurrent flash/Hydrogen scouts and structured reports
- `/ui-taste-elevation` — elevate UI visual hierarchy using CRAP and 8pt grid starter rules
- `/code-video-generator` — build deterministic single-file HTML5 Canvas motion graphics
- `/computer-use-lite` — control Windows native desktop apps safely via the bundled UIA + WinRT OCR MCP server
- `/gemini` — offload heavy engineering analysis and audits to Gemini App MCP while editing/testing locally
- `/gemini-research` — run Deep Research, grounded web synthesis, or NotebookLM research via Gemini App MCP

## Project Structure

```
fbd-skill/
├── skill_catalog.json         # bundled skills and external route targets
├── rules/                     # portable always-on engineering constitution (zh/en)
├── scripts/                   # skill & rule installers and catalog validator
├── tests/                     # catalog and installer checks
├── docs/
│   └── README_CN.md           # Chinese documentation
├── sop-creator/
│   ├── SKILL.md
│   ├── scripts/
│   ├── assets/
│   └── references/
├── project-compass/           # Router skill
│   └── SKILL.md
├── actor-reader/              # ACTOR reading framework
│   ├── SKILL.md
│   └── references/
├── socratic-discuss/          # Socratic discussion
│   ├── SKILL.md
│   └── references/
├── skill-review/              # Meta-skill auditor
│   ├── SKILL.md
│   └── RUBRIC.md
├── postmortem-note/           # Postmortem note generator
│   ├── SKILL.md
│   └── TEMPLATE.md
├── repo-steward/              # Evidence-led repository reflection
│   ├── SKILL.md
│   ├── agents/openai.yaml
│   └── references/evidence-cards.md
├── human-elite-english/       # Human, professionally sharp English style TDD
│   ├── SKILL.md
│   ├── references/tdd-rubric.md
│   ├── scripts/check_english.py
│   └── EXAMPLES.md
├── project-challenge-lab/     # Controlled project experiments
│   ├── SKILL.md
│   ├── agents/openai.yaml
│   └── references/evaluation-rubric.md
├── hackathon-practice/        # Online hackathon evidence-delivery workflow
│   ├── SKILL.md
│   └── references/
├── README.md                  # This file (English)
└── ARCHITECTURE.md            # Architecture documentation
```

## Borrow the Architecture, Not Just the Skills

The **real value** of this repository is the **router → executor architecture** and the skill design patterns, not an exhaustive collection you must install fully.

`project-compass` routes to many downstream skills. Nine skills live in this repository and 15 route targets are external. You can:

- **Bundled install** — install the eleven included skills with the repository installer
- **Selective borrowing** — adopt the architecture but swap in your own skills
- **Custom routing** — edit `project-compass/SKILL.md` to keep only the routes you need

Skills included in this repo: `project-compass`, `sop-creator`, `actor-reader`, `socratic-discuss`, `skill-review`, `postmortem-note`, `repo-steward`, `human-elite-english`, `project-challenge-lab`, `hackathon-practice`, `gate`.

## License

[MIT](LICENSE)
