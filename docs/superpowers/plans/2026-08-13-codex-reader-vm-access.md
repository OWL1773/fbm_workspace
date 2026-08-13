# Codex Linux Reader VM and SSH Access Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run a dedicated Ubuntu reader environment on the Mac mini where two personally attributed colleagues can use Codex over SSH, read one owner-published project snapshot, make no project changes, and have supported Codex plus OS execution activity auditable.

**Architecture:** Lima runs an ARM64 Ubuntu 24.04 VM with no host mounts and a single SSH port forwarded to one explicit private Mac address. Two fixed reader slots have separate Linux UIDs and SSH keys. A forced SSH command permits Codex login and the remote `codex app-server`, while Linux permissions make `/srv/fbm/project` immutable to readers. The owner publishes verified Git snapshots from macOS. Linux `auditd` emits argument-free process/login metadata into the same tamper-evident archive, and the owner backs the archive up through an encrypted restic stream.

**Tech Stack:** macOS 26, Lima 2.1.2, Apple Virtualization.framework, Ubuntu 24.04 LTS ARM64, OpenSSH, Linux auditd, systemd, Python 3.13 via uv, Codex CLI, Git, restic, pytest.

## Global Constraints

- Execute the audit-core and managed-hooks plans first; do not onboard a colleague before both completion gates pass.
- VM name is `fbm-codex-reader`; SSH is host port `2222` to guest port `2222`.
- The host bind address must be one explicit RFC1918 address or Tailscale CGNAT address `100.64.0.0/10`. Reject `0.0.0.0`, `::`, public IPs, loopback for go-live, multicast, and an address not assigned to the Mac.
- When colleagues are outside the Mac mini’s LAN, require Tailscale or another VPN/mesh path. Do not configure router/public port forwarding.
- Lima `mounts` must be exactly empty. Do not mount the owner home, checkout, backup, Docker socket, production VM, secrets, or removable storage.
- Reader logins are fixed `fbm_reader_1` (UID 22001) and `fbm_reader_2` (UID 22002). The root-owned actor map assigns each slot a personal actor slug at onboarding.
- Readers have no `sudo`, shell escape outside the forced Codex entry point, Docker/Lima/virtualization groups, archive access, owner files, production access, or backup access.
- SSH, audit, backup, VM, and project synchronization scripts must be idempotent and fail closed on ambiguous state.
- Store no private SSH key, Codex token, OAuth token, backup password, production credential, transcript, or archive segment in Git.

---

## Task 1: Define and validate the pinned Lima VM

**Files:**

- Create: `infra/codex_reader_vm/lima.yaml`
- Create: `infra/codex_reader_vm/scripts/render_lima.py`
- Create: `infra/codex_reader_vm/tests/test_lima_config.py`
- Create: `infra/codex_reader_vm/tests/test_render_lima.py`

- [ ] Add failing tests asserting `aarch64`, 2 CPUs, 4 GiB memory, 30 GiB disk, `vmType: vz`, no containerd, `mounts: []`, disabled proxy inheritance, and exactly one explicit TCP forward from host `2222` to guest `2222`.
- [ ] Pin only this image and digest:

```yaml
images:
  - location: "https://cloud-images.ubuntu.com/releases/noble/release-20260518/ubuntu-24.04-server-cloudimg-arm64.img"
    arch: "aarch64"
    digest: "sha256:6a61b967ba4a27dd1966f835a67643073ed55c2860ce3dc1cb0517282e6b8bec"
```

- [ ] Add parameterized failing tests that reject wildcard/public/loopback/multicast IPs, malformed addresses, shell metacharacters, a private address not present on the Mac, an occupied host port, and an existing VM with a different template digest.
- [ ] Implement `render_lima.py --listen-address ADDRESS --output PATH` with standard-library IP parsing and `ifconfig`/socket verification. Render through structured replacement, never a shell-evaluated template.
- [ ] Keep guest port 22 for Lima’s internal loopback SSH. Configure a second guest listener on 2222 for readers because Lima reserves forwarding around port 22.
- [ ] Run focused tests, Ruff, mypy, and `limactl validate` against a rendered temporary file.
- [ ] Commit:

```bash
git add infra/codex_reader_vm
git commit -m "feat(reader-vm): define isolated pinned Lima guest"
```

## Task 2: Provision Ubuntu, Python, Codex, and audit services reproducibly

**Files:**

- Create: `infra/codex_reader_vm/provision/10-base.sh`
- Create: `infra/codex_reader_vm/provision/20-python-audit.sh`
- Create: `infra/codex_reader_vm/provision/30-codex.sh`
- Create: `infra/codex_reader_vm/provision/versions.toml`
- Create: `infra/codex_reader_vm/tests/test_provisioning.py`

- [ ] Add structural failing tests for `set -Eeuo pipefail`, noninteractive apt, explicit package names, pinned/recorded tool versions, root ownership, restrictive modes, no curl-to-shell execution, no secrets on command lines, and no production endpoints.
- [ ] Provision only `openssh-server`, `auditd`, `audispd-plugins`, `ca-certificates`, `curl`, `git`, `jq`, `unzip`, and runtime libraries. Enable unattended security updates; do not install Docker, database clients, desktop UI, or generic remote administration.
- [ ] Disable guest swap and verify `swapon --show` is empty so transient raw audit records cannot be paged to disk before the realtime plugin discards argument fields.
- [ ] Install uv into `/opt/fbm-toolchain`, use it to install Python 3.13, build a venv at `/opt/fbm-codex-audit/venv`, and install the locally built `fbm_codex_audit` wheel copied by the owner. Record wheel SHA-256.
- [ ] Download the official Codex standalone installer to a file over TLS, compute and record its SHA-256, inspect that it installs only under the staging account, execute it as an unprivileged staging user, verify `codex --version` and hook support, then copy the final binary root-owned to `/usr/local/bin/codex`. Never execute `curl | sh`.
- [ ] Install the managed hook wrapper under `/usr/local/libexec/fbm-codex-audit/hook`, the collector CLI under `/opt/fbm-codex-audit/venv/bin`, systemd units, `/etc/codex/requirements.toml`, and root-owned archive/config directories.
- [ ] Run scripts twice in a disposable VM and assert the second run makes no account/permission/config drift.
- [ ] Run package tests plus provisioning structural tests inside Ubuntu.
- [ ] Commit:

```bash
git add infra/codex_reader_vm packages/fbm_codex_audit
git commit -m "feat(reader-vm): provision pinned Codex audit runtime"
```

## Task 3: Harden SSH and manage two personal reader keys

**Files:**

- Create: `infra/codex_reader_vm/sshd/60-fbm-readers.conf`
- Create: `infra/codex_reader_vm/guest/reader_ssh_entry.py`
- Create: `infra/codex_reader_vm/guest/manage_reader.py`
- Create: `infra/codex_reader_vm/scripts/manage_reader.py`
- Create: `infra/codex_reader_vm/tests/test_ssh_hardening.py`
- Create: `infra/codex_reader_vm/tests/test_manage_reader.py`
- Create: `infra/codex_reader_vm/tests/test_reader_ssh_entry.py`

- [ ] Add failing SSH configuration tests requiring port 2222, public-key authentication, disabled password/KbdInteractive/root login, disabled agent/TCP/X11/stream-local forwarding and tunneling, explicit reader group matching, session/time limits, and `ForceCommand`.
- [ ] Bind the reader endpoint to guest `127.0.0.1:2222`; keep Lima’s internal administrative SSH on guest port 22. Only Lima’s explicit private-address forward may reach reader port 2222.
- [ ] Add failing account tests for exact UIDs 22001/22002, no sudo/admin groups, home mode 0700, key mode 0600, duplicate key refusal, malformed/non-Ed25519 key refusal, actor-map update, one-slot revocation, and idempotent re-enable.
- [ ] Add forced-entry tests:

  - empty original command starts interactive `codex` for personal sign-in/use;
  - the exact app-server argv emitted by the installed Codex desktop/CLI is accepted;
  - shell metacharacters, environment assignments, pipes, redirects, arbitrary commands, SFTP/SCP, and unknown app-server flags are rejected;
  - accepted commands are executed as argv without `shell=True` or `eval`;
  - command metadata/digest is audited after redaction.

- [ ] Implement `manage_reader.py add --slot {1,2} --actor ACTOR --public-key-file FILE`, `revoke --slot`, `status`, and `fingerprint`. The host wrapper passes key material over Lima’s internal admin channel; key content never enters process arguments or repository files.
- [ ] Write authorized-key options and the sshd `ForceCommand` so direct shell access is impossible while Codex login/app-server works.
- [ ] Validate with `sshd -t`, `sshd -T -C user=fbm_reader_1,host=localhost,addr=PRIVATE_TEST_IP`, focused pytest, Ruff, mypy, and Bandit.
- [ ] Commit:

```bash
git add infra/codex_reader_vm
git commit -m "feat(reader-vm): enforce personal key-only Codex SSH"
```

## Task 4: Publish safe read-only Git snapshots

**Files:**

- Create: `infra/codex_reader_vm/scripts/publish_project.py`
- Create: `infra/codex_reader_vm/guest/install_snapshot.py`
- Create: `infra/codex_reader_vm/tests/test_publish_project.py`
- Create: `infra/codex_reader_vm/tests/test_install_snapshot.py`

- [ ] Add failing host tests that reject a dirty source tree, unknown repository identity, uncommitted commit, disallowed branch, symlinks, submodules, special Git modes, files larger than the policy limit, absolute/traversal paths, and secret/config paths.
- [ ] Add failing guest tests for tar traversal, symlink/hardlink/device/FIFO members, duplicate paths, excessive count/bytes, mode/owner preservation, digest mismatch, and overwrite of an existing release.
- [ ] Export only the committed tree with `git archive`; do not send `.git`, history, untracked files, owner checkout metadata, credentials, or host paths.
- [ ] Build a signed manifest containing repository identity, branch, commit SHA, tree SHA, archive SHA-256, file count, total bytes, and UTC publication time. Sign with a dedicated owner key stored outside Git; verify inside the VM before extraction.
- [ ] Form the release path by appending the validated 40-hex `manifest.commit_sha` to `/srv/fbm/releases`; install it as root:`fbm-readers`, directories 0550, files 0440, explicitly required executable scripts 0550, and no reader-writable ancestor. Atomically update root-owned `/srv/fbm/project` only after full verification.
- [ ] Record `project.snapshot_published` metadata in the archive. Never delete old releases automatically in the MVP.
- [ ] Test as both reader UIDs that reading works and create/write/rename/delete/chmod/Git-ref operations fail.
- [ ] Run focused tests, Ruff, mypy, Bandit, and a real disposable-VM publication.
- [ ] Commit:

```bash
git add infra/codex_reader_vm
git commit -m "feat(reader-vm): publish immutable project snapshots"
```

## Task 5: Add Linux login and argument-free process audit

**Files:**

- Create: `infra/codex_reader_vm/audit/auditd.conf`
- Create: `infra/codex_reader_vm/audit/fbm-codex-os-audit.conf`
- Create: `infra/codex_reader_vm/audit/60-fbm-readers.rules`
- Create: `packages/fbm_codex_audit/src/fbm_codex_audit/os_audit.py`
- Create: `packages/fbm_codex_audit/tests/test_os_audit.py`
- Create: `infra/codex_reader_vm/tests/test_audit_rules.py`

- [ ] Add failing streaming-parser tests for compound Linux audit record grouping and strict allowlisting of only event ID/time, record type, success/exit, syscall, PID/PPID, UID/AUID/session, executable, command basename, terminal, address, and configured audit key.
- [ ] Prove parser output never contains argv, `proctitle`, environment, raw line, SSH public key, or a synthetic secret.
- [ ] Configure auditd with `write_logs = no`, a bounded dispatcher queue, `overflow_action = suspend`, and a root-owned realtime plugin at `/usr/local/libexec/fbm-codex-audit/os-audit`. Raw `EXECVE`/`PROCTITLE` records may exist only in the plugin’s memory/stdin and must never be written to `/var/log/audit`, journal, swap, temporary files, exceptions, or stdout/stderr.
- [ ] Add ARM64 `execve`/`execveat` rules for AUID 22001–22002 plus login/session and write/attribute attempts under `/srv/fbm/project`. Detect the installed architecture in the structural test and reject irrelevant or missing architecture rules.
- [ ] Implement the root-only auditd plugin with bounded line/event queues, compound-event grouping, UID-to-actor mapping, immediate discard of argv/proctitle/raw records, allowlisted normalization, periodic health heartbeat, and append through the same hash-chain store.
- [ ] Make the collector deny `SessionStart` and the next actionable hook when the auditd plugin heartbeat is stale or reports overflow/restart; recovery requires a fresh heartbeat and valid chain verification.
- [ ] Add an alert when reader execution cannot be correlated to an accepted Codex tool/session event; label time/UID correlation as inference, not proof.
- [ ] Inside the VM run:

```bash
sudo augenrules --check
sudo augenrules --load
sudo auditctl -l
```

- [ ] Execute a synthetic command whose argv contains a unique fake token. Confirm there is no raw audit log, and journal, normalized archive, plugin diagnostics, backup stream, and service logs contain executable metadata but never the fake token.
- [ ] Confirm SSH login/logout and a direct denied SSH command produce personal AUID metadata and an alert.
- [ ] Run focused tests, Ruff, mypy, and Bandit.
- [ ] Commit:

```bash
git add infra/codex_reader_vm packages/fbm_codex_audit
git commit -m "feat(reader-vm): ingest argument-free Linux process audit"
```

## Task 6: Add encrypted backup, restore verification, and Mac startup

**Files:**

- Create: `infra/codex_reader_vm/scripts/backup_archive.py`
- Create: `infra/codex_reader_vm/scripts/verify_archive_backup.py`
- Create: `infra/codex_reader_vm/launchd/ru.fbm.codex-reader-vm.plist`
- Create: `infra/codex_reader_vm/launchd/ru.fbm.codex-audit-backup.plist`
- Create: `infra/codex_reader_vm/tests/test_backup.py`
- Create: `infra/codex_reader_vm/tests/test_launchd.py`

- [ ] Add failing tests that reject a backup repository inside Git, the Lima VM directory, or a reader-visible path; reject a password in argv/environment/plain files; and require macOS Keychain lookup.
- [ ] Install restic on the owner Mac, initialize one dedicated encrypted repository at an owner-selected path, and store only its random password in macOS Keychain under service `ru.fbm.codex-audit.restic`.
- [ ] Ask the collector to seal and sign a checkpoint, then stream only that immutable sealed segment set from the VM over Lima’s internal admin connection directly to `restic backup --stdin`; do not write an unencrypted host copy or tar a segment while it is being appended.
- [ ] Verify restic integrity and restore the latest snapshot to an owner-only temporary directory, run the audit-chain verifier, then move the temporary directory to Trash/remove it after successful verification using an exact validated path.
- [ ] Add owner LaunchAgents for VM startup and daily backup/verification. Use absolute current Homebrew/Lima paths, bounded resource/time limits, and metadata-only logs.
- [ ] Simulate backup target unavailable: active sessions continue while a health alert is raised; onboarding a new reader and archive deletion remain blocked until backup health returns.
- [ ] Commit:

```bash
git add infra/codex_reader_vm
git commit -m "feat(reader-vm): back up audit archive with restic"
```

## Task 7: Write owner and colleague runbooks

**Files:**

- Modify: `docs/codex-ssh-reader-onboarding.md`
- Modify: `docs/admin-runbook.md`
- Modify: `docs/incident-response.md`
- Modify: `docs/backup-and-restore.md`
- Modify: `docs/deployment.md`
- Modify: `docs/architecture.md`
- Modify: `docs/threat-model.md`
- Modify: `docs/acceptance-test.md`

- [ ] Document the exact owner sequence: select private/VPN address, render/start VM, install runtime, publish commit, enroll each public key into a different slot, share personal login plus host-key fingerprint, verify audit/backup, then enable access.
- [ ] Document colleague steps for Ed25519 key generation, sending only `.pub`, SSH config alias, out-of-band host fingerprint verification, personal Codex sign-in, Settings → Connections → SSH, project path `/srv/fbm/project`, and a read-only smoke prompt.
- [ ] Put this notice before the first login instructions:

```text
На reader-VM сохраняется полный разрешённый текст рабочих запросов, видимых ответов
Codex и локальных tool events. Секреты маскируются, но не вставляйте пароли, токены,
приватные ключи, персональные ставки или конфиденциальные исходные документы.
```

- [ ] Document revocation of one slot, Codex/OAuth token revocation by that colleague, SSH key replacement, snapshot publication, archive viewing/verification, collector recovery, disk-full behavior, restic restore, and VM rebuild from Git-controlled config.
- [ ] State limitations plainly: no hidden reasoning; hosted tools may lack individual tool events; redaction reduces but cannot mathematically eliminate accidental secret capture.
- [ ] Run `rg` for stale direct-macOS-account language and unresolved production placeholders, then commit:

```bash
git add docs
git commit -m "docs(reader-vm): add SSH onboarding and operations runbooks"
```

## Task 8: Deploy and pass the live acceptance gate

**Files:**

- Modify: `docs/test-report.md`

- [ ] Obtain each colleague’s preferred display/actor name and Ed25519 public key through a trusted channel. Never request or accept their private key.
- [ ] Choose one explicit Mac mini LAN/Tailscale address and confirm each colleague can route to it without public port forwarding.
- [ ] Create `fbm-codex-reader`, install all components, publish the approved commit, configure encrypted backup, and record versions/config hashes without credentials.
- [ ] Enroll reader 1 and reader 2 separately; give each only their login, host address/port, and independently verified VM ED25519 host-key fingerprint.
- [ ] As both readers, prove:

  - personal key succeeds and the other reader’s key/login combination fails;
  - Codex desktop discovers the SSH alias and opens `/srv/fbm/project`;
  - each signs into their own ChatGPT/Codex account;
  - project reads work; create/write/delete/rename/chmod and direct shell/SFTP/forwarding fail;
  - full synthetic prompt and visible answer appear under the correct actor;
  - Bash, unified exec, apply_patch attempt, MCP, permission, subagent, and compaction fixtures are recorded where Codex exposes hooks;
  - owner can verify/view; readers cannot;
  - Linux metadata sees an out-of-hook attempt without argv;
  - stopping collector blocks the next prompt/tool; restart plus verification restores service;
  - tampering is detected and backup restore verifies.

- [ ] Revoke reader 1 and prove reader 2 continues to work; re-enroll reader 1 with a newly generated test key and prove the old key remains invalid.
- [ ] Record exact commands, versions, timestamps, pass/fail results, snapshot commit/tree, hook configuration hash, SSH host fingerprint, and redacted evidence identifiers in `docs/test-report.md`.
- [ ] Commit:

```bash
git add docs/test-report.md
git commit -m "test(reader-vm): record live SSH audit acceptance"
```

## Completion Gate

- [ ] Run the repository test/lint/type/security suite and every infrastructure structural test.
- [ ] Run `limactl validate`, `sshd -t`, `systemd-analyze verify`, `augenrules --check`, archive verification, and restic verification on the live versions.
- [ ] Inspect `limactl list --json` and effective config to prove `mounts: []`, pinned image digest, private bind address, port 2222 only, and resource limits.
- [ ] Run `ss -lntp` in the VM and prove reader port 2222 is guest-loopback only; run `lsof -nP -iTCP:2222 -sTCP:LISTEN` on macOS and prove the forward is bound only to the approved private address, never wildcard/public.
- [ ] Search Git and generated deployment evidence for private-key headers, bearer/token/password sentinels, archive text, transcript files, restic password, and colleague Codex credentials.
- [ ] Do not call access live until both colleagues have personal attribution, the audit chain is healthy, the snapshot is read-only, and an encrypted backup has passed restore verification.
