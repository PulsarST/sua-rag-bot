"""Извлечение текста из PDF-документов."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader

_EXTRA_SPACES = re.compile(r"[ \t]+")
_MANY_NEWLINES = re.compile(r"\n{3,}")


@dataclass(frozen=True, slots=True)
class Page:
    """Страница документа с нормализованным текстом."""

    number: int
    text: str


def normalize_text(text: str) -> str:
    """Убирает мусорные пробелы и пустые строки, сохраняя абзацы."""
    text = text.replace("\x00", " ").replace("\r\n", "\n").replace("\r", "\n")
    text = _EXTRA_SPACES.sub(" ", text)
    text = _MANY_NEWLINES.sub("\n\n", text)
    lines = [line.strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line).strip()


def read_pdf(path: Path) -> list[Page]:
    """Возвращает непустые страницы PDF по порядку.

    Бросает ValueError, если файл зашифрован или не читается.
    """
    reader = PdfReader(str(path))

    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception as exc:
            raise ValueError(f"PDF зашифрован и не может быть прочитан: {path}") from exc

    pages: list[Page] = []
    for number, page in enumerate(reader.pages, start=1):
        try:
            raw = page.extract_text() or ""
        except Exception:  # noqa: BLE001 — одна битая страница не должна ломать файл
            raw = ""

        text = normalize_text(raw)
        if text:
            pages.append(Page(number=number, text=text))

    return pages
