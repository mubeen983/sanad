"""FastAPI application: REST + Server-Sent-Events API and static frontend."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import time
import uuid
from pathlib import Path
from typing import Iterator

from collections import defaultdict, deque

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import chats, config, evaluation, ingest, llm, rag, store

app = FastAPI(title="Sanad — Document Question Answering", version="1.0.0")
STATIC_DIR = config.BASE_DIR / "static"


# ---------------------------------------------------------------- access control (public deployments)

AUTH_COOKIE = "sanad_access"
_OPEN_PATHS = {"/api/login", "/api/health"}


def _token() -> str:
    return hmac.new(config.APP_PASSWORD.encode(), b"sanad-access-v1", hashlib.sha256).hexdigest()


def _authed(request: Request) -> bool:
    return not config.APP_PASSWORD or hmac.compare_digest(request.cookies.get(AUTH_COOKIE, ""), _token())


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "unknown")


_hits: dict[tuple[str, str], deque] = defaultdict(deque)
_LIMITED = {"/api/ask": "q", "/api/compare": "q", "/api/verify": "q", "/api/eval/generate": "q", "/api/eval/run": "q",
            "/api/documents": "u"}


def _rate_limited(request: Request) -> str | None:
    kind = _LIMITED.get(request.url.path) if request.method == "POST" else None
    limit = {"q": config.RATE_LIMIT_QUESTIONS_PER_HOUR, "u": config.RATE_LIMIT_UPLOADS_PER_HOUR}.get(kind or "", 0)
    if not kind or limit <= 0:
        return None
    key, now = (_client_ip(request), kind), time.time()
    q = _hits[key]
    while q and now - q[0] > 3600:
        q.popleft()
    if len(q) >= limit:
        wait = int(3600 - (now - q[0])) // 60 + 1
        what = "questions" if kind == "q" else "uploads"
        return f"This demo allows {limit} {what} per hour for each visitor. Try again in about {wait} minutes."
    q.append(now)
    return None


@app.middleware("http")
async def access_control(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/") and path not in _OPEN_PATHS and not _authed(request):
        return JSONResponse({"error": "Enter the access code to use this demo."}, status_code=401)
    if path.startswith("/api/") and (msg := _rate_limited(request)):
        return JSONResponse({"error": msg}, status_code=429)
    return await call_next(request)


class LoginRequest(BaseModel):
    password: str


@app.post("/api/login")
def login(req: LoginRequest):
    if not config.APP_PASSWORD:
        return {"ok": True}
    if not hmac.compare_digest(req.password.strip(), config.APP_PASSWORD):
        time.sleep(1)  # slow down guessing
        raise HTTPException(401, "That access code is not correct.")
    resp = JSONResponse({"ok": True})
    resp.set_cookie(AUTH_COOKIE, _token(), max_age=14 * 24 * 3600, httponly=True, samesite="lax",
                    secure=bool(os.getenv("SPACE_ID") or os.getenv("RENDER")))
    return resp


# ---------------------------------------------------------------- helpers


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


def _resolve_doc_ids(requested: list[str] | None) -> list[str]:
    ready = store.ready_ids()
    if not requested:
        return ready
    allowed = set(ready)
    return [d for d in requested if d in allowed]


def _safe_name(name: str) -> str:
    name = Path(name or "document").name
    name = re.sub(r"[\x00-\x1f<>:\"/\\|?*]", "_", name).strip(" .") or "document"
    return name[:180]


def _check_question(text: str) -> str:
    text = (text or "").strip()
    if not text:
        raise HTTPException(400, "Type a question first.")
    if len(text) > config.MAX_QUESTION_CHARS:
        raise HTTPException(400, f"Questions can be at most {config.MAX_QUESTION_CHARS} characters long.")
    return text


def _check_model(model: str | None) -> str:
    ids = {m["id"] for m in config.AVAILABLE_MODELS}
    return model if model in ids else config.CHAT_MODEL


# ---------------------------------------------------------------- meta


@app.on_event("startup")
def _finish_pending_embeddings():
    ingest.submit_embed_pending()


@app.get("/api/health")
def health():
    return {"ok": True, "key_configured": bool(config.OPENAI_API_KEY), "documents": len(store.list_documents()),
            "providers": llm.status()}


@app.get("/api/config")
def get_config():
    return {
        "models": config.AVAILABLE_MODELS,
        "default_model": config.CHAT_MODEL,
        "embedding_model": config.EMBEDDING_MODEL,
        "default_top_k": config.DEFAULT_TOP_K,
        "max_file_mb": config.MAX_FILE_MB,
        "max_files": config.MAX_FILES_PER_UPLOAD,
        "max_question_chars": config.MAX_QUESTION_CHARS,
        "extensions": sorted(config.SUPPORTED_EXTENSIONS),
        "chunk_tokens": config.CHUNK_TOKENS,
        "chunk_overlap": config.CHUNK_OVERLAP_TOKENS,
    }


@app.get("/api/stats")
def stats():
    docs = store.list_documents()
    ready = [d for d in docs if d.get("status") == "ready"]
    return {
        "documents": len(docs),
        "ready": len(ready),
        "pages": sum(d.get("page_count", 0) for d in ready),
        "chunks": sum(d.get("chunk_count", 0) for d in ready),
        "words": sum(d.get("word_count", 0) for d in ready),
        "chats": len(chats.list_all()),
    }


# ---------------------------------------------------------------- documents


@app.post("/api/documents")
async def upload(files: list[UploadFile] = File(...)):
    if not files:
        raise HTTPException(400, "Choose at least one file.")
    if len(files) > config.MAX_FILES_PER_UPLOAD:
        raise HTTPException(400, f"Upload at most {config.MAX_FILES_PER_UPLOAD} files at a time.")
    results = []
    limit = config.MAX_FILE_MB * 1024 * 1024
    for f in files:
        name = _safe_name(f.filename or "")
        ext = Path(name).suffix.lower()
        if ext not in config.SUPPORTED_EXTENSIONS:
            results.append({"name": name, "status": "rejected",
                            "error": f"{ext or 'This file type'} is not supported. Use PDF, Word (.docx), TXT, Markdown, CSV, HTML or an image."})
            continue
        data = bytearray()
        too_big = False
        while chunk := await f.read(1024 * 1024):
            data.extend(chunk)
            if len(data) > limit:
                too_big = True
                break
        if too_big:
            results.append({"name": name, "status": "rejected", "error": f"File is larger than {config.MAX_FILE_MB} MB."})
            continue
        if not data:
            results.append({"name": name, "status": "rejected", "error": "This file is empty."})
            continue
        if ext == ".pdf" and not bytes(data[:1024]).lstrip().startswith(b"%PDF"):
            results.append({"name": name, "status": "rejected", "error": "This file is not a valid PDF (it may be renamed from another format)."})
            continue
        sha = hashlib.sha256(data).hexdigest()
        existing = store.find_by_hash(sha)
        if existing:
            results.append({**existing, "duplicate": True})
            continue
        doc_id = uuid.uuid4().hex[:12]
        (config.UPLOAD_DIR / f"{doc_id}{ext}").write_bytes(data)
        doc = store.upsert_document(doc_id, name=name, ext=ext, size=len(data), sha256=sha,
                                    status="queued", stage="Waiting", progress=2, error=None)
        ingest.submit(doc_id)
        results.append(doc)
    return {"results": results}


@app.get("/api/documents")
def documents():
    return {"documents": store.list_documents()}


@app.get("/api/documents/{doc_id}")
def document(doc_id: str):
    doc = store.get_document(doc_id)
    if not doc:
        raise HTTPException(404, "Document not found.")
    return doc


@app.delete("/api/documents/{doc_id}")
def delete_document(doc_id: str):
    if not store.delete_document(doc_id):
        raise HTTPException(404, "Document not found.")
    return {"deleted": doc_id}


@app.post("/api/documents/{doc_id}/retry")
def retry_document(doc_id: str):
    doc = store.get_document(doc_id)
    if not doc:
        raise HTTPException(404, "Document not found.")
    if doc.get("status") != "error":
        raise HTTPException(400, "Only failed documents can be retried.")
    store.upsert_document(doc_id, status="queued", stage="Waiting", progress=2, error=None)
    ingest.submit(doc_id)
    return store.get_document(doc_id)


@app.get("/api/documents/{doc_id}/file")
def document_file(doc_id: str):
    path = store.file_path(doc_id)
    doc = store.get_document(doc_id)
    if not path or not doc:
        raise HTTPException(404, "File not found.")
    return FileResponse(path, filename=doc["name"], content_disposition_type="inline")


@app.get("/api/documents/{doc_id}/pages")
def document_pages(doc_id: str):
    if not store.get_document(doc_id):
        raise HTTPException(404, "Document not found.")
    return {"pages": store.load_pages(doc_id)}


# ---------------------------------------------------------------- Q&A


class AskRequest(BaseModel):
    question: str
    chat_id: str | None = None
    doc_ids: list[str] | None = None
    model: str | None = None
    top_k: int = Field(default=config.DEFAULT_TOP_K, ge=1, le=20)
    temperature: float = Field(default=0.2, ge=0, le=1)


class CompareRequest(BaseModel):
    doc_ids: list[str]
    focus: str = ""
    chat_id: str | None = None
    model: str | None = None


def _stream(events: Iterator[dict], chat_id: str | None, user_msg: dict) -> Iterator[str]:
    sources, plan, done, followups = [], {}, None, []
    confidence = None
    try:
        for ev in events:
            if ev["type"] == "sources":
                sources, confidence = ev["sources"], ev.get("confidence")
            elif ev["type"] == "plan":
                plan = ev["plan"]
            elif ev["type"] == "done":
                done = ev
            elif ev["type"] == "followups":
                followups = ev["questions"]
            yield _sse(ev)
    except Exception as exc:
        yield _sse({"type": "error", "message": llm.friendly_error(exc)})
    if chat_id and done:
        chats.append(chat_id, user_msg, {
            "role": "assistant", "content": done["answer"], "sources": sources, "cited": done["cited"],
            "language": done.get("language"), "confidence": confidence, "timing": done.get("timing"),
            "model": done.get("model"), "provider": done.get("provider"), "followups": followups, "mode": user_msg.get("mode", "ask"),
            "plan": {k: plan.get(k) for k in ("standalone", "queries", "intent")}, "ts": time.time(),
        })
    yield _sse({"type": "end"})


@app.post("/api/ask")
def ask(req: AskRequest):
    question = _check_question(req.question)
    doc_ids = _resolve_doc_ids(req.doc_ids)
    if not doc_ids:
        if req.doc_ids:
            raise HTTPException(400, "None of the selected documents are ready yet.")
        raise HTTPException(400, "Upload a document first, then ask a question about it.")
    history = []
    if req.chat_id:
        chat = chats.get(req.chat_id)
        if chat is None:
            raise HTTPException(404, "Chat not found.")
        history = [{"role": m["role"], "content": m["content"]} for m in chat["messages"]]
    events = rag.answer_stream(question, history, doc_ids, model=_check_model(req.model), top_k=req.top_k, temperature=req.temperature)
    user_msg = {"role": "user", "content": question, "doc_ids": doc_ids, "mode": "ask", "ts": time.time()}
    return StreamingResponse(_stream(events, req.chat_id, user_msg), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/compare")
def compare(req: CompareRequest):
    doc_ids = _resolve_doc_ids(req.doc_ids)
    doc_ids = list(dict.fromkeys(doc_ids))
    if len(doc_ids) < 2:
        raise HTTPException(400, "Select at least two ready documents to compare.")
    if len(doc_ids) > 5:
        raise HTTPException(400, "Compare at most five documents at a time.")
    focus = (req.focus or "").strip()[: config.MAX_QUESTION_CHARS]
    if req.chat_id and chats.get(req.chat_id) is None:
        raise HTTPException(404, "Chat not found.")
    names = [store.get_document(d)["name"] for d in doc_ids]
    label = f"Compare {', '.join(names)}" + (f" — {focus}" if focus else "")
    events = rag.compare_stream(doc_ids, focus, model=_check_model(req.model))
    user_msg = {"role": "user", "content": label, "doc_ids": doc_ids, "mode": "compare", "ts": time.time()}
    return StreamingResponse(_stream(events, req.chat_id, user_msg), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class VerifyRequest(BaseModel):
    question: str
    answer: str
    sources: list[dict]


@app.post("/api/verify")
def verify(req: VerifyRequest):
    if not req.answer.strip():
        raise HTTPException(400, "There is no answer to verify.")
    try:
        return rag.judge(req.question, req.answer, req.sources)
    except Exception as exc:
        raise HTTPException(502, llm.friendly_error(exc))


# ---------------------------------------------------------------- chats


@app.get("/api/chats")
def list_chats():
    return {"chats": chats.list_all()}


@app.post("/api/chats")
def new_chat():
    return chats.create()


@app.get("/api/chats/{chat_id}")
def get_chat(chat_id: str):
    chat = chats.get(chat_id)
    if not chat:
        raise HTTPException(404, "Chat not found.")
    return chat


class RenameRequest(BaseModel):
    title: str


@app.patch("/api/chats/{chat_id}")
def rename_chat(chat_id: str, req: RenameRequest):
    chat = chats.get(chat_id)
    if not chat:
        raise HTTPException(404, "Chat not found.")
    chat["title"] = req.title.strip()[:100] or chat["title"]
    chats.save(chat)
    return chat


@app.delete("/api/chats/{chat_id}")
def delete_chat(chat_id: str):
    if not chats.delete(chat_id):
        raise HTTPException(404, "Chat not found.")
    return {"deleted": chat_id}


@app.get("/api/chats/{chat_id}/export")
def export_chat(chat_id: str):
    chat = chats.get(chat_id)
    if not chat:
        raise HTTPException(404, "Chat not found.")
    lines = [f"# {chat['title']}", "", f"_Exported from Sanad on {time.strftime('%Y-%m-%d %H:%M')}_", ""]
    for m in chat["messages"]:
        if m["role"] == "user":
            lines += [f"## Q: {m['content']}", ""]
        else:
            lines += [m["content"], ""]
            cited = set(m.get("cited") or [])
            refs = [s for s in m.get("sources", []) if s["n"] in cited]
            if refs:
                lines.append("**References**")
                lines += [f"- [{s['n']}] {s['doc_name']}, {s['location_label']} {s['page']}" for s in refs]
                lines.append("")
    filename = re.sub(r"[^\w\- ]", "", chat["title"])[:50].strip() or "chat"
    return PlainTextResponse("\n".join(lines), media_type="text/markdown; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{filename}.md"'})


# ---------------------------------------------------------------- evaluation


class GenerateRequest(BaseModel):
    doc_ids: list[str] | None = None
    n: int = Field(default=6, ge=1, le=25)
    languages: list[str] = ["English"]


class EvalRequest(BaseModel):
    doc_ids: list[str] | None = None
    testset: list[dict]
    model: str | None = None
    top_k: int = Field(default=config.DEFAULT_TOP_K, ge=1, le=20)


@app.post("/api/eval/generate")
def eval_generate(req: GenerateRequest):
    doc_ids = _resolve_doc_ids(req.doc_ids)
    if not doc_ids:
        raise HTTPException(400, "Upload a document before generating test questions.")
    langs = [l for l in req.languages if l in ("English", "Urdu", "Roman Urdu")] or ["English"]
    try:
        return {"testset": evaluation.generate_testset(doc_ids, req.n, langs)}
    except Exception as exc:
        raise HTTPException(502, llm.friendly_error(exc))


@app.post("/api/eval/run")
def eval_run(req: EvalRequest):
    doc_ids = _resolve_doc_ids(req.doc_ids)
    testset = [t for t in req.testset if isinstance(t.get("question"), str) and t["question"].strip()][:50]
    if not doc_ids:
        raise HTTPException(400, "Upload a document first.")
    if not testset:
        raise HTTPException(400, "Add at least one test question.")
    run = evaluation.start(doc_ids, testset, _check_model(req.model), req.top_k)
    return {"id": run["id"], "status": run["status"]}


@app.get("/api/eval/runs")
def eval_runs():
    return {"runs": evaluation.history()}


@app.get("/api/eval/runs/{run_id}")
def eval_get(run_id: str):
    run = evaluation.get(run_id)
    if not run:
        raise HTTPException(404, "Evaluation run not found.")
    return run


# ---------------------------------------------------------------- frontend


@app.exception_handler(HTTPException)
async def http_error(_, exc: HTTPException):
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def validation_error(_, exc: RequestValidationError):
    first = exc.errors()[0] if exc.errors() else {}
    field = ".".join(str(x) for x in first.get("loc", [])[1:]) or "request"
    return JSONResponse({"error": f"Invalid {field}: {first.get('msg', 'bad value')}"}, status_code=422)


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def index(request: Request):
    if not _authed(request):
        return FileResponse(STATIC_DIR / "login.html")
    return FileResponse(STATIC_DIR / "index.html")
