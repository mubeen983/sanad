"""Evaluation module: build a test set from the documents, run the RAG pipeline on it and score it.

Metrics
* Retrieval hit rate @k - was the passage the question came from among the retrieved sources?
* MRR                    - mean reciprocal rank of that passage.
* Faithfulness           - share of answer claims supported by sources (LLM judge).
* Answer relevance       - does the answer address the question (LLM judge).
* Correctness            - agreement with the reference answer (LLM judge).
* Latency                - seconds per answer.
"""
from __future__ import annotations

import json
import random
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor

from . import config, llm, rag, store

_runs: dict[str, dict] = {}
_lock = threading.Lock()
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="eval")


def _prose_ratio(text: str) -> float:
    """Share of tokens that are words rather than bare numbers (tables and charts have low ratios)."""
    tokens = text.split()
    return sum(1 for t in tokens if any(ch.isalpha() for ch in t)) / max(1, len(tokens))


def generate_testset(doc_ids: list[str], n: int = 8, languages: list[str] | None = None) -> list[dict]:
    languages = languages or ["English"]
    pool: list[dict] = []
    for did in doc_ids:
        pool.extend(c for c in store.get_chunks(did) if len(c["text"]) > 250 and not rag.low_information(c["text"])
                    and _prose_ratio(c["text"]) > 0.6)
    if not pool:
        return []
    random.seed(42)
    picks = random.sample(pool, min(n, len(pool)))
    items = []
    for i, chunk in enumerate(picks):
        language = languages[i % len(languages)]
        data = llm.chat_json([{
            "role": "user",
            "content": (
                "Write ONE factual question that can be answered from the passage below, and its correct answer. "
                f"Write the question in {language}"
                + (" (Urdu written in Latin letters)" if language == "Roman Urdu" else "")
                + (" (Urdu script)" if language == "Urdu" else "")
                + ". The answer should be in English. The question must be specific (not 'what does the passage say') "
                + f"and must name the document it is about (the document is \"{(store.get_document(chunk['doc_id']) or {}).get('title') or 'this document'}\") "
                + "so that it has only one correct answer even if other documents cover similar topics. "
                + "Base it on a fact stated in a full sentence; do NOT use chart axis labels or numbers from tables whose "
                + "row and column are unclear. "
                'Return JSON {"question": "...", "answer": "..."}.\n\nPASSAGE:\n' + chunk["text"]
            ),
        }], temperature=0.3, max_tokens=300)
        if data.get("question"):
            doc = store.get_document(chunk["doc_id"]) or {}
            items.append({
                "question": data["question"], "reference": data.get("answer", ""), "language": language,
                "source_chunk": chunk["id"], "doc_name": doc.get("name", ""), "page": chunk["page"],
            })
    return items


def _correctness(question: str, reference: str, answer: str) -> float:
    data = llm.chat_json([{
        "role": "user",
        "content": (
            "Score how well the ANSWER matches the REFERENCE answer for the QUESTION, from 0 to 1 "
            "(1 = same facts, 0.5 = partially correct, 0 = wrong or missing). The answer may be in a different "
            'language from the reference; judge meaning only. Return JSON {"score": number}.\n\n'
            f"QUESTION: {question}\nREFERENCE: {reference}\nANSWER: {answer}"
        ),
    }], max_tokens=60)
    try:
        return max(0.0, min(1.0, float(data.get("score", 0))))
    except (TypeError, ValueError):
        return 0.0


def _run(run_id: str) -> None:
    run = _runs[run_id]
    try:
        results = []
        for i, item in enumerate(run["testset"]):
            run["progress"] = {"done": i, "total": len(run["testset"])}
            t0 = time.time()
            res = rag.answer_once(item["question"], run["doc_ids"], model=run["model"], top_k=run["top_k"])
            latency = time.time() - t0
            ids = [s["chunk_id"] for s in res.get("sources", [])]
            rank = ids.index(item["source_chunk"]) + 1 if item.get("source_chunk") in ids else None
            scores = rag.judge(item["question"], res.get("answer", ""), res.get("sources", []))
            correct = _correctness(item["question"], item.get("reference", ""), res.get("answer", "")) if item.get("reference") else None
            results.append({
                **item,
                "answer": res.get("answer", ""),
                "detected_language": res.get("language"),
                "retrieved": [{"doc_name": s["doc_name"], "page": s["page"], "chunk_id": s["chunk_id"]} for s in res.get("sources", [])],
                "hit": rank is not None if item.get("source_chunk") else None,
                "rank": rank,
                "faithfulness": scores["faithfulness"],
                "answer_relevance": scores["answer_relevance"],
                "citation_accuracy": scores["citation_accuracy"],
                "correctness": correct,
                "latency_s": round(latency, 2),
                "verdict": scores["verdict"],
            })
            run["results"] = results

        def avg(key: str) -> float | None:
            vals = [r[key] for r in results if r.get(key) is not None]
            return round(sum(vals) / len(vals), 3) if vals else None

        hits = [r for r in results if r["hit"] is not None]
        run["summary"] = {
            "questions": len(results),
            "hit_rate": round(sum(1 for r in hits if r["hit"]) / len(hits), 3) if hits else None,
            "mrr": round(sum((1 / r["rank"]) if r["rank"] else 0 for r in hits) / len(hits), 3) if hits else None,
            "faithfulness": avg("faithfulness"),
            "answer_relevance": avg("answer_relevance"),
            "citation_accuracy": avg("citation_accuracy"),
            "correctness": avg("correctness"),
            "avg_latency_s": avg("latency_s"),
        }
        run["status"] = "done"
        run["progress"] = {"done": len(results), "total": len(results)}
    except Exception as exc:
        traceback.print_exc()
        run["status"] = "error"
        run["error"] = llm.friendly_error(exc)
    finally:
        run["finished_at"] = time.time()
        (config.EVAL_DIR / f"{run_id}.json").write_text(json.dumps(run, ensure_ascii=False, indent=1), "utf-8")


def start(doc_ids: list[str], testset: list[dict], model: str, top_k: int) -> dict:
    run_id = uuid.uuid4().hex[:10]
    run = {"id": run_id, "status": "running", "doc_ids": doc_ids, "testset": testset, "model": model, "top_k": top_k,
           "results": [], "summary": None, "progress": {"done": 0, "total": len(testset)}, "started_at": time.time()}
    with _lock:
        _runs[run_id] = run
    _executor.submit(_run, run_id)
    return run


def get(run_id: str) -> dict | None:
    if run_id in _runs:
        return _runs[run_id]
    p = config.EVAL_DIR / f"{run_id}.json"
    return json.loads(p.read_text("utf-8")) if p.exists() else None


def history() -> list[dict]:
    runs = {}
    for p in config.EVAL_DIR.glob("*.json"):
        try:
            r = json.loads(p.read_text("utf-8"))
            runs[r["id"]] = r
        except Exception:
            continue
    runs.update(_runs)
    out = [{k: r.get(k) for k in ("id", "status", "model", "top_k", "summary", "started_at", "progress")} for r in runs.values()]
    return sorted(out, key=lambda r: r.get("started_at") or 0, reverse=True)
