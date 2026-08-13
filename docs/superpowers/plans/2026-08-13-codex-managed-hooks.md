# Codex Managed Hooks and Collector Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Force every supported Codex lifecycle event from the two reader UIDs through a root-owned collector and block new prompts/tool calls whenever durable audit cannot be proven.

**Architecture:** A small unprivileged hook client reads one bounded JSON event from stdin, optionally snapshots the current user’s transcript, and sends a length-prefixed request to a systemd socket-activated collector. The collector authenticates the Linux peer UID with `SO_PEERCRED`, maps it to a configured actor, redacts and appends through the audit core, and maintains a durable per-session state machine. `/etc/codex/requirements.toml` pins managed-only synchronous hooks so reader configuration cannot disable collection.

**Tech Stack:** Python 3.13, Unix domain sockets, Linux `SO_PEERCRED`, systemd socket activation, TOML, Codex managed hooks, pytest.

## Global Constraints

- Execute this plan only after the audit-core plan is green.
- The collector trusts kernel socket credentials, never claimed username/UID/actor fields.
- Hook requests and responses have a hard frame limit, deadline, schema version, and request digest. Never log raw invalid input.
- Every hook is synchronous. Do not set `async=true`.
- `SessionStart`, `UserPromptSubmit`, and `PreToolUse` must fail closed. A `PreToolUse` receipt creates a durable pending-tool state cleared only by matching `PostToolUse`; a prompt creates a pending-turn state cleared only by `Stop`. A later prompt is denied while either state is unresolved.
- `PostToolUse`, `Stop`, and `SessionEnd` cannot undo completed work. Their failure remains visible in Codex, while the already-persisted pending state blocks the next actionable event.
- Root collector must not open arbitrary transcript paths. Transcript bytes are read and bounded by the unprivileged session owner before transport.
- No client can read the conversation archive or another client’s receipts.

---

## Task 1: Define and test the bounded Unix-socket protocol

**Files:**

- Create: `packages/fbm_codex_audit/src/fbm_codex_audit/protocol.py`
- Create: `packages/fbm_codex_audit/tests/test_protocol.py`

- [ ] Add failing tests for a four-byte network-order length prefix, partial reads, EOF, zero/oversized length, invalid JSON, unknown schema version, timeout, response/request ID mismatch, and trailing bytes.
- [ ] Define `CollectorRequest`, `CollectorResponse`, and `CollectorErrorCode` with strict Pydantic contracts. The response includes only request ID, accepted/denied status, sequence/hash receipt when accepted, and a bounded safe reason code/message.
- [ ] Implement `read_frame` and `write_frame` over a socket-like protocol. Enforce the cap before allocation and use a monotonic deadline for every read/write loop.
- [ ] Ensure protocol exceptions contain length, digest, and error code only.
- [ ] Run:

```bash
uv run pytest packages/fbm_codex_audit/tests/test_protocol.py -q
uv run ruff check packages/fbm_codex_audit
uv run mypy packages/fbm_codex_audit/src
```

- [ ] Commit:

```bash
git add packages/fbm_codex_audit
git commit -m "feat(audit): define bounded collector protocol"
```

## Task 2: Authenticate peers and map reader UIDs to actors

**Files:**

- Create: `packages/fbm_codex_audit/src/fbm_codex_audit/identity.py`
- Create: `packages/fbm_codex_audit/tests/test_identity.py`
- Create: `infra/codex_reader_vm/audit-actors.example.toml`

- [ ] Add failing tests where payload fields claim a different username/UID and assert the kernel-supplied UID wins.
- [ ] Add failing tests for unmapped UID, duplicate UID, duplicate actor slug, root peer on a reader endpoint, invalid actor slug, insecure config permissions, symlink config, and config owned by a non-root UID.
- [ ] Define config shape:

```toml
schema_version = 1

[[actors]]
uid = 2001
actor = "reader-alice"

[[actors]]
uid = 2002
actor = "reader-bob"
```

- [ ] Implement Linux peer extraction with `getsockopt(SOL_SOCKET, SO_PEERCRED)` returning PID/UID/GID. Keep a dependency-injected credential provider for non-Linux unit tests; fail closed in production when `SO_PEERCRED` is unavailable.
- [ ] Load the root-owned actor map using `lstat`, reject symlinks and group/other-writable files, and build immutable UID/actor indexes.
- [ ] Run focused tests, Ruff, and mypy.
- [ ] Commit:

```bash
git add packages/fbm_codex_audit infra/codex_reader_vm
git commit -m "feat(audit): bind collector events to Linux peer UIDs"
```

## Task 3: Implement the collector and durable session gate

**Files:**

- Create: `packages/fbm_codex_audit/src/fbm_codex_audit/session_gate.py`
- Create: `packages/fbm_codex_audit/src/fbm_codex_audit/collector.py`
- Create: `packages/fbm_codex_audit/tests/test_session_gate.py`
- Create: `packages/fbm_codex_audit/tests/test_collector.py`

- [ ] Add state-machine tests covering:

  - `SessionStart -> UserPromptSubmit -> PreToolUse -> PostToolUse -> Stop -> SessionEnd`;
  - multiple sequential tools in one turn;
  - duplicate delivery with the same request/event digest returning the original receipt;
  - same identifiers with a different digest being rejected;
  - prompt rejection while a tool or prior turn is pending;
  - explicit owner reconciliation after a crashed session, recorded as a metadata event;
  - collector restart retaining pending state;
  - unknown future event schema being quarantined as digest/size metadata and denied.

- [ ] Add collector integration tests using real Unix sockets on Linux and injected credentials elsewhere. Assert actor comes from peer UID, redaction happens before append, the response follows `fsync`, and no raw secret reaches archive/errors/captured logs.
- [ ] Run both test files and confirm red.
- [ ] Implement `SessionGate` as records in the same hash chain; derive current state by replay on startup rather than trusting a reader-writable state file.
- [ ] Mark tool pending at accepted `PreToolUse` and clear only on matching `PostToolUse.tool_use_id`. Mark turn pending at accepted `UserPromptSubmit` and clear only on matching `Stop.turn_id`.
- [ ] Implement idempotency using peer actor, session, hook name, turn/tool identifiers, and sanitized request digest.
- [ ] Implement one-request-per-connection collector handling, peer authentication, validation, redaction, append, gate transition, and receipt. Bound worker count and reject overload safely.
- [ ] Expose `fbm-codex-audit-collector` console entry point without any network/TCP option.
- [ ] Run focused tests, the complete audit package suite, Ruff, mypy, and Bandit.
- [ ] Commit:

```bash
git add packages/fbm_codex_audit
git commit -m "feat(audit): collect events with a durable session gate"
```

## Task 4: Implement the event-aware Codex hook client

**Files:**

- Create: `packages/fbm_codex_audit/src/fbm_codex_audit/hook_client.py`
- Create: `packages/fbm_codex_audit/tests/fixtures/hooks/session_start.json`
- Create: `packages/fbm_codex_audit/tests/fixtures/hooks/user_prompt_submit.json`
- Create: `packages/fbm_codex_audit/tests/fixtures/hooks/pre_tool_use.json`
- Create: `packages/fbm_codex_audit/tests/fixtures/hooks/post_tool_use.json`
- Create: `packages/fbm_codex_audit/tests/fixtures/hooks/permission_request.json`
- Create: `packages/fbm_codex_audit/tests/fixtures/hooks/pre_compact.json`
- Create: `packages/fbm_codex_audit/tests/fixtures/hooks/post_compact.json`
- Create: `packages/fbm_codex_audit/tests/fixtures/hooks/subagent_start.json`
- Create: `packages/fbm_codex_audit/tests/fixtures/hooks/subagent_stop.json`
- Create: `packages/fbm_codex_audit/tests/fixtures/hooks/stop.json`
- Create: `packages/fbm_codex_audit/tests/fixtures/hooks/session_end.json`
- Create: `packages/fbm_codex_audit/tests/test_hook_client.py`
- Modify: `packages/fbm_codex_audit/pyproject.toml`

- [ ] Add fixture-driven failing tests for every documented event and common field. Cover Bash/unified exec, `apply_patch`, MCP, another local function tool, hosted-tool absence, subagent IDs, permission mode, model, compaction trigger, full prompt, full visible assistant answer, and tool input/response.
- [ ] Assert the explicit current event set is `SessionStart`, `SessionEnd`, `UserPromptSubmit`, `Stop`, `PreToolUse`, `PostToolUse`, `PermissionRequest`, `PreCompact`, `PostCompact`, `SubagentStart`, and `SubagentStop`. Assert documented content fields `prompt`, `last_assistant_message`, `tool_input`, `tool_response`, `transcript_path`, and `agent_transcript_path` are preserved after redaction.
- [ ] Add failure tests for oversized stdin, invalid JSON, event name mismatch, transcript owned by another UID, socket missing/refused/timeout, denied receipt, broken stdout, and synthetic secrets.
- [ ] Assert exit behavior:

  - denied/failing `SessionStart` prints bounded JSON with `continue=false` and a safe `stopReason`;
  - successful `Stop` and `SubagentStop` print exactly `{}\n`;
  - other successful events print nothing;
  - denied/failing `UserPromptSubmit` and `PreToolUse` exit `2` with a safe Russian message on stderr;
  - other failures exit non-zero with no payload text.

- [ ] Run the focused test and confirm red.
- [ ] Implement exactly one CLI entry point:

```text
fbm-codex-audit-hook --socket /run/fbm-codex-audit/collector.sock
```

  It derives the event name from stdin, never accepts actor/UID/path overrides from command-line arguments, snapshots only the current user’s `transcript_path`, and sends the sanitized/bounded request.

- [ ] Keep all stdout event-compatible; diagnostics go to stderr and are bounded/redacted.
- [ ] Run the focused tests and complete package suite, then Ruff, mypy, and Bandit.
- [ ] Commit:

```bash
git add packages/fbm_codex_audit
git commit -m "feat(audit): add fail-closed Codex hook client"
```

## Task 5: Generate managed-only Codex requirements

**Files:**

- Create: `infra/codex_reader_vm/requirements.toml`
- Create: `infra/codex_reader_vm/tests/test_requirements.py`

- [ ] Add a failing `tomllib` test asserting:

  - `allow_managed_hooks_only = true`;
  - `[features].hooks = true`;
  - `[hooks].managed_dir = "/usr/local/libexec/fbm-codex-audit"`;
  - all eleven documented lifecycle event tables exist;
  - every handler is synchronous, has an absolute command under `managed_dir`, a bounded timeout, and wildcard/no matcher as appropriate;
  - no user/project/plugin hook can replace the managed handlers.

- [ ] Run `uv run pytest infra/codex_reader_vm/tests/test_requirements.py -q` and confirm red.
- [ ] Add one handler per event, all invoking:

```toml
command = "/usr/local/libexec/fbm-codex-audit/hook --socket /run/fbm-codex-audit/collector.sock"
timeout = 30
```

- [ ] Do not add model-visible additional context, dynamic shell expansion, relative paths, or `async=true`.
- [ ] Add a test that parses the current Codex hook event list in the checked-in requirements and fails when the fixture list and configuration diverge.
- [ ] Run the focused test and `git diff --check`.
- [ ] Commit:

```bash
git add infra/codex_reader_vm
git commit -m "feat(audit): enforce managed-only Codex lifecycle hooks"
```

## Task 6: Add hardened systemd units and install layout

**Files:**

- Create: `infra/codex_reader_vm/systemd/fbm-codex-audit.socket`
- Create: `infra/codex_reader_vm/systemd/fbm-codex-audit.service`
- Create: `infra/codex_reader_vm/systemd/fbm-codex-audit-verify.service`
- Create: `infra/codex_reader_vm/systemd/fbm-codex-audit-verify.timer`
- Create: `infra/codex_reader_vm/tests/test_systemd_units.py`

- [ ] Add failing structural tests for root user/group, socket path/mode/group, explicit executable/config/archive paths, restart policy, resource limits, and systemd hardening directives.
- [ ] Require the socket unit to own `/run/fbm-codex-audit/collector.sock` with write/connect access only for the dedicated `codex-audit-clients` group. The service still authenticates exact peer UID.
- [ ] Harden the service with at least `NoNewPrivileges=true`, `PrivateTmp=true`, `ProtectSystem=strict`, `ProtectHome=true`, `PrivateDevices=true`, `RestrictAddressFamilies=AF_UNIX`, `RestrictNamespaces=true`, `LockPersonality=true`, `MemoryDenyWriteExecute=true`, an empty capability set, and `ReadWritePaths=/var/lib/fbm-codex-audit`.
- [ ] Add an hourly verification timer that runs the verifier, emits metadata-only journal status, and leaves evidence untouched on failure.
- [ ] Validate with:

```bash
systemd-analyze verify \
  infra/codex_reader_vm/systemd/fbm-codex-audit.socket \
  infra/codex_reader_vm/systemd/fbm-codex-audit.service \
  infra/codex_reader_vm/systemd/fbm-codex-audit-verify.service \
  infra/codex_reader_vm/systemd/fbm-codex-audit-verify.timer
uv run pytest infra/codex_reader_vm/tests/test_systemd_units.py -q
```

  Run `systemd-analyze` inside an Ubuntu 24.04 container/VM if unavailable on macOS.

- [ ] Commit:

```bash
git add infra/codex_reader_vm
git commit -m "feat(audit): run collector with systemd socket activation"
```

## Task 7: Prove fail-closed behavior end to end

**Files:**

- Create: `packages/fbm_codex_audit/tests/test_managed_hooks_e2e.py`
- Modify: `docs/audit.md`
- Modify: `docs/incident-response.md`
- Modify: `docs/test-report.md`

- [ ] Build an integration harness that launches a temporary collector socket, invokes the actual hook CLI with fixtures, and verifies ordered stored content and receipts.
- [ ] Test collector unavailability before prompt/tool, loss between `PreToolUse` and `PostToolUse`, loss before `Stop`, restart/replay, blocked next prompt, explicit owner reconciliation, duplicate delivery, tamper detection, and two distinct peer UIDs.
- [ ] Verify no synthetic secret occurs in archive segments, quarantine metadata, stderr, stdout, journal fixture, or pytest captured logs.
- [ ] Document safe recovery: fix collector, run chain verification, inspect pending event metadata, reconcile only with an owner reason, and never delete/rewrite evidence.
- [ ] Run:

```bash
uv run pytest packages/fbm_codex_audit infra/codex_reader_vm/tests -q
uv run ruff check packages/fbm_codex_audit infra/codex_reader_vm
uv run mypy packages/fbm_codex_audit/src
uv run bandit -q -r packages/fbm_codex_audit/src
git diff --check
```

- [ ] Record results in `docs/test-report.md` and commit:

```bash
git add packages/fbm_codex_audit infra/codex_reader_vm docs
git commit -m "test(audit): verify managed hooks fail closed"
```

## Completion Gate

- [ ] Compare the checked-in event fixtures with the current official Codex Hooks documentation and installed CLI schema before deployment.
- [ ] Run `codex features list` and prove hooks are enabled, then inspect `/hooks` from each reader account and prove every required hook is marked managed and cannot be disabled.
- [ ] Run `rg -n "TODO|TBD|placeholder|CHANGE_ME|allow_managed_hooks_only = false|async = true" packages/fbm_codex_audit infra/codex_reader_vm` and resolve every result.
- [ ] Record Codex CLI version and effective requirements hash in the deployment evidence.
- [ ] Do not expose SSH or onboard colleagues until the reader-VM access plan passes its acceptance gate.
