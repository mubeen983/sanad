"""Token-aware chunking with overlap. Chunks never cross a page boundary so citations stay exact."""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from . import config
from .extract import Page


@dataclass
class Chunk:
    index: int
    page: int
    text: str
    tokens: int


@lru_cache(maxsize=1)
def _encoder():
    try:
        import tiktoken

        return tiktoken.get_encoding("cl100k_base")
    except Exception:  # offline or not installed: fall back to an estimate
        return None


def count_tokens(text: str) -> int:
    enc = _encoder()
    if enc is None:
        return max(1, len(text) // 4)
    return len(enc.encode(text, disallowed_special=()))


# Sentence boundaries for English and Urdu (۔ is the Urdu full stop, ؟ the question mark)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?۔؟])\s+|\n+")


def _split_units(text: str, max_tokens: int) -> list[str]:
    """Split text into sentence-sized units; break up any unit that is itself too long."""
    units: list[str] = []
    for part in _SENTENCE_SPLIT.split(text):
        part = part.strip()
        if not part:
            continue
        if count_tokens(part) <= max_tokens:
            units.append(part)
            continue
        words = part.split(" ")
        buf: list[str] = []
        for w in words:
            buf.append(w)
            if count_tokens(" ".join(buf)) >= max_tokens:
                units.append(" ".join(buf))
                buf = []
        if buf:
            units.append(" ".join(buf))
    return units


def chunk_pages(pages: list[Page], chunk_tokens: int | None = None, overlap_tokens: int | None = None) -> list[Chunk]:
    chunk_tokens = chunk_tokens or config.CHUNK_TOKENS
    overlap_tokens = config.CHUNK_OVERLAP_TOKENS if overlap_tokens is None else overlap_tokens
    chunks: list[Chunk] = []

    for page in pages:
        units = _split_units(page.text, chunk_tokens)
        current: list[tuple[str, int]] = []
        size = 0
        for unit in units:
            t = count_tokens(unit)
            if size + t > chunk_tokens and current:
                text = " ".join(u for u, _ in current)
                chunks.append(Chunk(len(chunks), page.number, text, size))
                # carry trailing sentences forward as overlap
                carry: list[tuple[str, int]] = []
                carry_size = 0
                for u, ut in reversed(current):
                    if carry_size + ut > overlap_tokens:
                        break
                    carry.insert(0, (u, ut))
                    carry_size += ut
                current, size = carry, carry_size
            current.append((unit, t))
            size += t
        if current:
            text = " ".join(u for u, _ in current)
            # avoid a tiny trailing chunk that only repeats overlap
            if chunks and chunks[-1].page == page.number and size < 40 and text in chunks[-1].text:
                continue
            chunks.append(Chunk(len(chunks), page.number, text, size))
    return chunks
