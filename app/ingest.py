"""Background ingestion pipeline: extract -> chunk -> embed -> index -> summarize."""
from __future__ import annotations

import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import chunking, extract, lang, llm, store

_executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="ingest")


def submit(doc_id: str) -> None:
    _executor.submit(_run_safe, doc_id)


def _run_safe(doc_id: str) -> None:
    try:
        process(doc_id)
    except extract.ExtractionError as exc:
        store.upsert_document(doc_id, status="error", stage="error", error=str(exc))
    except Exception as exc:  # pragma: no cover - logged for debugging
        traceback.print_exc()
        store.upsert_document(doc_id, status="error", stage="error", error=llm.friendly_error(exc))


def _sample_text(pages: list[extract.Page], max_tokens: int = 6000) -> str:
    """Take text from the start, middle and end so summaries cover the whole document."""
    full = [p for p in pages if p.text.strip()]
    if not full:
        return ""
    joined = "\n\n".join(f"[{p.number}] {p.text}" for p in full)
    if chunking.count_tokens(joined) <= max_tokens:
        return joined
    budget_chars = max_tokens * 3
    n = len(full)
    picks = sorted(set([0, 1, 2, n // 3, n // 2, (2 * n) // 3, n - 2, n - 1]))
    parts = [f"[{full[i].number}] {full[i].text[: budget_chars // len(picks)]}" for i in picks if 0 <= i < n]
    return "\n\n".join(parts)


PENDING_WARNING = "Searchable by keywords only for now; meaning-based search will be added automatically when OpenAI is available again"


def _embed_inputs(name: str, label: str, chunks: list[dict]) -> list[str]:
    # Contextual header improves retrieval: the embedding knows which document a passage came from.
    return [f"Document: {name} | {label} {c['page']}\n{c['text']}" for c in chunks]


_pending_lock = threading.Lock()


def embed_pending() -> int:
    """Embed documents that were indexed while OpenAI was unavailable. Returns how many were completed."""
    if not _pending_lock.acquire(blocking=False):
        return 0
    done = 0
    try:
        for doc_id in store.pending_doc_ids():
            doc = store.get_document(doc_id)
            chunks = store.load_pending_chunks(doc_id)
            if not doc or not chunks:
                store.clear_pending_chunks(doc_id)
                continue
            try:
                vectors = llm.embed(_embed_inputs(doc["name"], doc.get("location_label", "Page"), chunks))
            except llm.EmbeddingsUnavailable:
                break
            store.add_chunks(doc_id, chunks, vectors)
            store.clear_pending_chunks(doc_id)
            warnings = [w for w in doc.get("warnings", []) if not w.startswith(PENDING_WARNING)]
            store.upsert_document(doc_id, embedding_pending=False, warnings=warnings)
            done += 1
    finally:
        _pending_lock.release()
    return done


def submit_embed_pending() -> None:
    if store.pending_doc_ids():
        _executor.submit(embed_pending)


def summarize(name: str, pages: list[extract.Page], location_label: str) -> dict:
    sample = _sample_text(pages)
    prompt = (
        "You are analysing a document uploaded to a question-answering system. Using only the excerpts below, "
        "return JSON with these keys:\n"
        '  "title": a short descriptive title (keep the document\'s language),\n'
        '  "doc_type": e.g. research paper, policy, invoice, textbook chapter, contract, report, notes,\n'
        '  "language": main language of the document (e.g. English, Urdu),\n'
        '  "summary": 3-5 sentence summary in English,\n'
        '  "key_points": 4-6 short bullet strings in English,\n'
        '  "topics": 3-6 short topic tags,\n'
        '  "suggested_questions": 4 specific questions a reader could ask that the document answers (in English).\n'
        f"Numbers in square brackets are {location_label.lower()} numbers.\n\n"
        f"Document file name: {name}\n\nExcerpts:\n{sample}"
    )
    data = llm.chat_json([{"role": "user", "content": prompt}], max_tokens=1200)
    return {
        "title": str(data.get("title") or Path(name).stem)[:160],
        "doc_type": str(data.get("doc_type") or "document")[:60],
        "doc_language": str(data.get("language") or lang.detect_language(sample))[:40],
        "summary": str(data.get("summary") or ""),
        "key_points": [str(x) for x in (data.get("key_points") or [])][:6],
        "topics": [str(x) for x in (data.get("topics") or [])][:6],
        "suggested_questions": [str(x) for x in (data.get("suggested_questions") or [])][:4],
    }


def process(doc_id: str) -> None:
    doc = store.get_document(doc_id)
    if not doc:
        return
    path = store.file_path(doc_id)
    if path is None:
        raise extract.ExtractionError("The uploaded file is missing on the server.")

    store.upsert_document(doc_id, status="processing", stage="Reading text", progress=10)
    result = extract.extract(path)
    store.save_pages(doc_id, [{"number": p.number, "text": p.text, "ocr": p.ocr} for p in result.pages])

    store.upsert_document(doc_id, stage="Splitting into passages", progress=30)
    chunks = chunking.chunk_pages(result.pages)
    if not chunks:
        raise extract.ExtractionError("No readable text was found in this file.")

    store.upsert_document(doc_id, stage=f"Creating embeddings for {len(chunks)} passages", progress=45)
    label = result.location_label
    chunk_dicts = [{"index": c.index, "page": c.page, "text": c.text} for c in chunks]
    embedding_pending = False
    try:
        vectors = llm.embed(_embed_inputs(doc["name"], label, chunk_dicts))
        store.upsert_document(doc_id, stage="Saving to vector database", progress=75)
        store.add_chunks(doc_id, chunk_dicts, vectors)
    except llm.EmbeddingsUnavailable as exc:
        # OpenAI is unavailable: index for keyword search now, add meaning-based search later.
        store.save_pending_chunks(doc_id, chunk_dicts)
        embedding_pending = True
        result.warnings.append(f"{PENDING_WARNING} ({exc})")

    store.upsert_document(doc_id, stage="Summarising", progress=85)
    try:
        meta = summarize(doc["name"], result.pages, label)
    except Exception as exc:
        meta = {"title": Path(doc["name"]).stem, "summary": "", "key_points": [], "topics": [],
                "suggested_questions": [], "doc_type": "document", "doc_language": "Unknown"}
        result.warnings.append(f"Summary unavailable: {llm.friendly_error(exc)}")

    words = sum(len(p.text.split()) for p in result.pages)
    store.upsert_document(
        doc_id,
        status="ready",
        stage="Ready",
        progress=100,
        error=None,
        kind=result.kind,
        location_label=label,
        page_count=result.page_count,
        chunk_count=len(chunks),
        token_count=sum(c.tokens for c in chunks),
        word_count=words,
        ocr_pages=result.ocr_pages,
        warnings=result.warnings,
        empty_pages=[p.number for p in result.pages if not p.text.strip()][:50],
        embedding_pending=embedding_pending,
        **meta,
    )
