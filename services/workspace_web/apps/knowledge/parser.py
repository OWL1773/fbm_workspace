from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

MAX_CHUNK_CHARS = 8_000
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


@dataclass(frozen=True, slots=True)
class ParsedKnowledgeChunk:
    ordinal: int
    heading_path: str
    start_line: int
    end_line: int
    text: str
    text_sha256: str


def _heading_title(raw: str) -> str:
    return re.sub(r"\s+#+\s*$", "", raw).strip()


def _split_section(
    lines: list[tuple[int, str]],
    *,
    heading_path: str,
) -> list[tuple[str, int, int, str]]:
    groups: list[tuple[str, int, int, str]] = []
    current: list[tuple[int, str]] = []
    current_chars = 0
    for line_number, line in lines:
        added = len(line) + (1 if current else 0)
        if current and current_chars + added > MAX_CHUNK_CHARS:
            text = "\n".join(value for _, value in current).rstrip()
            groups.append((heading_path, current[0][0], current[-1][0], text))
            current = []
            current_chars = 0
        if len(line) > MAX_CHUNK_CHARS:
            raise ValueError("Markdown contains an oversized line")
        current.append((line_number, line))
        current_chars += len(line) + (1 if len(current) > 1 else 0)
    if current:
        text = "\n".join(value for _, value in current).rstrip()
        if text:
            groups.append((heading_path, current[0][0], current[-1][0], text))
    return groups


def parse_markdown(text: str) -> list[ParsedKnowledgeChunk]:
    if not text.strip():
        raise ValueError("Markdown is empty")
    heading_stack: list[str] = []
    sections: list[tuple[str, list[tuple[int, str]]]] = []
    current_path = "Документ"
    current_lines: list[tuple[int, str]] = []

    for line_number, line in enumerate(text.splitlines(), start=1):
        match = _HEADING.match(line)
        if match:
            if current_lines:
                sections.append((current_path, current_lines))
            level = len(match.group(1))
            title = _heading_title(match.group(2))
            heading_stack = heading_stack[: level - 1]
            heading_stack.append(title)
            current_path = " / ".join(heading_stack)
            current_lines = [(line_number, line)]
        else:
            current_lines.append((line_number, line))
    if current_lines:
        sections.append((current_path, current_lines))

    raw_chunks: list[tuple[str, int, int, str]] = []
    for heading_path, lines in sections:
        raw_chunks.extend(_split_section(lines, heading_path=heading_path))
    return [
        ParsedKnowledgeChunk(
            ordinal=ordinal,
            heading_path=heading_path,
            start_line=start_line,
            end_line=end_line,
            text=chunk_text,
            text_sha256=hashlib.sha256(chunk_text.encode("utf-8")).hexdigest(),
        )
        for ordinal, (heading_path, start_line, end_line, chunk_text) in enumerate(
            raw_chunks,
            start=1,
        )
    ]
