from __future__ import annotations

import multiprocessing
from pathlib import Path

from fbm_codex_audit.models import HookEvent
from fbm_codex_audit.store import SegmentedEventStore


def _append_batch(root_text: str, worker: int, count: int) -> None:
    store = SegmentedEventStore(Path(root_text))
    for item in range(count):
        prompt = f"worker-{worker}-event-{item}"
        store.append(
            HookEvent(
                event_name="UserPromptSubmit",
                session_id=f"session-{worker}-{item}",
                cwd="/srv/fbm/project",
                payload={"prompt": prompt},
                payload_bytes=len(prompt),
            ),
            actor=f"reader-{worker % 2}",
            peer_uid=22001 + (worker % 2),
        )


def test_concurrent_processes_receive_unique_consecutive_sequences(tmp_path: Path) -> None:
    root = tmp_path / "archive"
    context = multiprocessing.get_context("spawn")
    processes = [
        context.Process(target=_append_batch, args=(str(root), worker, 25))
        for worker in range(8)
    ]

    for process in processes:
        process.start()
    for process in processes:
        process.join(timeout=60)

    assert all(process.exitcode == 0 for process in processes)
    result = SegmentedEventStore(root).verify()
    assert result.valid
    assert result.checked_events == 200
