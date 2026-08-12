# Root Agent Router Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Create a root `AGENTS.md` that makes every FBM Workspace chat discover the current implementation, choose the governed source automatically, and fetch fresh permitted data without asking the user to navigate the project.

**Architecture:** The root file is a stable routing contract rather than a store of business facts. It delegates implementation rules to the nearest nested `AGENTS.md`, routes live questions to the existing FBM MCP tools, and uses repository documentation only for stable definitions and engineering context.

**Tech Stack:** Codex `AGENTS.md`, Git worktrees, FBM OAuth/MCP tools, Markdown documentation.

## Global Constraints

- Keep the product name `FBM Workspace`.
- Do not store changing counts, current customer lists, statuses, analytics values, or other volatile facts in `AGENTS.md`.
- Minimize user work: discover sources, paths, worktrees, identifiers, and suitable read tools without asking the user.
- Query current facts again for every request and label their period or retrieval time when relevant.
- Never bypass governed interfaces through direct PostgreSQL, MinIO, container, secret-file, generic SQL, shell, filesystem, or finance-schema access.
- Preserve all restrictions in the nearest nested `AGENTS.md`; the root file may add requirements but never weaken them.
- Do not expose credentials, secrets, raw private documents, unrestricted rows, salaries, individual rates, or exact finance data.

---

### Task 1: Root routing contract

**Files:**
- Create: `AGENTS.md`
- Verify against: `docs/superpowers/specs/2026-08-12-root-agent-router-design.md`
- Verify tool names against: `.worktrees/fbm-workspace-mvp/docs/openapi/mcp-tools.json`

**Interfaces:**
- Consumes: Git worktree metadata, the nearest nested `AGENTS.md`, relevant repository documentation, and the current user's governed FBM MCP connection.
- Produces: project-wide instructions inherited by every chat opened under `/Users/codima/Documents/Codex/atf`.

- [ ] **Step 1: Verify the routing contract does not exist yet**

Run:

```bash
test -f AGENTS.md
```

Expected: exit status `1`, proving the root instruction is absent before implementation.

- [ ] **Step 2: Create the minimal root instruction**

Create `AGENTS.md` with this content:

```markdown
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

- Current clients, projects, and tasks: use `fbm_list_projects` and `fbm_get_project` through the current user's FBM connection.
- Internal normative or product rules: use `fbm_search_knowledge`. Cite the document title, version, heading or locator, and effective date when returned.
- Contracts, counterparties, terms, amounts, obligations, and risks: use `fbm_search_contracts`.
- Current analytics: first use `fbm_list_datasets`, consult the active `docs/analytics-semantic-layer.md` for metric meaning, then use `fbm_query_dataset` with allowed fields and filters.
- Product cost summaries: use `fbm_get_product_cost_summary`; never infer individual compensation from a team result.
- Product behavior, architecture, operations, security, and implementation status: use the active worktree documentation and verify against code or fresh test output when the question requires it.
- Code changes and diagnostics: work in the relevant active worktree and follow its nearest `AGENTS.md`.

Use the available governed FBM tools rather than asking the user which source to choose. If a named tool is not exposed in the current session, inspect the configured FBM integration safely. If the integration is unavailable or authorization is missing, explain the limitation and the single user action required; do not silently replace live data with repository examples.

## Freshness rules

- Query live data again for every request that asks for current state, totals, statuses, availability, or recent activity.
- Never present a value from chat history, documentation, tests, fixtures, or an earlier tool result as current.
- Include the metric period, effective date, source freshness, or retrieval time when it materially affects the answer.
- If the source is stale, unavailable, unauthorized, or ambiguous, say so plainly. Use documentation to explain definitions, never to manufacture a current value.
- Ask a clarifying question only after safe discovery leaves a material ambiguity that would change the result or action.

## Safety and authorization

- Every answer remains limited by the current user's identity, role, project grants, dataset grants, field allowlists, and response limits.
- Prefer approved FBM MCP or application interfaces. Do not bypass them through direct PostgreSQL, MinIO, Docker/container, secret-file, backup, raw filesystem, generic SQL, shell, environment, or finance-schema access merely because local access is technically possible.
- Do not expose credentials, secrets, tokens, raw private documents, unrestricted source rows, salaries, individual rates, or exact finance data.
- Read-only discovery and fresh governed queries may run automatically. Side effects, writes, exports, security controls, deployments, and destructive actions still follow their normal confirmation and authorization rules.
- When an authorized interface fails, report it as unavailable instead of widening the access path.

## User-facing answers

- Lead with the result in plain language.
- Hide internal routing details, paths, UUIDs, and tool mechanics unless the user asks or they are necessary to resolve a problem.
- Distinguish clearly between live data, repository documentation, synthetic fixtures, and inference.
- Minimize follow-up work: provide the useful answer and the relevant freshness or source context in the same response.
```

- [ ] **Step 3: Verify required routing and safety clauses**

Run:

```bash
test -f AGENTS.md
rg -q 'git worktree list' AGENTS.md
rg -q 'fbm_list_projects' AGENTS.md
rg -q 'fbm_search_knowledge' AGENTS.md
rg -q 'fbm_search_contracts' AGENTS.md
rg -q 'fbm_list_datasets' AGENTS.md
rg -q 'fbm_query_dataset' AGENTS.md
rg -q 'Query live data again for every request' AGENTS.md
rg -q 'Do not bypass them through direct PostgreSQL' AGENTS.md
! rg -n 'accounts.User=[0-9]|workspace.Project=[0-9]|contracts.Contract=[0-9]|active_youtube_channels[^a-zA-Z_]*[0-9]' AGENTS.md
```

Expected: exit status `0`; every required source route and safety clause is present, and no volatile inventory value is embedded.

- [ ] **Step 4: Review instruction scope and formatting**

Run:

```bash
git diff --check
sed -n '1,260p' AGENTS.md
```

Expected: no whitespace errors; the file is self-contained, contains no placeholder text, does not contradict the design, and delegates nested implementation rules to the nearest `AGENTS.md`.

- [ ] **Step 5: Commit the router**

Run:

```bash
git add AGENTS.md docs/superpowers/plans/2026-08-12-root-agent-router.md
git commit -m "docs: add root agent router"
```

Expected: one commit containing only the root router and its implementation plan.
