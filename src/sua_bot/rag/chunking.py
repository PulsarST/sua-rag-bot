"""Разбиение текста на перекрывающиеся чанки."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from .pdf import Page

_WHITESPACE = re.compile(r"\s+")
_SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?…])\s+")


@dataclass(frozen=True, slots=True)
class Chunk:
    """Фрагмент документа с привязкой к странице."""

    index: int
    page: int
    text: str


def split_text(text: str, size: int, overlap: int) -> list[str]:
    """Режет текст на чанки не длиннее size с перекрытием overlap."""
    text = _WHITESPACE.sub(" ", text).strip()
    if not text:
        return []
    if len(text) <= size:
        return [text]

    pieces: list[str] = []
    for sentence in _SENTENCE_BOUNDARY.split(text):
        sentence = sentence.strip()
        if not sentence:
            continue
        if len(sentence) <= size:
            pieces.append(sentence)
        else:
            # Очень длинное «предложение» (таблица, список) режем жёстко.
            for start in range(0, len(sentence), size):
                pieces.append(sentence[start : start + size])

    chunks: list[str] = []
    current = ""
    for piece in pieces:
        if not current:
            current = piece
            continue
        if len(current) + 1 + len(piece) <= size:
            current = f"{current} {piece}"
            continue

        chunks.append(current)
        tail = _tail(current, overlap, reserve=len(piece) + 1)
        current = f"{tail} {piece}".strip() if tail else piece

    if current:
        chunks.append(current)

    return [chunk.strip() for chunk in chunks if chunk.strip()]


def chunk_pages(pages: Iterable[Page], size: int, overlap: int) -> list[Chunk]:
    """Разбивает все страницы документа на чанки с общим индексом."""
    chunks: list[Chunk] = []
    for page in pages:
        for text in split_text(page.text, size, overlap):
            chunks.append(Chunk(index=len(chunks), page=page.number, text=text))
    return chunks


def _tail(text: str, overlap: int, reserve: int) -> str:
    """Берёт хвост предыдущего чанка, чтобы новый не превысил size."""
    if overlap <= 0:
        return ""

    available = max(len(text) - reserve, 0)
    take = min(overlap, available)
    if take <= 0:
        return ""

    tail = text[-take:]
    space = tail.find(" ")
    if space != -1:
        tail = tail[space + 1:]
    return tail.strip()
