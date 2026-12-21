---
name: gemini-research
description: "Route multi-step deep research, source synthesis, literature-style reporting, or web-heavy investigation through an Antigravity local/browser collector + Gemini App MCP research brain workflow."
---

# Gemini Research Route (Antigravity Collector + Gemini App Research Brain)

Use `gemini-app` MCP as the default research and synthesis engine (consuming the Gemini Web/Desktop subscription pool) so heavy web research and long-context synthesis do not burn Antigravity quota.

## Decision Rules

1. **Mandatory primary route**: When `gemini-app` MCP is available, route research synthesis through `gemini_ask` rather than doing full web synthesis inside Antigravity.
   - *Standard multi-angle research*: call `gemini_ask` with `feature: "default"`, `model` omitted (or `"Auto"`), no `sessionKey`/`conversationId`, and no `crossReview: false` so automatic `Carbon High` + `Neon High` dual-model cross-review runs with Google Search. Pass `includeSources: true` when URL citations are required.
   - *Deep multi-step reports*: call `gemini_ask` with `feature: "deep_research"`, `wait: false`, `includeSources: true`, and `saveToFile` pointing to the target `.md`/`.txt` path (unless the user forbids filesystem writes). `researchPlanAction` defaults to `"auto_confirm"`.
   - *NotebookLM grounded research*: discover notebooks with `gemini_list_notebooks` (if exposed) and pass `notebookIds` (up to 5) into `gemini_ask`.
2. **Hands + Brain collaboration & safe uploads (`files`)**:
   - When the task requires local documents/directories or authenticated/JS-interactive pages that Gemini Web cannot fetch directly, first collect the raw content locally using Antigravity file tools or Playwright/browser subagent. If filesystem writes are allowed, save sanitized files and pass those local paths via `gemini_ask(files=[...])` (maximum 10 paths; split larger sets into valid batches). If the user forbids all filesystem writes, pass verified existing files or in-memory sanitized content only—do not save captures or create staging files.
   - Inspect all outbound content (including nested files, prompts, logs, and captures) before uploading. Prefer an allowlisted set of verified files or a sanitized staging directory. Exclude `.env*` files, credentials, private keys, API tokens, session cookies, authorization headers, raw browser profiles, storage state, and sensitive authenticated captures. If contents cannot be verified, do not upload them.
3. **Async polling & plan-approval lifecycle**:
   - For `wait: false` or 135s-handed-off jobs, poll only outstanding running jobs with `gemini_poll` (`jobId` or batch `jobIds`, 1–10 nonempty IDs, `waitMs: 120000`).
   - Because batch polling returns all snapshots when **any** job finishes or awaits plan confirmation, remove terminal jobs (completed/failed/cancelled) from the polling set after each response and suspend polling for paused jobs until confirmation. Stop when no runnable jobs remain.
   - Use `researchPlanAction: "pause"` only when explicit plan review is required. Wait for user approval before calling `gemini_poll(jobId=..., action="confirm_research_plan")`, and do not repeatedly poll a paused job.
   - On persistent polling errors, stop and report the affected `jobId`(s) and exact error; do not automatically resubmit the original `gemini_ask`.
   - Do not assume `~/.agents/scripts/gemini-cli.mjs` exists; only invoke an external wait script if verified present.
4. **Pool hygiene**:
   - Omit `authUser` to preserve multi-account pool failover.
   - Never pass `bringToFront: true` (on `gemini_status`).
   - Keep `keepInHistory: false` (default) for one-shot tasks unless persistence is explicitly requested.
5. **Failure classification & explicit fallback**:
   - Fix schema/validation errors and retry before considering fallback.
   - If `gemini-app` MCP fails or is unavailable, check `gemini_status(ensureOpen=false)` when callable; if `gemini_status` itself is unavailable, report the original connection or tool-discovery error.
   - Fall back to Antigravity's built-in web search only after confirmed failure or unavailability, and explicitly disclose the fallback reason.
6. **Mixed-task ownership & epistemic rigor**:
   - `/gemini-research` owns standalone research reports and delegated external evidence collection/synthesis. When invoked to support an engineering task from `/gemini`, return findings directly to the original engineering workflow without recursively invoking `/gemini`.
   - Strictly distinguish sourced claims (with citations/evidence) from your own interpretation, and note confidence and open questions.

## Execution

- Frame a tight research question and explicit deliverable scope.
- **Strict no-write handling**: If the user forbids all filesystem writes, do not create staging files, save captures, or pass `saveToFile` or `downloadImagesDir`. Set `maxResponseChars` explicitly (up to `500000`) on `gemini_ask` and applicable `gemini_poll` calls to avoid the documented automatic response-saving condition, and use verified existing files or in-memory sanitized content only. If zero-write execution cannot be guaranteed, disclose the limitation and do not invoke the affected operation.
- When filesystem writes are allowed, prefer `saveToFile` for long reports. When `maxResponseChars` is omitted, responses exceeding 2000 characters are automatically saved to local cache or `saveToFile`, returning a compact outline and preview.
- When `gemini_ask` or `gemini_poll` returns a compact outline and preview, read the full saved Markdown before synthesizing findings, cross-checking claims, or claiming complete coverage. If the full response is inaccessible, disclose the incomplete coverage.
- Cross-check key claims before finalizing.

## Output

- Start with a concise synthesis answering the user's question directly.
- Separate verified sourced findings from interpretation/recommendations, and list key sources or evidence points.
- If the `gemini-app` route was unavailable, state exactly what failed and what is missing.
