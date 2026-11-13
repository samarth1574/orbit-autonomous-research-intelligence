"""Structure-aware chunking with configurable size and overlap (in words).

Blocks are joined into one normalized document text; every chunk records its
character offsets into that text, its page range and its section path, so it
can be traced back to the original source. Chunks never cross a section
boundary and prefer to end at a sentence boundary.
"""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass

from app.rag.parsing import Block

_WORD = re.compile(r"\S+")
_SENTENCE_END = re.compile(r"[.!?;:][\"')\]]*$")
BLOCK_SEPARATOR = "\n\n"


@dataclass(frozen=True)
class ChunkDraft:
    text: str
    page_start: int | None
    page_end: int | None
    section_path: str | None
    char_start: int
    char_end: int
    token_count: int  # words


@dataclass(frozen=True)
class _Word:
    start: int
    end: int
    block: int


def document_text(blocks: list[Block]) -> tuple[str, list[int]]:
    """The joined document text and the start offset of each block."""
    starts: list[int] = []
    parts: list[str] = []
    offset = 0
    for block in blocks:
        starts.append(offset)
        parts.append(block.text)
        offset += len(block.text) + len(BLOCK_SEPARATOR)
    return BLOCK_SEPARATOR.join(parts), starts


def chunk_blocks(blocks: list[Block], size_words: int, overlap_words: int) -> list[ChunkDraft]:
    if size_words <= 0 or not 0 <= overlap_words < size_words:
        raise ValueError("require size_words > 0 and 0 <= overlap_words < size_words")
    text, starts = document_text(blocks)
    words = [
        _Word(m.start(), m.end(), bisect.bisect_right(starts, m.start()) - 1)
        for m in _WORD.finditer(text)
    ]

    # Split the word stream wherever the section changes.
    groups: list[list[_Word]] = []
    for word in words:
        section = blocks[word.block].section_path
        if groups and blocks[groups[-1][-1].block].section_path == section:
            groups[-1].append(word)
        else:
            groups.append([word])

    drafts: list[ChunkDraft] = []
    for group in groups:
        drafts.extend(_window(group, blocks, text, size_words, overlap_words))
    return drafts


def _window(
    words: list[_Word], blocks: list[Block], text: str, size: int, overlap: int
) -> list[ChunkDraft]:
    drafts: list[ChunkDraft] = []
    start = 0
    total = len(words)
    while start < total:
        end = min(start + size, total)
        if end < total:
            # Prefer to end on a sentence boundary in the last 40% of the window.
            floor = start + max(1, int(size * 0.6))
            for candidate in range(end, floor, -1):
                last = words[candidate - 1]
                if _SENTENCE_END.search(text[last.start : last.end]):
                    end = candidate
                    break
        drafts.append(_draft(words[start:end], blocks, text))
        if end >= total:
            break
        start = max(end - overlap, start + 1)
    return drafts


def _draft(words: list[_Word], blocks: list[Block], text: str) -> ChunkDraft:
    pages = [page for w in words if (page := blocks[w.block].page) is not None]
    first, last = words[0], words[-1]
    return ChunkDraft(
        text=text[first.start : last.end],
        page_start=min(pages) if pages else None,
        page_end=max(pages) if pages else None,
        section_path=blocks[first.block].section_path,
        char_start=first.start,
        char_end=last.end,
        token_count=len(words),
    )
