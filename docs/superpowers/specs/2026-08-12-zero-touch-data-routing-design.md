# Zero-Touch Data Routing Design

## Goal

Make ordinary FBM Workspace data questions resolve from a fresh authoritative source without requiring the user to know about MCP, Superset, datasets, browser sessions, repository paths, or credentials. A failure of one access surface must trigger the next safe route automatically rather than an immediate refusal.

The representative acceptance question is: “Сколько сейчас в нашей базе данных каналов по TikTok, у которых в имени есть кириллическая А/а?”

## Current failure

The root router currently names FBM MCP as the only live analytics path. On this device no `fbm` MCP server is registered, so a new chat reports that live data is unavailable. The existing governed semantic layer also exposes only four aggregate datasets and cannot filter social channels by channel name.

Superset credentials are not stored in Git or the Workspace database. They are held in read-only `0600` files outside the repository and are consumed by the Workspace adapter. A chat must never retrieve or print those credentials.

## Chosen route order

### 1. Governed FBM tools

Every Codex installation used for this project should have the `fbm` MCP server registered as a required OAuth connection. Each user authenticates once with a personal FBM account. New chats then receive the current `fbm_*` tools without project-specific prompting.

For analytics the agent lists datasets, reads the current semantic definitions, translates the natural-language request into allowed metrics, dimensions, and filters, executes the query, and reports the metric period or retrieval time. It does not ask the user to choose a dataset or tool.

### 2. Browser fallback

If the FBM tools are absent, temporarily unavailable, or cannot express the requested safe read-only question, the agent automatically uses the available Browser capability. It selects the source from project guidance:

- social channels and FBM API data: `https://bi.fbmapi.ru`;
- Maxstat, YouTube, API, and MCP product analytics: `https://bi.mindful42.ru`.

The agent reuses an existing authenticated browser session, opens the relevant approved dataset in Superset Explore or a governed dashboard, applies the requested filters, and reads the resulting aggregate. Browser work stays in the background unless a login or other unavoidable user interaction blocks it.

Browser fallback is read-only. It must not use SQL Lab, change charts or datasets, save dashboards, create users, alter permissions, export data, inspect browser cookies/storage/passwords, or reveal source credentials. It must not access fields that are forbidden by the FBM data-classification and analytics policies.

If no authenticated session exists, the agent may open the login page and use browser-supported autofill. It must not read Superset credential files or copy passwords into chat context. A missing login is reported as a one-time device setup issue, not as a request for the user to identify a source or repeat technical steps for each question.

### 3. Honest failure

Only after both the governed tool route and permitted browser route fail may the agent report that current data is unavailable. The response states which capability is missing in plain language and requests at most the single action that cannot be automated, such as completing a one-time sign-in. Documentation and previous answers are never substituted for a fresh result.

## Governed analytics expansion

Add a safe aggregate channel-search dataset to the FBM semantic layer so common channel questions no longer require browser fallback. The dataset exposes only:

- a count metric for distinct channels;
- a filterable platform dimension;
- a filter-only normalized channel-name field supporting case-insensitive `contains`;
- source freshness or snapshot time.

The normalized name is usable for filtering but is not returned as raw channel rows by this query. Personal identifiers, profile links, descriptions, contacts, payments, revenue, authentication fields, and arbitrary SQL expressions remain unavailable.

The TikTok acceptance query translates to platform equals TikTok plus normalized channel name contains Cyrillic `а`, returning only the distinct count and freshness. Latin `a` and Cyrillic `а` are not silently conflated; the answer names which character was queried.

The exact Superset dataset identifier and source column names must be verified against the live source during implementation without printing production rows or credentials. If no existing safe dataset supports the operation, create or approve a source-side aggregate dataset before exposing it through Workspace.

## Project instructions

The root `AGENTS.md` gains a “live-data recovery ladder” requiring agents to exhaust safe automatic routes before asking the user for help. The analytics route explicitly invokes the Browser skill when FBM tools are missing or insufficient, rather than treating missing MCP as terminal.

The nested analytics semantic-layer documentation is updated to allow the constrained browser fallback. The existing “do not access Superset directly” rule remains the default for normal operation but no longer contradicts the root fallback.

The credential and authorization boundaries in the nested `AGENTS.md`, threat model, and security invariants remain unchanged. Instructions cannot make an unavailable tool appear, so configuration and smoke verification are part of implementation, not merely documentation.

## Setup and lifecycle

Implementation must:

1. register the `fbm` MCP endpoint in the local Codex configuration without embedding tokens or passwords;
2. repair private hostname/TLS reachability if `fbm.internal` is not resolvable;
3. perform the personal OAuth login once per user/device;
4. update the credential-free Codex configuration examples and tool allowlists;
5. verify a fresh chat can see the FBM read tools;
6. preserve Browser as an automatic fallback for safe questions outside the current semantic contract.

OAuth login or browser authentication may require one unavoidable interactive action on a new device. After that setup, ordinary read questions require no routing or authentication work from the user until credentials expire or are revoked.

## Errors and safety

- Do not claim that credentials are stored in the project database.
- Do not read, log, print, paste, or return source credential files.
- Do not bypass the governed interface using PostgreSQL, MinIO, container shells, backups, generic filesystem access, or generic SQL.
- A browser session does not expand the user's permitted data scope.
- Current values are fetched again for every current-state question.
- When freshness is unknown, say so instead of presenting an unqualified “сейчас”.

## Verification

The implementation is complete when all of the following are demonstrated with fresh evidence:

1. `codex mcp get fbm` reports an enabled remote server without displaying a secret.
2. A new project chat exposes the FBM read tools and can list permitted datasets.
3. The representative TikTok/Cyrillic-`а` question returns a fresh distinct count through the governed dataset.
4. With the FBM tool route deliberately unavailable, the same class of safe aggregate question is answered through an already authenticated Superset browser session.
5. With neither route authenticated, the chat asks only for the unavoidable one-time sign-in and does not suggest locating files, datasets, UUIDs, or passwords.
6. Static checks prove the router contains no volatile counts or credentials and preserves the direct-access prohibitions.
7. Focused authorization, query-policy, adapter, MCP response-leakage, and provisioning tests pass before the full relevant suite.
