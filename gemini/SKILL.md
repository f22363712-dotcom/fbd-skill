---
name: gemini
description: "Route coding, debugging, repo inspection, refactoring, or general engineering work through an Antigravity local hands + Gemini App MCP reasoning brain workflow."
---

# Gemini Main Route (Antigravity Hands + Gemini App Brain)

Use the `gemini-app` MCP server as the primary heavy-reasoning brain (consuming the Gemini Web/Desktop subscription pool) while Antigravity acts as the local hands and orchestrator.

## Role Split

- **Antigravity (local hands)**: Read/search/edit local files, inspect git state, run shell commands/tests, and capture authenticated or interactive web pages via Playwright or the built-in browser.
- **`gemini-app` MCP (offloaded reasoning brain)**: Handle large-context code/repo audits (1M+ context), architecture/design decisions, root-cause debugging, security/logic reviews, visual UI defect audits, and long-form drafting via `gemini_ask`.

## Decision Rules

1. **Default to `gemini-app` MCP (`gemini_ask`)** for non-trivial engineering analysis, repo audits, architecture tradeoffs, debugging hypotheses, security reviews, and multi-screenshot UI reviews.
2. **Safe outbound uploads (`files`)**:
   - Pass up to 10 local file or directory paths (`files` maxItems: 10; prefer clean source directories over `.zip` for code audits).
   - Before calling `gemini_ask`, inspect the actual outbound content—including nested files in directories, prompts, logs, and screenshots.
   - Prefer an allowlisted set of verified files or a sanitized staging directory over raw root folders.
   - Exclude `.env*` files, credentials, private keys, API tokens, session cookies, authorization headers, raw browser profiles, storage state, and authenticated page captures containing secrets. If contents cannot be verified, do not upload them.
3. **Model & preset selection**:
   - Dual-Model Cross-Review (`Carbon High` + `Neon High`) auto-activates only when `feature: "default"`, `model` is omitted (or `"Auto"`), neither `sessionKey` nor `conversationId` is set, and `crossReview: false` is not passed.
   - Use `preset: "arch_decision"` for architecture/tradeoff verdicts, `preset: "security_audit"` for P0/P1 security/race/auth audits, and `preset: "vision_audit"` for fast single-pass `Neon` visual triage on `>=2` UI screenshots.
   - Pass `model: "Neon"` or `crossReview: false` only for trivial quick lookups, `feature: "create_image"`, or multi-turn `sessionKey`/`conversationId` threads. Avoid `Hydrogen`.
4. **Hygiene & pool failover**:
   - Omit `authUser` so automatic multi-account pool failover works.
   - Never pass `bringToFront: true` (on `gemini_status`).
   - Keep `keepInHistory: false` (default) for one-shot tasks unless persistence is explicitly requested.
   - When `maxResponseChars` is omitted, responses exceeding 2000 chars are automatically saved to local cache (or `saveToFile`) and return a compact outline+preview.
   - When `gemini_ask` or `gemini_poll` returns a compact outline and preview, read the full saved Markdown before issuing a final verdict, applying recommendations, or claiming complete coverage. If the full response is inaccessible, disclose the incomplete coverage.
5. **Async polling lifecycle**:
   - Default to `wait: true` (auto-hands off to async `jobId` at 135s) or use `wait: false` (with `saveToFile` when writes are allowed) for heavy tasks.
   - Poll only outstanding running jobs with `gemini_poll` (`jobId` or batch `jobIds`, 1–10 nonempty IDs, `waitMs: 120000`) instead of tight short-interval polling.
   - Because batch polling returns all snapshots as soon as **any** job finishes or awaits plan confirmation, remove completed/failed/cancelled jobs from the polling set after each response and suspend polling for any job awaiting confirmation until resumed. Stop when no runnable jobs remain.
   - On persistent polling errors, stop and report the affected `jobId`(s) and exact error; do not automatically resubmit the original `gemini_ask`.
   - Do not assume `~/.agents/scripts/gemini-cli.mjs` is installed; only invoke an external wait script if verified present.
6. **GemLatch & mixed-task ownership**:
   - Do not route to GemLatch by default (it is an optional local workspace file-exec MCP for external clients, not a Gemini subscription compute route). Only use it if the user explicitly requests it and it is running.
   - Engineering changes, debugging, and repository verdicts remain owned by `/gemini`. For standalone research reports or delegated external evidence collection, use `/gemini-research` and return its findings to `/gemini` without recursively invoking `/gemini`.
7. **Failure classification & honest reporting**:
   - Fix schema/validation errors and retry before treating a call as an outage.
   - If `gemini-app` MCP fails or disconnects, check `gemini_status(ensureOpen=false)` when callable; if `gemini_status` itself is unavailable, report the original connection or tool-discovery error.
   - Do not silently substitute another reasoning engine or pretend `gemini_ask` ran.

## Execution Loop

1. **Classify mode first**: Determine whether the request is analysis-only, strict no-write, or requires code changes before collecting context or invoking tools.
2. **Enforce strict no-write constraints**: If the user forbids all filesystem writes, do not create staging files, save captures, or pass `saveToFile` or `downloadImagesDir`. Set `maxResponseChars` explicitly (up to `500000`) on `gemini_ask` and applicable `gemini_poll` calls to avoid the documented automatic response-saving condition, and use verified existing files or in-memory sanitized content only. If zero-write execution cannot be guaranteed, disclose the limitation and do not invoke the affected operation.
3. **Collect verified context**: Use Antigravity locally to locate target files, gather minimal reproducible logs/screenshots, and verify outbound content contains no secrets.
4. **Call `gemini_ask`**: Pass an explicit task, verified paths in `files` (max 10), and the appropriate `preset` (or default dual-model cross-review). For analysis-only requests, prohibit workspace edits, workspace `saveToFile` targets, and state-mutating commands.
5. **Read full output & branch on mode**: If the response is a compact outline+preview, read the full saved Markdown first (or disclose incomplete coverage if inaccessible).
   - *Analysis-only*: Keep workspace state read-only and summarize the converged findings concisely.
   - *Implementation*: Review the returned diagnosis/plan against the actual workspace, apply minimal local edits with Antigravity, and run local build/test checks to verify.

## Output

- Summarize the converged findings, applied edits (if any), and verification results concisely.
- If `gemini-app` MCP is unavailable, state the exact error and what needs to be started or reconnected.
