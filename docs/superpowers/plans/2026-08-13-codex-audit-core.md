# Codex Conversation Audit Core Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a typed, fail-closed local archive that preserves redacted Codex prompts, visible answers, tool events, and transcript snapshots in a tamper-evident append-only chain.

**Architecture:** A standalone `fbm_codex_audit` Python package accepts bounded event objects, applies one mandatory redaction boundary, serializes them canonically, and appends them to root-owned daily JSONL segments. An owner-only CLI verifies and reads the chain. This plan deliberately has no network listener, Codex hook wiring, VM provisioning, or production database access; those are added by the companion plans.

**Tech Stack:** Python 3.13, Pydantic 2, `fbm_common.redaction`, cryptography/Ed25519, SHA-256, JSONL, `fcntl.flock`, pytest, Ruff, mypy.

## Global Constraints

- Full text means full permitted text after redaction; never persist passwords, bearer/OAuth tokens, cookies, TOTP/recovery codes, private keys, personal compensation, finance keys, URI credentials, or confidential fixture contents.
- Raw payload bytes may exist only in memory before redaction. Tests must inspect archive files and captured logs for every synthetic secret.
- Binary/tool media is represented by media type, byte length, and SHA-256 digest, never decoded into archive text.
- Every append must lock, verify the current tail, write one newline-terminated record, flush, and `fsync` before success is returned.
- Archive files live outside Git. Fixtures may contain unmistakably synthetic secrets only.
- Do not import Django or connect to PostgreSQL, MinIO, production services, backups, generic SQL, or the host filesystem.
- Use `apply_patch` for manual edits. Run focused tests red-green before implementation and commit after each task.

---

## Task 1: Scaffold the isolated audit package and event contracts

**Files:**

- Modify: `pyproject.toml`
- Modify: `uv.lock`
- Create: `packages/fbm_codex_audit/pyproject.toml`
- Create: `packages/fbm_codex_audit/src/fbm_codex_audit/__init__.py`
- Create: `packages/fbm_codex_audit/src/fbm_codex_audit/models.py`
- Create: `packages/fbm_codex_audit/tests/test_models.py`

- [ ] Add a failing contract test that creates a `HookEvent` and asserts strict rejection of an unknown event name, extra top-level field, negative byte count, and an unparseable timestamp.

```python
def test_hook_event_is_strict_and_bounded() -> None:
    event = HookEvent.model_validate(
        {
            "schema_version": 1,
            "event_name": "UserPromptSubmit",
            "session_id": "session-1",
            "cwd": "/srv/fbm/project",
            "payload": {"prompt": "Расскажи о проекте"},
            "payload_bytes": 42,
        }
    )
    assert event.event_name == HookEventName.USER_PROMPT_SUBMIT
    with pytest.raises(ValidationError):
        HookEvent.model_validate({**event.model_dump(), "event_name": "Unknown"})
```

- [ ] Run `uv run pytest packages/fbm_codex_audit/tests/test_models.py -q` and confirm collection/import fails because the package does not exist.
- [ ] Add the package to `[tool.uv.workspace].members`, pytest `pythonpath`, and mypy `mypy_path`.
- [ ] Define `HookEventName` for the documented lifecycle events, `HookEvent`, `StoredEvent`, `CollectorReceipt`, `TranscriptSnapshot`, and `VerificationResult` as frozen Pydantic models with `extra="forbid"`.
- [ ] Constrain identifiers to 1–256 characters, text-bearing input to a configurable byte limit, byte counts and sequence numbers to non-negative integers, and timestamps to timezone-aware UTC values.
- [ ] Export only the public contracts from `__init__.py`.
- [ ] Run `uv lock`, then run the focused test until it passes.
- [ ] Run `uv run ruff check packages/fbm_codex_audit packages/fbm_common` and `uv run mypy packages/fbm_codex_audit/src`.
- [ ] Commit:

```bash
git add pyproject.toml uv.lock packages/fbm_codex_audit
git commit -m "feat(audit): define Codex archive event contracts"
```

## Task 2: Implement the single redaction boundary

**Files:**

- Create: `packages/fbm_codex_audit/src/fbm_codex_audit/redaction.py`
- Create: `packages/fbm_codex_audit/tests/test_redaction.py`
- Modify: `packages/fbm_common/src/fbm_common/redaction.py`
- Modify: `packages/fbm_common/tests/test_redaction.py`

- [ ] Add parameterized failing tests for structured secret keys, `Authorization: Bearer`, cookies, password assignments, OAuth/access/refresh tokens, PEM private keys, TOTP/recovery codes, credentials embedded in URLs, finance keys, Russian/English personal-compensation phrases, CR/LF log injection, and nested lists/mappings.
- [ ] Add a multiline prompt/answer test proving permitted line breaks and Unicode formatting survive exactly after normalizing CRLF to LF; canonical JSON escaping, not destructive line flattening, prevents JSONL injection.
- [ ] Add a failing binary test asserting:

```python
evidence = sanitize_value(
    {"mime_type": "image/png", "data": b"not-a-real-png"},
    policy=policy,
)
assert evidence == {
    "mime_type": "image/png",
    "binary_bytes": 14,
    "sha256": hashlib.sha256(b"not-a-real-png").hexdigest(),
}
```

- [ ] Add a failing truncation test that proves the archive stores `truncated=true`, original UTF-8 byte length, and the digest of the complete pre-truncation value, while the retained prefix ends on a valid Unicode boundary.
- [ ] Run `uv run pytest packages/fbm_common/tests/test_redaction.py packages/fbm_codex_audit/tests/test_redaction.py -q` and confirm failures.
- [ ] Extend `fbm_common.redaction` only with generally reusable key classification and an explicit backward-compatible option to preserve multiline string formatting; keep Codex/free-text patterns in `fbm_codex_audit.redaction`.
- [ ] Implement immutable `RedactionPolicy`, `sanitize_text`, `sanitize_mapping`, and `sanitize_value`. Call `redact_mapping(..., preserve_multiline=True)` for archive mappings, then recursively sanitize remaining strings; existing structured-log callers retain the line-flattening default.
- [ ] Replace detected values with typed placeholders such as `[REDACTED:BEARER_TOKEN]`; never include a matched prefix or suffix that could reconstruct the value.
- [ ] Ensure exceptions expose only event identifiers, sizes, and digests—not raw values.
- [ ] Run both focused test files until green, then search test output and `tmp_path` archives for all synthetic secret sentinels.
- [ ] Run Ruff and mypy for both packages.
- [ ] Commit:

```bash
git add packages/fbm_common packages/fbm_codex_audit
git commit -m "feat(audit): redact sensitive Codex event content"
```

## Task 3: Add canonical serialization and append-only segmented storage

**Files:**

- Create: `packages/fbm_codex_audit/src/fbm_codex_audit/canonical.py`
- Create: `packages/fbm_codex_audit/src/fbm_codex_audit/checkpoints.py`
- Create: `packages/fbm_codex_audit/src/fbm_codex_audit/store.py`
- Create: `packages/fbm_codex_audit/tests/test_store.py`
- Create: `packages/fbm_codex_audit/tests/test_store_concurrency.py`

- [ ] Add a failing test proving dictionaries with different insertion order produce identical UTF-8 canonical bytes and SHA-256 digests.
- [ ] Add a failing append test for sequence `1`, `previous_hash=None`, one newline-terminated JSON record, and a receipt whose hash matches a separately recomputed hash.
- [ ] Add failing tests for:

  - reopening the store and continuing the sequence;
  - UTC day rotation whose first record references the preceding segment tail;
  - tampering, deletion, duplicate sequence, invalid JSON, and a partial final line;
  - refusing symlink archive roots and archive files;
  - rejecting a directory writable by group/other when running in privileged mode;
  - append failure before `fsync` returning no receipt;
  - no automatic deletion of old segments.

- [ ] Add failing checkpoint tests for manual segment sealing, Ed25519 signature generation/verification, wrong public key, altered checkpoint, and a public verification key whose fingerprint differs from deployment evidence.

- [ ] Add a multiprocessing test with at least eight writers and 200 total events; assert unique consecutive sequences and a valid final chain.
- [ ] Run the two test files and confirm red.
- [ ] Implement canonical JSON with sorted keys, compact separators, NFC Unicode normalization, explicit UTC `Z` timestamps, and rejection of NaN/Infinity.
- [ ] Define the event hash exactly as `sha256(canonical_json(record_without_event_hash))`; include `previous_hash` in those canonical bytes.
- [ ] Implement `SegmentedEventStore` with an explicit root path, `O_NOFOLLOW` where supported, process lock file plus `fcntl.flock`, root/state/tail validation, atomic state replacement, file flush, directory/file `fsync`, and no retention deletion.
- [ ] Implement `seal_checkpoint()` so it closes/fsyncs the current segment, writes and signs a checkpoint containing sequence/tail hash/segment digests, starts the next linked segment, and returns the immutable sealed segment set safe for backup streaming. Load the private Ed25519 key only from a root-only path supplied by deployment config.
- [ ] Make `verify()` stream all ordered segments, recompute every hash, validate inter-segment links, and return the first invalid sequence/path without printing payload text.
- [ ] Run focused tests until green, including the concurrency test five times.
- [ ] Run `uv run ruff check packages/fbm_codex_audit` and `uv run mypy packages/fbm_codex_audit/src`.
- [ ] Commit:

```bash
git add packages/fbm_codex_audit
git commit -m "feat(audit): add tamper-evident segmented archive"
```

## Task 4: Snapshot unstable Codex transcripts safely

**Files:**

- Create: `packages/fbm_codex_audit/src/fbm_codex_audit/transcripts.py`
- Create: `packages/fbm_codex_audit/tests/fixtures/transcript.jsonl`
- Create: `packages/fbm_codex_audit/tests/test_transcripts.py`

- [ ] Add failing tests for JSON, JSONL, nested content blocks, unknown fields, malformed input, oversized files, symlink paths, a path owned by another UID, binary content, and a transcript containing every synthetic secret sentinel from Task 2.
- [ ] Assert the success result contains parser label, snapshot schema version, source byte count/digest, redacted structure, and explicit truncation markers.
- [ ] Assert parser failure returns only bounded error type, source byte count/digest, and `opaque=true`; raw malformed bytes must not appear in the result or logs.
- [ ] Run `uv run pytest packages/fbm_codex_audit/tests/test_transcripts.py -q` and confirm red.
- [ ] Implement `snapshot_transcript(path, expected_uid, policy)` using `lstat`, no symlink following, regular-file and owner checks, a hard read cap, JSON-first then JSONL parsing, and recursive `sanitize_value`.
- [ ] Do not expose an API that lets the future privileged collector open an arbitrary user-supplied path. This function belongs to the unprivileged hook client and returns a bounded `TranscriptSnapshot`.
- [ ] Run the focused tests and the complete package suite.
- [ ] Run Ruff and mypy.
- [ ] Commit:

```bash
git add packages/fbm_codex_audit
git commit -m "feat(audit): capture redacted transcript snapshots"
```

## Task 5: Build an owner-only verifier and viewer CLI

**Files:**

- Create: `packages/fbm_codex_audit/src/fbm_codex_audit/viewer.py`
- Create: `packages/fbm_codex_audit/src/fbm_codex_audit/cli.py`
- Create: `packages/fbm_codex_audit/tests/test_viewer.py`
- Modify: `packages/fbm_codex_audit/pyproject.toml`

- [ ] Add failing tests for `verify`, `sessions`, and `show` filters by actor/date/session/event, stable chronological ordering, JSON output, and refusal when effective UID is not the configured owner UID or root.
- [ ] Add a test that every successful owner viewer operation appends a metadata-only `archive.view` event containing actor, filter digest, result count/status, and no displayed conversation text. An unauthorized process cannot open the archive to self-record; its denied filesystem attempt is covered by the Linux OS audit layer.
- [ ] Add a test that `show` verifies the complete chain before returning any text and exits non-zero without output when verification fails.
- [ ] Run `uv run pytest packages/fbm_codex_audit/tests/test_viewer.py -q` and confirm red.
- [ ] Implement streaming filters; never load an unbounded archive into memory. Default to summaries and require `--include-content` for redacted message/tool text.
- [ ] Add console script `fbm-codex-audit = "fbm_codex_audit.cli:main"` and commands:

```text
fbm-codex-audit verify --archive PATH
fbm-codex-audit sessions --archive PATH [--actor ACTOR] [--since UTC]
fbm-codex-audit show --archive PATH --session SESSION_ID --include-content
```

- [ ] Ensure errors go to stderr, use non-zero exit status, and contain paths/sequences/digests only.
- [ ] Run focused and complete package tests, Ruff, and mypy.
- [ ] Commit:

```bash
git add packages/fbm_codex_audit
git commit -m "feat(audit): add owner archive verifier and viewer"
```

## Task 6: Integrate repository-wide security checks and document the boundary

**Files:**

- Modify: `docs/audit.md`
- Modify: `docs/security-invariants.md`
- Modify: `docs/data-classification.md`
- Modify: `docs/threat-model.md`
- Modify: `docs/architecture.md`
- Modify: `docs/test-report.md`

- [ ] Add a failing regression test if any existing audit serializer accepts a full conversation body; use a synthetic marker and assert it never reaches the Django/PostgreSQL audit payload.
- [ ] Document that conversation content stays only in the VM archive, while existing FBM audit receives metadata/correlation identifiers and never full text.
- [ ] Document archive classification, allowed viewer, prohibited content, recovery behavior, no automatic retention deletion, and limitations: no hidden reasoning and no guarantee of hosted-tool internals.
- [ ] Run:

```bash
uv run pytest packages/fbm_codex_audit packages/fbm_common/tests services/workspace_web/tests/audit services/mcp_gateway/tests/test_tool_audit.py -q
uv run ruff check packages/fbm_codex_audit packages/fbm_common services/workspace_web/apps/audit services/mcp_gateway
uv run mypy packages/fbm_codex_audit/src packages/fbm_common/src
uv run bandit -q -r packages/fbm_codex_audit/src
git diff --check
```

- [ ] Update `docs/test-report.md` with commands, date, pass counts, and explicit statement that fixtures—not production data—were used.
- [ ] Commit:

```bash
git add docs packages/fbm_codex_audit packages/fbm_common services
git commit -m "docs(audit): record conversation archive security boundary"
```

## Completion Gate

- [ ] Re-read the approved design and map every storage/redaction/integrity criterion to a passing test.
- [ ] Run `rg -n "TODO|TBD|placeholder|example\.com|CHANGE_ME" packages/fbm_codex_audit docs/audit.md docs/security-invariants.md docs/data-classification.md docs/threat-model.md` and resolve every production-facing placeholder.
- [ ] Run the full repository test/lint/type/security suite required by the active `AGENTS.md`.
- [ ] Record the final commit SHA. Do not call the core deployable until the managed-hooks plan has also passed.
