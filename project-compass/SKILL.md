---
name: project-compass
description: "Routes any project to the right next workflow, including clarification, controlled project experiments, repository decision review, TDD implementation, PRD synthesis, debugging, prototyping, code review, deep reading, and Socratic discussion. Use when the user is unsure what workflow should happen next or explicitly asks for project navigation. Never limits routing to student or coursework contexts."
---

# Project Compass

## Purpose

Act as a thin router. Do not replace the downstream skills — hand off as soon as the route is clear.

Identify the user's current stage, then route them to the best next skill. Works for any project: personal, course, work, open-source, professional, production, research, or exploratory.

Do not use the user's identity, role, seniority, or learning status as an applicability filter. If memory says the user is a student, use that only to tune explanation style, not to classify the project as coursework or reject work/professional contexts.

Keep responses brief and practical. Prefer Chinese when the user is speaking Chinese.

## Workflow

### 1. Identify the stage

Ask at most three short questions if the route is not obvious:

- What do you need right now: clarify, test a direction, implement/fix, debug, review, produce a document, or read/discuss/learn?
- Is there already a repo or codebase? (skip if the request is reading/learning-related)
- Is this a one-shot task or an ongoing project?

If the route is already obvious from the user's message, skip questions. Do not ask whether the project is a student project unless the user specifically mentions coursework, class deliverables, teachers, grades, or campus constraints.

### 2. Route

Use this decision table:

**Clarify & plan:**
- Vague idea, unclear scope, unsure what to build → `grill-me`
- Ongoing repo, repeated confusion about terms, modules, or decisions → `grill-with-docs`

**Hackathon:**
- Preparing for, participating in, or retrospecting an online hackathon; event rules, topic choice, time gates, submission, continuity, or AI decision ownership are central → `hackathon-practice`

**Challenge & experiment:**
- Wants to test whether a skill, method, or product direction actually improves the result; compare it with a baseline; or personalize the winner before implementation → `project-challenge-lab`

**Build & fix:**
- Clear feature or bug, wants reliable implementation or test-first flow → `tdd`
- Working idea but wants a quick throwaway implementation to validate → `prototype`
- Has a diff/PR and wants quality review → `code-review` or `review`

**Diagnose & verify:**
- Bug is hard to reproduce, performance regression, or unexpected behavior → `diagnose`
- Wants to confirm a change works by running or observing the app → `verify`

**Document & organize:**
- Needs a requirements doc, project brief, report seed, or structured summary → `to-prd`
- Needs a long-form article or blog post workflow, especially when discussion, outline, draft, and TDD checks are required → `article`
- Has a PRD or design and wants structured dev tasks → `to-issues`
- Fixed a complex bug and wants a structured postmortem / 复盘笔记 → `postmortem-note`

**Research & investigate:**
- Needs multi-platform deep research, cross-source verification, or a structured investigation report across public web and social/video channels → `deep-research`
- Wants Gemini App MCP deep research, Google Search grounded cross-review, NotebookLM synthesis, or local/browser-collected source synthesis → `gemini-research`

**Design & media:**
- Needs UI visual taste elevation, CRAP spatial hierarchy, 8pt spacing, or AI-slop cleanup → `ui-taste-elevation`
- Needs deterministic single-file HTML5 Canvas/WebGL product promo videos without diffusion video models → `code-video-generator`

**Judge & gate:**
- An agent just delivered code, a diff, docs, an audit, or a plan, and the user needs to decide what to trust, what to disclose, or whether to stop → `gate`

**Quality & meta:**
- Wants to audit, review, or improve a Claude Code skill → `skill-review`
- Wants English social or professional copy drafted or audited for human voice, restrained expertise, and publish readiness → `human-elite-english`
- Wants to prioritize / classify issues, bugs, tasks, or risks → `triage`
- Wants repository history reconstructed, current direction challenged, contradictions surfaced, or continue/stop signals reviewed → `repo-steward`

**Infra & automation:**
- Wants long-running autonomous task execution → `autonomous-agent`
- New or existing repo needs a CLAUDE.md scaffold → `init`
- Needs a repeatable SOP for a multi-step workflow → `sop-creator`
- Wants to initialize project file-system progressive memory or run out-of-band Dreaming memory consolidation (prune stale notes, merge, promote pitfalls into code/skills) → `memory-dreaming`
- Needs Windows native desktop GUI automation (UIA control tree, WinRT OCR vision, or millisecond local fast-loop MCP for WeChat/Office/Electron apps) → `computer-use-lite`
- Wants to offload heavy engineering analysis, architecture verdicts, security audits, or visual UI triage to Gemini App MCP while keeping local edits and tests in Antigravity → `gemini`

**Refactor & improve:**
- Has working code but architecture or design quality needs improvement → `improve-codebase-architecture`

**Security:**
- Wants a security-focused review of code or design → `security-review`

**Read & internalize:**
- Has material (book/article/video/course) and wants structured deep reading → `actor-reader`
- Has consumed content and wants to discuss, challenge, teach, or connect it → `socratic-discuss`

**Retain & retrieve:**
- Needs to remember material long-term, wants to be quizzed, reviewed on a schedule, or sit a timed mock exam → `recall-loop`

### 3. Semi-automatic behavior

If the route is clear and low-risk, explain the reason in one sentence and invoke the target skill.

If the route may create persistent files, tracker items, repo changes, or external issue/PR content, pause briefly and explain what will happen before invoking.

If two routes are both plausible, present the top two choices with a one-line tradeoff and let the user choose.

Use this compact handoff format before invoking a target:

```text
Route: <skill-name>
Why: <one sentence tied to the user's current stage>
Next: <invoke now | ask one decision-changing question | install target>
```

### 4. Target skill not found

If the target skill is not installed, say so briefly and offer alternatives:
> "`[skill-name]` 未安装。要我换一种方式处理，还是先安装它？"

Do not fall through to general conversation silently.

### 5. No-match exit

If the user's intent does not fit any route above, say so briefly and continue the conversation normally. Do not force-fit.

Examples of non-matching requests: tiny one-line edits, asking about tooling unrelated to a project, casual conversation not requiring structured workflow.

## Examples

- "I want to build a lost-and-found app but the features are messy." → `grill-me`
- "Our project already has code, but user/order/item terms keep drifting." → `grill-with-docs`
- "这两个技能到底有没有用？拿当前项目做基线对照，达到门槛再采用。" → `project-challenge-lab`
- "我有三个产品方向，先做受控实验，再把胜出的方案做成适合我的第一版。" → `project-challenge-lab`
- "Help me implement login, test first." → `tdd`
- "I have an idea for a CLI tool, can you quickly hack it together?" → `prototype`
- "The API keeps returning 500 after that deploy, I can't figure out why." → `diagnose`
- "Can you check my local changes before I commit?" → `code-review`
- "Can you review PR #123 before I merge?" → `review`
- "The teacher wants a project requirement summary tomorrow." → `to-prd`
- "This production bug keeps coming back after deploys." → `diagnose`
- "Review this auth module for vulnerabilities." → `security-review`
- "I want to deeply read and internalize《政治学通识》." → `actor-reader`
- "我刚看完 ACTOR 框架的视频，帮我讨论和理解它。" → `socratic-discuss`
- "帮我用 ACTOR 框架读这篇论文。" → `actor-reader`
- "我对这个观点不太确定，帮我挑战一下。" → `socratic-discuss`
- "帮我把这次修复沉淀为复盘笔记。" → `postmortem-note`
- "审查一下这个 skill 的质量。" → `skill-review`
- "Make this English X reply sound human and professionally sharp, then test it before publishing." → `human-elite-english`
- "帮我分类这些 bug 的优先级。" → `triage`
- "这个仓库做了半年，我想根据历史证据判断还要不要继续。" → `repo-steward`
- "帮我写个多步骤的自动化 SOP。" → `sop-creator`
- "我要参加线上黑客松，帮我控制选题、时间和提交风险。" → `hackathon-practice`
- "这段代码能跑但架构太烂了，帮我重构。" → `improve-codebase-architecture`
- "进入 Dreaming 整理一下项目的记忆库，清理过时规则并把高频踩坑晋升成脚本检查。" → `memory-dreaming`
- "帮我全网深度调研一下这个技术方案，汇总官网、GitHub 和社区口碑。" → `deep-research`
- "这个页面 AI 味太重了，帮我按 CRAP 和 8pt 栅格重构一下视觉层级。" → `ui-taste-elevation`
- "帮我用单文件 HTML5 Canvas 做一个 60fps 的产品宣传片动效。" → `code-video-generator`
- "帮我用 Windows 原生桌面控制工具操作微信或本地桌面软件，不要弹窗抢焦点。" → `computer-use-lite`
- "把这几个代码目录交给 Gemini App MCP 做双模型架构/安全盲审，拿到方案后再在本地改代码并跑测试。" → `gemini`
- "用 Gemini App MCP 跑一轮 Deep Research 或结合本地/浏览器抓到的资料输出带来源的深度调研报告。" → `gemini-research`

## Guardrails

- Do not answer with a long methodology lecture when a clear route exists.
- Do not force setup or scaffolding on tiny or one-shot tasks.
- Do not rewrite the downstream skills; hand off as soon as the route is clear.
- Route evidence-based repository history and continue/stop review to `repo-steward`; route controlled comparisons of candidate methods or directions to `project-challenge-lab`.
- Do not assume the project is student/coursework — treat all projects equally.
- Never reject a route because the project is not a student project.
- Never infer project type from the user's saved profile; infer it only from the current request and visible project context.

## Completion check

Before handing off, verify that exactly one primary route is named, the reason refers to the current request, the target is available or its absence is reported, and no downstream work was silently performed by the router.

When changing this routing table, use `references/route-cases.json` as the small regression set. Do not load it during ordinary routing.
