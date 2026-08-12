# Zero-Touch Superset Routing Design

## Goal

Make ordinary analytics questions resolve from fresh Superset data without requiring the user to choose a site, open a browser, find a dataset, or explain how to build the query.

The representative acceptance question is: “Сколько сейчас в нашей базе данных каналов по TikTok, у которых в имени есть кириллическая А/а?”

## Current failure

The root router incorrectly assumes that an FBM MCP connection exists. There is no user-facing FBM MCP integration for this workflow. The current live sources are two Superset installations that are available through the user's authenticated Chrome session.

Because the instruction treats missing MCP as terminal, a new chat refuses the question instead of opening Superset and obtaining the result.

## Chosen approach: browser first

For every question that depends on current analytics, the agent automatically uses the Browser capability and the user's Chrome session. It does not search for or request an FBM MCP connection.

The agent selects the Superset source by subject:

- FBM API, social networks, authors, channels, subscribers, posts, and parsing freshness: `https://bi.fbmapi.ru`;
- Maxstat, YouTube activity, API usage, and MCP product analytics: `https://bi.mindful42.ru`.

The agent opens the appropriate Superset, chooses an existing dashboard, chart, or dataset, builds a read-only query in Explore, runs it, and returns the result. It keeps browser work in the background unless the user asks to see the page.

The user is not asked to provide the URL, dataset name, column names, chart type, filter syntax, or query steps when these can be discovered in Superset.

## Authentication

Chrome is the default browser for the two Superset domains because it already holds authenticated sessions for both sites. The in-app browser is not the default for this workflow because its session is currently unauthenticated.

The agent reuses the existing Chrome session and must not inspect cookies, local storage, saved passwords, or credential files. If a session expires, it may use browser-supported autofill. Only an unavoidable interactive login is handed to the user, and it is described as a one-time browser-session repair rather than a requirement for every analytics question.

Superset login and password must not be described as values stored in the Workspace database. Source credentials are not copied into Git, instructions, chat context, commands, logs, or screenshots.

## Query behavior

The agent interprets the business question and performs the minimum read-only Superset workflow needed to answer it:

1. choose the correct Superset from the subject;
2. inspect available dashboards, charts, and datasets;
3. prefer an existing chart when it directly answers the question;
4. otherwise open the closest dataset in Explore;
5. select an aggregate metric and apply the requested filters;
6. run the query without saving the chart;
7. verify the visible result and its freshness;
8. answer in plain language with the relevant period or snapshot time.

For the representative TikTok query, `bi.fbmapi.ru` contains the dataset `FBM API: соцсети — топ русскоязычных каналов` with `social`, `channel_id`, `channel_name`, `latest_snapshot`, and `lag_hours`. The agent filters `social` to TikTok, applies a case-insensitive name filter or the equivalent explicit `А`/`а` filters, and returns a distinct channel count plus freshness. Latin `a` and Cyrillic `а` are not silently conflated.

Dataset titles and field names in this specification are routing hints, not a permanent data snapshot. The agent still inspects the current Superset schema before building a query because datasets can change.

## Read-only boundary

Routine analytics work is read-only. The agent may navigate, select a dataset, adjust unsaved Explore controls, execute a query, and read the result.

It must not, unless the user explicitly requests the corresponding change:

- save or overwrite charts, dashboards, datasets, or queries;
- create users or change roles, permissions, database connections, or settings;
- use destructive controls;
- export or download raw data;
- reveal passwords, tokens, connection strings, or browser session material.

SQL Lab is not part of the automatic workflow. If an existing dashboard, chart, or Explore dataset cannot answer the question, report the missing dataset or field instead of composing arbitrary SQL.

## Project instructions

The root `AGENTS.md` must:

- remove claims that `fbm_*` tools or an FBM MCP connection are available;
- route current analytics directly to the Browser skill and Chrome;
- contain the two Superset subject-to-domain mappings;
- require agents to try browser navigation before reporting that live analytics is unavailable;
- require fresh queries and freshness context;
- preserve read-only and credential-handling boundaries;
- forbid asking the user to identify routine URLs, datasets, fields, or tools.

The active `docs/analytics-semantic-layer.md` is updated at the same time so it no longer tells chats to wait for nonexistent FBM tools. It documents the same browser-first source map and read-only Superset workflow.

Stable project documentation and source code remain the authority for architecture and definitions. Superset is the authority for current analytics values.

## Failure behavior

The agent reports current analytics as unavailable only after it has:

1. attempted the correct Superset in Chrome;
2. checked whether the session is authenticated;
3. searched visible dashboards, charts, and datasets for an applicable source;
4. determined that the query cannot be completed safely with the available fields and permissions.

The response states the concrete blocker and asks for at most the single action that cannot be automated. Documentation, fixtures, earlier answers, and remembered values are never substituted for a fresh result.

## Verification

The implementation is complete when fresh evidence demonstrates that:

1. the root router contains no FBM MCP or `fbm_*` dependency;
2. Chrome opens both Superset installations without a login prompt;
3. a new project chat automatically chooses `bi.fbmapi.ru` for a social-channel question;
4. the representative TikTok/Cyrillic-`а` question is answered from a fresh read-only Explore query;
5. a Maxstat or YouTube question is routed to `bi.mindful42.ru`;
6. no chart, dashboard, dataset, saved query, permission, or credential is modified;
7. when authentication is deliberately unavailable, the chat identifies only the one-time login blocker instead of requesting technical routing details from the user.
