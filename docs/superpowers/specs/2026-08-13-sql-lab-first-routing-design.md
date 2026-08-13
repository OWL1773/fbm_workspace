# SQL Lab First Analytics Routing Design

## Goal

Make SQL Lab the automatic first interface for every current-analytics question in both FBM Superset installations. The user should not need to request SQL Lab explicitly or identify a database, schema, dataset, or query path.

## Chosen approach

For current analytics, the agent selects the Superset installation by subject and opens its `/sqllab/` interface before trying dashboards or Explore:

- FBM API, social networks, authors, channels, subscribers, posts, and parsing freshness: `https://bi.fbmapi.ru/sqllab/`;
- Maxstat, YouTube activity, API usage, and MCP product analytics: `https://bi.mindful42.ru/sqllab/`.

The agent uses SQL Lab only through an administrator-designated and verified read-only Superset connection whose database authorization provides row and column restrictions equivalent to the dataset grants and field allowlists applicable to the user and role. It does not inspect, parse, or restrict SQL statement types before execution; the selected Superset connection and its database role are the enforcement boundary for read-only behavior.

## Query workflow

For each question that depends on current data, the agent:

1. selects the correct BI system from the subject;
2. opens `/sqllab/` in the user's authenticated Chrome session;
3. discovers the applicable database, schema, tables, and columns through the visible Superset interface;
4. confirms that the selected connection has the required read-only designation and authorization equivalence, then composes and executes the minimum query needed to answer the question;
5. verifies the visible result and its freshness;
6. answers in plain language with the relevant period, snapshot, or retrieval time.

SQL Lab is the primary path even when a dashboard or Explore dataset could answer the question. If the read-only designation or authorization equivalence is not established, the agent treats SQL Lab as unavailable and does not execute a query. Dashboards, charts, and Explore are fallbacks when SQL Lab is unavailable, unauthorized, or lacks the necessary visible source.

## Security boundary

Superset and the permissions of its configured database connections remain authoritative. Automatic SQL Lab execution requires the administrator-designated and verified read-only connection and the equivalent row and column authorization described above; the agent adds no SQL statement-type inspection or allowlist. The agent does not bypass Superset through direct PostgreSQL, ClickHouse, MinIO, Docker, filesystem, secret-file, shell, environment, backup, or finance-schema access.

The agent must not:

- inspect cookies, browser storage, saved passwords, connection secrets, or credential files;
- save or overwrite SQL Lab queries, charts, dashboards, datasets, database connections, users, roles, permissions, or settings;
- export or download raw data;
- expose credentials, unrestricted source rows, private documents, salaries, individual rates, or exact finance data.

Existing identity, role, project-grant, dataset-grant, field-allowlist, and response-limit restrictions continue to apply. The routing change does not expand the user's data entitlements.

## Failure behavior

If the required read-only designation or authorization equivalence is not established, the agent treats SQL Lab as unavailable, does not execute a query, and tries an existing dashboard, chart, or Explore dataset in the same BI system. If SQL Lab otherwise cannot answer the question through the authorized Superset interface, the agent follows the same fallback. If those sources also fail, it reports the concrete missing permission, table, field, freshness signal, or SQL Lab eligibility condition. It does not widen access through a direct storage or infrastructure path.

## Documentation changes

The root `AGENTS.md` must:

- describe SQL Lab as the automatic first path for current analytics;
- include the `/sqllab/` URL for both BI systems;
- direct the agent to choose the database, schema, tables, and fields without routing work from the user;
- permit automatic SQL Lab execution only through an administrator-designated and verified read-only connection with row and column authorization equivalent to the applicable dataset grants and field allowlists;
- require fail-closed fallback without executing a query when either eligibility condition is not established;
- state that Superset connection permissions, rather than agent-side SQL statement inspection, enforce database access;
- retain the prohibitions on saving, exporting, credential access, direct database bypass, and restricted-data disclosure;
- define dashboards, charts, and Explore as fallbacks after SQL Lab.

The older statement that SQL Lab is excluded from the automatic workflow must be removed.

## Verification

The change is complete when:

1. the root `AGENTS.md` names both `/sqllab/` URLs and makes them the first analytics route;
2. no instruction still prohibits SQL Lab in the automatic workflow;
3. dashboards, charts, and Explore are described as fallbacks;
4. no agent-side allowlist of SQL statement types is introduced;
5. the existing restrictions on saved queries, exports, credentials, direct database access, and sensitive data remain present;
6. the instructions contain no volatile analytics values or source-row examples;
7. the root policy fails closed to dashboard, chart, or Explore when SQL Lab's required read-only designation or authorization equivalence is not established.
