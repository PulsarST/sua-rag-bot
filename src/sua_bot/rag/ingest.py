"""Загрузка PDF-документов в Qdrant: PDF → чанки → эмбеддинги → upsert."""

from __future__ import annotations

import argparse
import asyncio
import logging
import uuid
from pathlib import Path

from qdrant_client import models

from ..config import ConfigError, Settings
from .chunking import chunk_pages
from .embeddings import Embedder
from .pdf import read_pdf
from .store import VectorStore

logger = logging.getLogger(__name__)


def main() -> None:
    raise SystemExit(asyncio.run(_run()))


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Загружает PDF-документы из папки в векторную базу Qdrant.",
    )
    parser.add_argument(
        "--docs",
        default="docs",
        help="Папка с PDF-файлами (по умолчанию: docs)",
    )
    parser.add_argument(
        "--recreate",
        action="store_true",
        help="Удалить коллекцию и загрузить документы заново",
    )
    return parser.parse_args()


async def _run() -> int:
    args = _parse_args()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpx2").setLevel(logging.WARNING)

    try:
        settings = Settings.from_env()
    except ConfigError as exc:
        logger.error("%s", exc)
        return 2

    docs_dir = Path(args.docs)
    if not docs_dir.is_dir():
        logger.error("Папка с документами не найдена: %s", docs_dir.resolve())
        return 2

    files = sorted(
        path
        for path in docs_dir.rglob("*")
        if path.is_file() and path.suffix.lower() == ".pdf"
    )
    if not files:
        logger.warning("В папке %s не найдено PDF-файлов", docs_dir.resolve())
        return 1

    store = VectorStore(settings)
    embedder = Embedder(settings)
    failed = 0
    total_chunks = 0

    try:
        await store.wait_until_ready()
        await store.ensure_collection(recreate=args.recreate)

        for path in files:
            source = path.relative_to(docs_dir).as_posix()
            logger.info("Обрабатываю %s", source)

            try:
                pages = read_pdf(path)
            except Exception:
                logger.exception("Не удалось прочитать %s", source)
                failed += 1
                continue

            chunks = chunk_pages(pages, settings.chunk_size, settings.chunk_overlap)
            if not chunks:
                logger.warning(
                    "%s: текстовый слой не найден (возможно, скан без OCR), пропускаю",
                    source,
                )
                failed += 1
                continue

            vectors = await embedder.embed_documents([chunk.text for chunk in chunks])
            if len(vectors) != len(chunks):
                raise RuntimeError(
                    f"{source}: получено {len(vectors)} эмбеддингов "
                    f"для {len(chunks)} чанков"
                )

            points = [
                models.PointStruct(
                    id=str(
                        uuid.uuid5(
                            uuid.NAMESPACE_URL,
                            f"{source}:{chunk.page}:{chunk.index}",
                        )
                    ),
                    vector=vector,
                    payload={
                        "text": chunk.text,
                        "source": source,
                        "page": chunk.page,
                        "chunk": chunk.index,
                    },
                )
                for chunk, vector in zip(chunks, vectors, strict=True)
            ]

            await store.delete_by_source(source)
            await store.upsert(points)

            total_chunks += len(points)
            logger.info(
                "%s: %d стр., %d чанков",
                source,
                len(pages),
                len(points),
            )

        logger.info(
            "Готово: файлов успешно %d из %d, чанков загружено %d",
            len(files) - failed,
            len(files),
            total_chunks,
        )
        return 0 if failed == 0 else 1

    finally:
        await embedder.close()
        await store.close()
