# SQL Lab First Analytics Routing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make SQL Lab the automatic first interface for current analytics in both FBM Superset installations while preserving the existing Superset, credential, export, and sensitive-data boundaries.

**Architecture:** Update the root routing contract only. The source-to-domain mapping remains unchanged, but each domain points first to `/sqllab/`; dashboards, charts, and Explore become fallbacks. Superset connection permissions enforce database operations without an agent-side SQL statement allowlist.

**Tech Stack:** Markdown policy documentation, Git, ripgrep.

## Global Constraints

- SQL Lab is the automatic first analytics path for `https://bi.fbmapi.ru/sqllab/` and `https://bi.mindful42.ru/sqllab/`.
- The agent does not inspect or restrict SQL statement types before execution; Superset connection permissions are authoritative.
- The agent must not save queries, export raw data, inspect credentials, alter BI settings, bypass Superset through direct storage access, or expose restricted data.
- Dashboards, charts, and Explore are fallbacks when SQL Lab is unavailable or insufficient.
- The routing document must not contain volatile analytics values.

---

### Task 1: Update and verify the root analytics routing policy

**Files:**
- Modify: `AGENTS.md`
- Reference: `docs/superpowers/specs/2026-08-13-sql-lab-first-routing-design.md`

**Interfaces:**
- Consumes: the existing subject-to-BI mapping and safety rules in the root routing contract.
- Produces: a root policy that sends current analytics to SQL Lab first and keeps dashboards, charts, and Explore as fallbacks.

- [ ] **Step 1: Demonstrate that the current policy does not satisfy the new routing contract**

Run:

```bash
rg -n 'https://bi\.(fbmapi|mindful42)\.ru/sqllab/' AGENTS.md
rg -n 'Do not use SQL Lab in the automatic workflow' AGENTS.md
```

Expected: the first command returns no matches; the second command finds the old prohibition.

- [ ] **Step 2: Replace the analytics routing section with SQL Lab-first behavior**

In `### Current analytics`, retain the subject mapping and replace the dashboard/Explore-first instructions with this policy:

```markdown
For every question that depends on current analytics, load and follow the Browser skill, use the user's authenticated Chrome session, choose the source yourself, and open SQL Lab first:

- FBM API, social networks, authors, channels, subscribers, posts, and parsing freshness: `https://bi.fbmapi.ru/sqllab/`.
- Maxstat, YouTube activity, API usage, and MCP product analytics: `https://bi.mindful42.ru/sqllab/`.

Use SQL Lab automatically even when the user does not name it. Discover the applicable database, schema, tables, and fields through the visible Superset interface, execute the minimum fresh query needed, and verify the visible result and freshness. Do not inspect or restrict SQL statement types before execution; the permissions of the selected Superset connection and its database role are the enforcement boundary.

If SQL Lab is unavailable, unauthorized, or lacks the necessary visible source, fall back to an existing dashboard or chart and then to the closest dataset in Explore. Do not save the SQL query, chart, or Explore state.
```

Update the surrounding routing text so it does not continue to describe dashboards or Explore as the preferred path.

- [ ] **Step 3: Replace the SQL Lab prohibition without weakening adjacent safeguards**

Remove:

```markdown
Do not use SQL Lab in the automatic workflow. If dashboards, charts, and Explore datasets cannot answer the question, report the missing dataset or field instead of composing arbitrary SQL.
```

Add a safety rule stating:

```markdown
SQL Lab may run automatically as the first analytics interface. Superset connection permissions determine which operations are allowed; do not add an agent-side SQL statement allowlist. Do not save queries, export raw results, alter database connections or settings, or bypass Superset through direct database or infrastructure access.
```

Keep the existing restrictions on cookies, browser storage, passwords, credentials, direct PostgreSQL/MinIO/Docker/filesystem/secret/backup access, finance data, raw private documents, and side effects.

- [ ] **Step 4: Verify the completed policy against the specification**

Run:

```bash
rg -n 'https://bi\.fbmapi\.ru/sqllab/|https://bi\.mindful42\.ru/sqllab/' AGENTS.md
rg -n 'SQL Lab.*first|open SQL Lab first|SQL Lab may run automatically' AGENTS.md
rg -n 'fallback|fall back' AGENTS.md
if rg -n 'Do not use SQL Lab|SQL Lab is not part of the automatic workflow' AGENTS.md; then exit 1; fi
git diff --check
git diff -- AGENTS.md
```

Expected: both `/sqllab/` URLs are present; SQL Lab-first and fallback rules are present; the old prohibition is absent; `git diff --check` exits successfully; the diff changes only the intended routing and safety language.

- [ ] **Step 5: Commit the policy change and its implementation plan**

Run:

```bash
git add AGENTS.md docs/superpowers/plans/2026-08-13-sql-lab-first-routing.md
git commit -m "docs: route analytics through SQL Lab first"
```
