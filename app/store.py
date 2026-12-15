"""Storage layer.

* Document registry  -> data/documents.json (metadata, status, summaries)
* Extracted pages     -> data/uploads/<id>.pages.json (used by the source viewer)
* Vector database     -> ChromaDB (persistent, cosine similarity)
* Keyword index       -> BM25 over the same chunks, rebuilt in memory when documents change
"""
from __future__ import annotations

import json
import math
import re
import threading
import time
from pathlib import Path
from typing import Any

import chromadb
import numpy as np
from rank_bm25 import BM25Okapi

from . import config

_lock = threading.RLock()

# ---------------------------------------------------------------- registry


def _load_registry() -> dict[str, dict]:
    if config.REGISTRY_FILE.exists():
        try:
            return json.loads(config.REGISTRY_FILE.read_text("utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


_registry: dict[str, dict] = _load_registry()


def _save_registry() -> None:
    tmp = config.REGISTRY_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(_registry, ensure_ascii=False, indent=1), "utf-8")
    tmp.replace(config.REGISTRY_FILE)


def list_documents() -> list[dict]:
    with _lock:
        return sorted((dict(d) for d in _registry.values()), key=lambda d: d.get("created_at", 0), reverse=True)


def get_document(doc_id: str) -> dict | None:
    with _lock:
        d = _registry.get(doc_id)
        return dict(d) if d else None


def find_by_hash(sha: str) -> dict | None:
    with _lock:
        for d in _registry.values():
            if d.get("sha256") == sha and d.get("status") != "error":
                return dict(d)
    return None


def upsert_document(doc_id: str, **fields: Any) -> dict:
    with _lock:
        doc = _registry.setdefault(doc_id, {"id": doc_id, "created_at": time.time()})
        doc.update(fields)
        doc["updated_at"] = time.time()
        _save_registry()
        return dict(doc)


def ready_ids() -> list[str]:
    with _lock:
        return [d["id"] for d in _registry.values() if d.get("status") == "ready"]


def pages_path(doc_id: str) -> Path:
    return config.UPLOAD_DIR / f"{doc_id}.pages.json"


def save_pages(doc_id: str, pages: list[dict]) -> None:
    pages_path(doc_id).write_text(json.dumps(pages, ensure_ascii=False), "utf-8")


def load_pages(doc_id: str) -> list[dict]:
    p = pages_path(doc_id)
    return json.loads(p.read_text("utf-8")) if p.exists() else []


def file_path(doc_id: str) -> Path | None:
    doc = get_document(doc_id)
    if not doc:
        return None
    p = config.UPLOAD_DIR / f"{doc_id}{doc.get('ext', '')}"
    return p if p.exists() else None


# ---------------------------------------------------------------- vector store

_chroma = chromadb.PersistentClient(path=str(config.CHROMA_DIR), settings=chromadb.Settings(anonymized_telemetry=False))
_collection = _chroma.get_or_create_collection(
    name="chunks", embedding_function=None, metadata={"hnsw:space": "cosine"}
)


def add_chunks(doc_id: str, chunks: list[dict], embeddings: list[list[float]]) -> None:
    """chunks: [{"index", "page", "text"}]"""
    ids = [f"{doc_id}:{c['index']}" for c in chunks]
    metas = [{"doc_id": doc_id, "page": int(c["page"]), "index": int(c["index"])} for c in chunks]
    for i in range(0, len(ids), 500):
        _collection.add(
            ids=ids[i : i + 500],
            embeddings=embeddings[i : i + 500],
            documents=[c["text"] for c in chunks[i : i + 500]],
            metadatas=metas[i : i + 500],
        )
    _invalidate_bm25()


def delete_document(doc_id: str) -> bool:
    with _lock:
        existed = doc_id in _registry
        _registry.pop(doc_id, None)
        _save_registry()
    try:
        _collection.delete(where={"doc_id": doc_id})
    except Exception:
        pass
    for p in config.UPLOAD_DIR.glob(f"{doc_id}*"):
        p.unlink(missing_ok=True)
    _invalidate_bm25()
    return existed


def vector_search(query_embedding: list[float], doc_ids: list[str], k: int) -> list[dict]:
    if not doc_ids:
        return []
    where = {"doc_id": doc_ids[0]} if len(doc_ids) == 1 else {"doc_id": {"$in": doc_ids}}
    res = _collection.query(
        query_embeddings=[query_embedding],
        n_results=k,
        where=where,
        include=["documents", "metadatas", "distances"],
    )
    out = []
    for cid, text, meta, dist in zip(res["ids"][0], res["documents"][0], res["metadatas"][0], res["distances"][0]):
        out.append({"id": cid, "doc_id": meta["doc_id"], "page": meta["page"], "index": meta["index"], "text": text, "similarity": 1 - dist})
    return out


# Chunks that are indexed for keyword search but not yet embedded (OpenAI was unavailable at upload time).

def _pending_path(doc_id: str) -> Path:
    return config.UPLOAD_DIR / f"{doc_id}.chunks.json"


def save_pending_chunks(doc_id: str, chunks: list[dict]) -> None:
    _pending_path(doc_id).write_text(json.dumps(chunks, ensure_ascii=False), "utf-8")
    _invalidate_bm25()


def load_pending_chunks(doc_id: str) -> list[dict]:
    p = _pending_path(doc_id)
    return json.loads(p.read_text("utf-8")) if p.exists() else []


def clear_pending_chunks(doc_id: str) -> None:
    _pending_path(doc_id).unlink(missing_ok=True)
    _invalidate_bm25()


def pending_doc_ids() -> list[str]:
    return [p.name.split(".")[0] for p in config.UPLOAD_DIR.glob("*.chunks.json")]


def chunk_count(doc_id: str) -> int:
    return len(_collection.get(where={"doc_id": doc_id}, include=[])["ids"])


def get_chunks(doc_id: str) -> list[dict]:
    pending = load_pending_chunks(doc_id)
    if pending:
        return [{"id": f"{doc_id}:{c['index']}", "doc_id": doc_id, "page": c["page"], "index": c["index"], "text": c["text"]} for c in pending]
    res = _collection.get(where={"doc_id": doc_id}, include=["documents", "metadatas"])
    items = [
        {"id": i, "doc_id": doc_id, "page": m["page"], "index": m["index"], "text": t}
        for i, t, m in zip(res["ids"], res["documents"], res["metadatas"])
    ]
    return sorted(items, key=lambda c: c["index"])


def get_embeddings(doc_id: str) -> np.ndarray:
    res = _collection.get(where={"doc_id": doc_id}, include=["embeddings", "metadatas"])
    if not len(res["ids"]):
        return np.zeros((0, 1))
    return np.array(res["embeddings"], dtype=np.float32)


# ---------------------------------------------------------------- keyword (BM25) index

class _BM25(BM25Okapi):
    """BM25 with Lucene's IDF, which stays positive. The classic formula goes negative for words found in more than
    half of the passages, which breaks keyword search in small libraries (e.g. one or two documents)."""

    def _calc_idf(self, nd):
        for word, freq in nd.items():
            self.idf[word] = math.log(1 + (self.corpus_size - freq + 0.5) / (freq + 0.5))


_bm25: BM25Okapi | None = None
_bm25_items: list[dict] = []
_STOP = set(
    "a an the of to in on for and or is are was were be been by with as at it this that from what which who how why when "
    "does do did can could should would will about into than then there their its your you me i we our".split()
)
_TOKEN = re.compile(r"[\w؀-ۿ]+", re.UNICODE)


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP and len(t) > 1]


def _invalidate_bm25() -> None:
    global _bm25
    with _lock:
        _bm25 = None


def _ensure_bm25() -> None:
    global _bm25, _bm25_items
    with _lock:
        if _bm25 is not None:
            return
        res = _collection.get(include=["documents", "metadatas"])
        _bm25_items = [
            {"id": i, "doc_id": m["doc_id"], "page": m["page"], "index": m["index"], "text": t}
            for i, t, m in zip(res["ids"], res["documents"], res["metadatas"])
        ]
        for did in pending_doc_ids():
            _bm25_items.extend(
                {"id": f"{did}:{c['index']}", "doc_id": did, "page": c["page"], "index": c["index"], "text": c["text"]}
                for c in load_pending_chunks(did)
            )
        corpus = [tokenize(it["text"]) or ["_"] for it in _bm25_items]
        _bm25 = _BM25(corpus) if corpus else None


def keyword_search(query: str, doc_ids: list[str], k: int) -> list[dict]:
    _ensure_bm25()
    tokens = tokenize(query)
    if _bm25 is None or not tokens:
        return []
    scores = _bm25.get_scores(tokens)
    allowed = set(doc_ids)
    ranked = sorted(
        (i for i in range(len(_bm25_items)) if _bm25_items[i]["doc_id"] in allowed and scores[i] > 0),
        key=lambda i: scores[i],
        reverse=True,
    )[:k]
    return [{**_bm25_items[i], "bm25": float(scores[i])} for i in ranked]
