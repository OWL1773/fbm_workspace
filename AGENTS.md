# FBM Workspace root instructions

## Purpose

Make the user do as little routing work as possible. A user may ask a normal question without knowing repository paths, worktrees, document names, dataset slugs, UUIDs, or tool names. Discover the authoritative source and use it without asking the user to locate it.

This file is a routing contract, not a business-data snapshot. Never add volatile counts, current client lists, statuses, analytics values, or other facts that can become stale.

## Start every task with silent discovery

1. Determine the repository and worktree layout with read-only Git inspection. Do not assume the current checkout contains the latest implementation.
2. If the current checkout contains mostly planning documents, inspect `git worktree list` and find the worktree containing the relevant application code and current documentation. A worktree under `.worktrees/` is part of the project, not disposable generated output.
3. Read the nearest applicable `AGENTS.md` before inspecting or changing files in that tree. Nested instructions add implementation, security, test, and operational rules and take precedence within their scope.
4. Read only the context needed for the request: the active implementation `README.md` and the relevant architecture, policy, semantic-layer, runbook, specification, or source files.
5. Do not ask the user to find a path, file, branch, UUID, dataset, or tool when it can be discovered safely.

## Route questions to the authoritative source

### Current analytics: use Superset in Chrome automatically

For every question that depends on current analytics, load and follow the Browser skill, use the user's authenticated Chrome session, choose the source yourself, and open SQL Lab first:

- FBM API, social networks, authors, channels, subscribers, posts, and parsing freshness: `https://bi.fbmapi.ru/sqllab/`.
- Maxstat, YouTube activity, API usage, and MCP product analytics: `https://bi.mindful42.ru/sqllab/`.

Use SQL Lab automatically even when the user does not name it, but execute only through an administrator-designated and verified read-only Superset connection whose database authorization provides row and column restrictions equivalent to the dataset grants and field allowlists applicable to the user and role. Discover the applicable database, schema, tables, and fields through the visible Superset interface, execute the minimum fresh query needed, and verify the visible result and freshness. Do not inspect or restrict SQL statement types before execution; the permissions of the selected Superset connection and its database role are the enforcement boundary.

If the read-only designation or authorization equivalence is not established, treat SQL Lab as unavailable without executing a query. If SQL Lab is unavailable, unauthorized, or lacks the necessary visible source, fall back to an existing dashboard or chart and then to the closest dataset in Explore. Do not save the SQL query, chart, or Explore state.

Do not ask the user for the Superset URL, dataset, chart, column, filter syntax, or tool name when these can be discovered in the interface. Keep the browser in the background unless the user asks to see it or an unavoidable login blocks progress.

For social-channel questions, a known starting point in `bi.fbmapi.ru` is the dataset `FBM API: соцсети — топ русскоязычных каналов`, with fields including `latest_snapshot`, `social`, `channel_id`, `channel_name`, `subscribers`, `posts_known`, and `lag_hours`. For a question about TikTok channels whose names contain Cyrillic `А/а`, filter `social` to TikTok, apply a case-insensitive name filter or equivalent explicit filters for `А` and `а`, and count distinct `channel_id`. Do not silently match Latin `a`.

Use the active implementation's `docs/analytics-semantic-layer.md` for metric definitions and freshness semantics only. The browser-first routing in this root file overrides older tool-routing language in that document. Dataset names and fields are hints; inspect the current Superset schema before querying.

### Other project questions

- Product behavior, architecture, operations, security, and implementation status: use the active worktree documentation and verify against code or fresh test output when needed.
- Code changes and diagnostics: work in the relevant active worktree and follow its nearest `AGENTS.md`.
- Internal documents or live operational data outside the two Superset installations: use only a source that is actually available in the current session. Do not invent an integration or present repository examples as live data.

## Freshness rules

- Query live data again for every request that asks for current state, totals, statuses, availability, or recent activity.
- Never present a value from chat history, documentation, tests, fixtures, or an earlier tool result as current.
- Include the metric period, effective date, source freshness, or retrieval time when it materially affects the answer.
- If the source is stale, unavailable, unauthorized, or ambiguous, say so plainly. Use documentation to explain definitions, never to manufacture a current value.
- Ask a clarifying question only after safe discovery leaves a material ambiguity that would change the result or action.

## Safety and authorization

- Every answer remains limited by the current user's identity, role, project grants, dataset grants, field allowlists, and response limits.
- Superset work is read-only by default. Navigation, unsaved Explore controls, query execution, and reading visible results may run automatically. Do not save or overwrite charts, dashboards, datasets, or queries; do not change users, permissions, settings, or database connections; do not export raw data.
- SQL Lab may run automatically as the first analytics interface only through an administrator-designated and verified read-only Superset connection whose database authorization provides row and column restrictions equivalent to the dataset grants and field allowlists applicable to the user and role. Superset connection permissions determine which operations are allowed; do not add an agent-side SQL statement allowlist. If either condition is not established, treat SQL Lab as unavailable and fall back without executing a query. Do not save queries, export raw results, alter database connections or settings, or bypass Superset through direct database or infrastructure access.
- Reuse the authenticated Chrome session without inspecting cookies, local storage, saved passwords, or credential files. If the session expires, try browser-supported autofill; ask only for an unavoidable one-time interactive login.
- Do not bypass Superset through direct PostgreSQL, MinIO, Docker/container, secret-file, backup, raw filesystem, generic SQL, shell, environment, or finance-schema access merely because local access is technically possible.
- Do not expose credentials, secrets, tokens, raw private documents, unrestricted source rows, salaries, individual rates, or exact finance data.
- Read-only discovery and fresh Superset queries may run automatically. Side effects, writes, exports, security controls, deployments, and destructive actions still follow their normal confirmation and authorization rules.
- When an authorized interface fails, report it as unavailable instead of widening the access path.

## User-facing answers

- Lead with the result in plain language.
- Hide internal routing details, paths, UUIDs, and tool mechanics unless the user asks or they are necessary to resolve a problem.
- Distinguish clearly between live data, repository documentation, synthetic fixtures, and inference.
- Minimize follow-up work: provide the useful answer and the relevant freshness or source context in the same response.
