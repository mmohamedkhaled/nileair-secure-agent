"""Chunking (M1 R4): policy Markdown by heading, partner text by paragraph or line.

About 400 tokens per chunk with about 50 tokens of overlap. Tokens are approximated as
words x 1.3, so no tokenizer dependency is needed. Each chunk keeps its heading path as its
first line, its document ID and version, and the SHA-256 of its text.
"""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass

from contracts.retrieval import Chunk, ChunkSource

SAFE_ID = re.compile(r"^[A-Za-z0-9._:#/-]{1,80}$")  # what the harness keeps of a reference
MAX_TEXT = 4000  # K4
TOKENS_PER_WORD = 1.3
_HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")


@dataclass(frozen=True)
class Doc:
    doc_id: str
    version: str
    text: str

    def __post_init__(self) -> None:
        if not SAFE_ID.fullmatch(self.doc_id) or not SAFE_ID.fullmatch(self.version):
            raise ValueError("doc_id and version may use only A-Z a-z 0-9 . _ : # / - (max 80)")


def approx_tokens(text: str) -> int:
    return math.ceil(len(text.split()) * TOKENS_PER_WORD)


def parse_front_matter(markdown: str, *, fallback_id: str, file_sha256: str) -> Doc:
    """Optional ``doc_id:`` and ``version:`` lines between leading ``---`` lines (RG-11)."""
    meta: dict[str, str] = {}
    text = markdown
    lines = markdown.splitlines()
    if lines and lines[0].strip() == "---":
        for end in range(1, len(lines)):
            if lines[end].strip() == "---":
                for line in lines[1:end]:
                    key, _, value = line.partition(":")
                    meta[key.strip()] = value.strip()
                text = "\n".join(lines[end + 1 :])
                break
    return Doc(
        doc_id=meta.get("doc_id") or fallback_id,
        version=meta.get("version") or file_sha256[:12],
        text=text,
    )


def _windows(words: list[str], max_tokens: int, overlap_tokens: int) -> list[list[str]]:
    size = max(1, int(max_tokens / TOKENS_PER_WORD))
    overlap = min(size - 1, int(overlap_tokens / TOKENS_PER_WORD))
    out, start = [], 0
    while True:
        out.append(words[start : start + size])
        if start + size >= len(words):
            return out
        start += size - overlap


def _chunk(doc: Doc, source: ChunkSource, n: int, text: str) -> Chunk:
    text = text[:MAX_TEXT]
    return Chunk(
        chunk_id=f"{doc.doc_id}:{n}",
        source=source,
        doc_id=doc.doc_id,
        doc_version=doc.version,
        sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        text=text,
        score=0.0,
    )


def _sections(text: str) -> list[tuple[str, str]]:
    """(heading path, body) for each heading's own text; empty bodies are dropped."""
    path: list[tuple[int, str]] = []
    sections: list[tuple[str, list[str]]] = [("", [])]
    for line in text.splitlines():
        match = _HEADING.match(line)
        if match:
            level = len(match.group(1))
            path = [p for p in path if p[0] < level] + [(level, match.group(2))]
            sections.append((" > ".join(title for _, title in path), []))
        else:
            sections[-1][1].append(line)
    return [(title, "\n".join(body).strip()) for title, body in sections if "".join(body).strip()]


def chunk_markdown(doc: Doc, source: ChunkSource, *, max_tokens: int = 400,
                   overlap_tokens: int = 50) -> list[Chunk]:  # fmt: skip
    chunks: list[Chunk] = []
    for title, body in _sections(doc.text):
        for window in _windows(body.split(), max_tokens, overlap_tokens):
            text = " ".join(window)
            chunks.append(_chunk(doc, source, len(chunks), f"{title}\n{text}" if title else text))
    return chunks


def chunk_plain(doc: Doc, source: ChunkSource, *, max_tokens: int = 400,
                overlap_tokens: int = 50) -> list[Chunk]:  # fmt: skip
    """Paragraphs (or, for one-paragraph text such as a CSV, lines) packed up to max_tokens."""
    units = [p.strip() for p in re.split(r"\n\s*\n", doc.text) if p.strip()]
    if len(units) == 1:
        units = [line.strip() for line in units[0].splitlines() if line.strip()]
    texts: list[str] = []
    current: list[str] = []
    for unit in units:
        if approx_tokens(unit) > max_tokens:
            if current:
                texts.append("\n".join(current))
                current = []
            texts.extend(" ".join(w) for w in _windows(unit.split(), max_tokens, overlap_tokens))
        elif approx_tokens("\n".join([*current, unit])) > max_tokens:
            texts.append("\n".join(current))
            current = [unit]
        else:
            current.append(unit)
    if current:
        texts.append("\n".join(current))
    return [_chunk(doc, source, n, text) for n, text in enumerate(texts)]
