# Root Agent Router Design

## Goal

Create one root `AGENTS.md` that applies to every chat opened in the FBM Workspace project. A user should be able to ask a normal business or project question without locating files, choosing tools, naming datasets, or explaining the repository layout. The agent must find the authoritative source and obtain a fresh permitted answer whenever the question depends on current data.

## Chosen approach

The root `AGENTS.md` is a stable router, not a snapshot of business facts. It stores source-selection rules, freshness requirements, safety boundaries, and fallback behavior. It must not contain changing counts, current client lists, project statuses, contract totals, analytics values, or other facts that can become stale.

The existing nested `AGENTS.md` remains responsible for implementation-specific architecture, security, testing, and operational rules. The root router requires the agent to discover and read the nearest applicable instructions before working in a nested checkout or Git worktree.

## Automatic context discovery

At the beginning of a task, the agent silently determines the repository and worktree layout. If the current checkout contains only planning documents while an implementation checkout exists under `.worktrees`, the agent must inspect `git worktree list`, locate the checkout containing the relevant application files, and use that checkout for searches, tests, and requested edits.

The agent reads only the context needed for the request: the closest applicable `AGENTS.md`, the active implementation `README.md`, and relevant design, architecture, runbook, or policy documents. Routine discovery is not delegated to the user.

## Source routing

The agent selects sources by question type:

- current clients, projects, tasks, contracts, knowledge, and analytics use the governed live FBM Workspace interfaces available to the current user;
- internal normative and product rules use `fbm_search_knowledge`;
- contract questions use `fbm_search_contracts`;
- analytics questions use the governed dataset listing and query interfaces, following the semantic-layer definitions;
- product behavior, architecture, operations, and security use the active worktree documentation and then the implementation when verification is needed;
- code changes, tests, and diagnostics operate in the relevant active worktree and obey its nearest `AGENTS.md`.

Approved MCP or application interfaces are preferred over direct storage access. Direct database, object-store, filesystem, finance-schema, secret-file, or generic SQL access must not be introduced as a shortcut. Existing narrowly scoped administrative read paths may be used only when they are already authorized by project rules and do not expose restricted content.

## Freshness and answers

Current facts are queried again for each request. Previously observed values, documentation examples, test fixtures, and chat history are never presented as a current result. When available, the answer includes the relevant metric period, effective date, or retrieval time.

If the live source is unavailable, unauthorized, or ambiguous, the agent says so plainly. Documentation may still explain definitions or architecture, but it must not be used to invent a current value. The agent asks the user a question only when a material ambiguity remains after safe discovery.

User-facing answers describe results in plain language. Tool names, paths, UUIDs, and implementation details are omitted unless the user asks for them or they are needed to resolve an ambiguity.

## Security boundaries

Every live request remains subject to the current user's identity, role, project grants, dataset grants, field allowlists, and response limits. The router never weakens the nested security rules and never authorizes disclosure of credentials, secrets, raw private documents, unrestricted rows, salaries, individual rates, or exact finance data.

The agent must not bypass a governed interface merely because local containers, volumes, credentials, or files are technically reachable. Failure of an authorized interface is reported as unavailable rather than worked around through a broader channel.

## Acceptance criteria

From a new chat opened at `/Users/codima/Documents/Codex/atf`, the agent can:

1. find the current implementation even when it lives in a nested Git worktree;
2. answer a current contract or analytics question from a fresh governed query without asking the user to select a source;
3. answer a policy question with document version and source locator;
4. use current documentation and code for architecture or implementation questions;
5. clearly distinguish live results from documentation and synthetic fixtures;
6. fail safely when live data is unavailable or the current user lacks permission.
