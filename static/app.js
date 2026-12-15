/* Sanad — frontend application (no build step, no framework). */
(() => {
  "use strict";

  // ------------------------------------------------------------------ helpers
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const esc = window.Markdown.escape;
  const ARABIC = /[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]/g;
  const isUrdu = (t) => {
    const a = ((t || "").match(ARABIC) || []).length;
    const l = ((t || "").match(/[A-Za-z]/g) || []).length;
    return a > 0 && a / (a + l) >= 0.3;
  };
  const langAttrs = (t) => (isUrdu(t) ? ' lang="ur" dir="rtl"' : ' dir="auto"');
  const fmtBytes = (b) => (b > 1e6 ? (b / 1e6).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1e3)) + " KB");
  const fmtNum = (n) => (n || 0).toLocaleString();
  const pct = (v) => (v == null ? "–" : Math.round(v * 100) + "%");
  const timeAgo = (ts) => {
    const s = Date.now() / 1000 - ts;
    if (s < 60) return "just now";
    if (s < 3600) return Math.floor(s / 60) + " min ago";
    if (s < 86400) return Math.floor(s / 3600) + " h ago";
    return new Date(ts * 1000).toLocaleDateString();
  };
  const icon = {
    copy: '<svg viewBox="0 0 24 24"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V6a2 2 0 012-2h9"/></svg>',
    check: '<svg viewBox="0 0 24 24"><path d="M5 12l5 5 9-10"/></svg>',
    shield: '<svg viewBox="0 0 24 24"><path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/><path d="M8.5 12l2.5 2.5 4.5-5"/></svg>',
    speak: '<svg viewBox="0 0 24 24"><path d="M4 9v6h4l5 4V5L8 9z"/><path d="M16.5 8.5a5 5 0 010 7M19 6a8.5 8.5 0 010 12"/></svg>',
    trash: '<svg viewBox="0 0 24 24"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/></svg>',
    edit: '<svg viewBox="0 0 24 24"><path d="M4 20h4L19 9l-4-4L4 16z"/></svg>',
    dots: '<svg viewBox="0 0 24 24"><circle cx="12" cy="5" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="12" cy="19" r="1"/></svg>',
    ext: '<svg viewBox="0 0 24 24"><path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 01-1 1H5a1 1 0 01-1-1V7a1 1 0 011-1h5"/></svg>',
    retry: '<svg viewBox="0 0 24 24"><path d="M4 12a8 8 0 0114-5.3L20 9M20 4v5h-5M20 12a8 8 0 01-14 5.3L4 15M4 20v-5h5"/></svg>',
    info: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.5"/></svg>',
  };

  async function api(path, opts = {}) {
    const init = { ...opts, headers: { ...(opts.body && !(opts.body instanceof FormData) ? { "Content-Type": "application/json" } : {}), ...(opts.headers || {}) } };
    if (init.body && typeof init.body === "object" && !(init.body instanceof FormData)) init.body = JSON.stringify(init.body);
    let res;
    try {
      res = await fetch(path, init);
    } catch (e) {
      if (e.name === "AbortError") throw e;
      throw new Error("Cannot reach the Sanad server. Check that it is running.");
    }
    const ct = res.headers.get("content-type") || "";
    const data = ct.includes("json") ? await res.json() : await res.text();
    if (res.status === 401 && !path.startsWith("/api/login")) { location.reload(); throw new Error("Enter the access code."); }
    if (!res.ok) throw new Error((data && data.error) || (typeof data === "string" && data) || `Request failed (${res.status})`);
    return data;
  }

  function toast(msg, kind = "info", ms = 4200) {
    const el = document.createElement("div");
    el.className = "toast" + (kind === "error" ? " error" : "");
    el.innerHTML = msg;
    $("#toasts").appendChild(el);
    setTimeout(() => el.remove(), ms);
  }

  // ------------------------------------------------------------------ in-app dialogs (replace confirm / prompt)
  function dialog({ title, message = "", confirmLabel = "OK", cancelLabel = "Cancel", danger = false, input = null }) {
    return new Promise((resolve) => {
      const prev = document.activeElement;
      const back = document.createElement("div");
      back.className = "modal-backdrop";
      back.innerHTML = `<div class="modal" role="dialog" aria-modal="true" aria-labelledby="mdlT">
          <h3 id="mdlT">${esc(title)}</h3>
          ${message ? `<p>${message}</p>` : ""}
          ${input !== null ? `<input class="modal-input" dir="auto" maxlength="100" value="${esc(input)}">` : ""}
          <div class="modal-actions">
            <button class="btn" data-m="cancel">${esc(cancelLabel)}</button>
            <button class="btn ${danger ? "danger-solid" : "primary"}" data-m="ok">${esc(confirmLabel)}</button>
          </div></div>`;
      document.body.appendChild(back);
      const field = back.querySelector(".modal-input");
      const close = (val) => {
        back.classList.add("closing");
        document.removeEventListener("keydown", onKey, true);
        setTimeout(() => back.remove(), 120);
        if (prev && prev.focus) prev.focus();
        resolve(val);
      };
      const ok = () => close(field ? field.value.trim() || null : true);
      const onKey = (e) => {
        if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(input !== null ? null : false); }
        if (e.key === "Enter" && (field ? document.activeElement === field : true)) { e.preventDefault(); ok(); }
        if (e.key === "Tab") { // keep focus inside the dialog
          const f = [...back.querySelectorAll("button, input")];
          const i = f.indexOf(document.activeElement);
          e.preventDefault();
          f[(i + (e.shiftKey ? -1 : 1) + f.length) % f.length].focus();
        }
      };
      document.addEventListener("keydown", onKey, true);
      back.addEventListener("mousedown", (e) => { if (e.target === back) close(input !== null ? null : false); });
      back.querySelector('[data-m="cancel"]').onclick = () => close(input !== null ? null : false);
      back.querySelector('[data-m="ok"]').onclick = ok;
      requestAnimationFrame(() => (field ? (field.focus(), field.select()) : back.querySelector(danger ? '[data-m="cancel"]' : '[data-m="ok"]').focus()));
    });
  }

  // ------------------------------------------------------------------ state
  const store = {
    get(k, d) { try { return JSON.parse(localStorage.getItem("sanad." + k)) ?? d; } catch { return d; } },
    set(k, v) { localStorage.setItem("sanad." + k, JSON.stringify(v)); },
  };
  const state = {
    config: null,
    docs: [],
    excluded: new Set(store.get("excluded", [])), // documents the user unticked (new docs are included by default)
    chats: [],
    chatId: store.get("chatId", null),
    messages: [],
    mode: "ask",
    settings: { model: null, topk: 6, temp: 0.2, ...store.get("settings", {}) },
    streaming: null,
    pages: {},
    uploads: [], // in-flight upload placeholders
    tests: store.get("tests", []),
    view: "chat",
    activeDoc: null,
  };

  const readyDocs = () => state.docs.filter((d) => d.status === "ready");
  const selectedIds = () => readyDocs().filter((d) => !state.excluded.has(d.id)).map((d) => d.id);
  const docById = (id) => state.docs.find((d) => d.id === id);
  const saveExcluded = () => store.set("excluded", [...state.excluded]);

  // ------------------------------------------------------------------ documents
  let pollTimer = null;

  async function loadDocs() {
    const { documents } = await api("/api/documents");
    const before = new Map(state.docs.map((d) => [d.id, d.status]));
    state.docs = documents;
    for (const d of documents) {
      const prev = before.get(d.id);
      if (prev && prev !== d.status) {
        if (d.status === "ready") toast(`<b>${esc(d.name)}</b> is ready. ${d.chunk_count} passages indexed.`);
        if (d.status === "error") toast(`<b>${esc(d.name)}</b> could not be added: ${esc(d.error || "")}`, "error", 7000);
      }
    }
    renderDocs();
    renderScope();
    renderStats();
    if (!state.messages.length && state.view === "chat") renderThread();
    if (state.activeDoc && docById(state.activeDoc) && $("#evidence").dataset.kind === "doc") openDoc(state.activeDoc, true);
    const busy = documents.some((d) => d.status === "queued" || d.status === "processing");
    clearTimeout(pollTimer);
    if (busy) pollTimer = setTimeout(loadDocs, 1200);
  }

  function fileIcon(d, ext) {
    const e = (ext || (d && d.ext) || "").toLowerCase();
    const cls = e === ".pdf" ? "ft-pdf" : e === ".docx" ? "ft-doc" : e === ".csv" ? "ft-csv"
      : [".png", ".jpg", ".jpeg", ".webp"].includes(e) ? "ft-img" : [".html", ".htm"].includes(e) ? "ft-web" : "ft-txt";
    const label = d ? docTypeLabel(d) : (e.replace(".", "").toUpperCase() || "DOC");
    return `<span class="file-ic ${cls}" aria-hidden="true">${esc(label.slice(0, 4))}</span>`;
  }

  function docTypeLabel(d) {
    const ext = (d.ext || "").replace(".", "").toUpperCase();
    return ext === "JPEG" ? "JPG" : ext || "DOC";
  }

  function renderDocs() {
    const list = $("#docList");
    const filter = $("#docFilter").value.trim().toLowerCase();
    const items = [];
    for (const u of state.uploads) {
      const ext = u.name.includes(".") && !/^\d+ files$/.test(u.name) ? "." + u.name.split(".").pop() : "";
      items.push(`<li class="doc">${fileIcon(null, ext)}<div class="doc-main"><span class="doc-name">${esc(u.name)}</span>
        <div class="doc-meta">Uploading ${u.progress}%</div><div class="doc-progress"><i style="width:${u.progress}%"></i></div></div><span></span><span></span></li>`);
    }
    const docs = state.docs.filter((d) => !filter || (d.name + " " + (d.title || "") + " " + (d.topics || []).join(" ")).toLowerCase().includes(filter));
    for (const d of docs) {
      const ready = d.status === "ready";
      const busy = d.status === "queued" || d.status === "processing";
      const loc = (d.location_label || "Page").toLowerCase();
      let meta = "";
      if (ready) meta = `<span class="doc-type">${docTypeLabel(d)}</span><span>${d.page_count} ${loc}${d.page_count === 1 ? "" : "s"}</span><span>${fmtBytes(d.size)}</span>${d.doc_language && d.doc_language !== "English" && d.doc_language !== "Unknown" ? `<span>${esc(d.doc_language)}</span>` : ""}${d.ocr_pages ? `<span title="Text read with OCR">OCR</span>` : ""}`;
      else if (busy) meta = `<span class="doc-type">${docTypeLabel(d)}</span><span>${esc(d.stage || "Waiting")}…</span>`;
      else meta = `<span class="doc-type">${docTypeLabel(d)}</span><span>Not added</span>`;
      items.push(`<li class="doc ${d.status}${state.activeDoc === d.id ? " active" : ""}" data-id="${d.id}">
        ${fileIcon(d)}
        <button class="doc-main" data-open="${d.id}" title="${esc(d.title || d.name)}">
          <span class="doc-name"${langAttrs(d.name)}>${esc(d.name)}</span>
          <div class="doc-meta">${meta}</div>
          ${busy ? `<div class="doc-progress"><i style="width:${d.progress || 5}%"></i></div>` : ""}
          ${d.status === "error" ? `<div class="doc-err">${esc(d.error || "Failed")}</div>` : ""}
        </button>
        <span class="doc-menu">
          ${d.status === "error" && !/password|damaged|No readable/.test(d.error || "") ? `<button class="icon-btn" data-retry="${d.id}" title="Try again" aria-label="Try again">${icon.retry}</button>` : ""}
          <button class="icon-btn" data-del="${d.id}" title="Remove document" aria-label="Remove ${esc(d.name)}">${icon.trash}</button>
        </span>
        <input type="checkbox" class="doc-check" ${ready ? "" : "disabled"} ${ready && !state.excluded.has(d.id) ? "checked" : ""} aria-label="Include ${esc(d.name)} in answers" title="${ready ? "Use in answers" : "Not available"}">
      </li>`);
    }
    if (!items.length) items.push(`<li class="doc-empty">${filter ? "No documents match this filter." : "No sources yet. Add a PDF, Word file or text file to begin."}</li>`);
    list.innerHTML = items.join("");
  }

  function renderStats() {
    const r = readyDocs();
    const pages = r.reduce((a, d) => a + (d.page_count || 0), 0);
    const chunks = r.reduce((a, d) => a + (d.chunk_count || 0), 0);
    const words = r.reduce((a, d) => a + (d.word_count || 0), 0);
    $("#stats").textContent = r.length
      ? `${r.length} document${r.length === 1 ? "" : "s"}, ${fmtNum(pages)} page${pages === 1 ? "" : "s"}, ${fmtNum(words)} words in ${fmtNum(chunks)} indexed passage${chunks === 1 ? "" : "s"}`
      : "Your library is empty";
  }

  function uploadFiles(fileList) {
    const files = [...fileList];
    if (!files.length) return;
    const cfg = state.config;
    const allowed = new Set(cfg.extensions);
    const good = [];
    for (const f of files) {
      const ext = "." + f.name.split(".").pop().toLowerCase();
      if (!f.name.includes(".") || !allowed.has(ext)) { toast(`<b>${esc(f.name)}</b>: this file type is not supported.`, "error"); continue; }
      if (f.size > cfg.max_file_mb * 1024 * 1024) { toast(`<b>${esc(f.name)}</b> is larger than ${cfg.max_file_mb} MB.`, "error"); continue; }
      if (f.size === 0) { toast(`<b>${esc(f.name)}</b> is empty.`, "error"); continue; }
      good.push(f);
    }
    for (let i = 0; i < good.length; i += cfg.max_files) sendBatch(good.slice(i, i + cfg.max_files));
  }

  function sendBatch(files) {
    const placeholder = { name: files.length === 1 ? files[0].name : `${files.length} files`, progress: 0 };
    state.uploads.push(placeholder);
    renderDocs();
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f, f.name));
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/documents");
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) { placeholder.progress = Math.round((e.loaded / e.total) * 100); renderDocs(); } };
    xhr.onload = () => {
      state.uploads = state.uploads.filter((u) => u !== placeholder);
      let data = {};
      try { data = JSON.parse(xhr.responseText); } catch {}
      if (xhr.status >= 400) toast(esc(data.error || "Upload failed."), "error");
      for (const r of data.results || []) {
        if (r.status === "rejected") toast(`<b>${esc(r.name)}</b>: ${esc(r.error)}`, "error", 6000);
        else if (r.duplicate) toast(`<b>${esc(r.name)}</b> is already in your library.`);
      }
      loadDocs();
    };
    xhr.onerror = () => {
      state.uploads = state.uploads.filter((u) => u !== placeholder);
      toast("Upload failed. Check that the server is running.", "error");
      renderDocs();
    };
    xhr.send(fd);
  }

  async function deleteDoc(id) {
    const d = docById(id);
    if (!d) return;
    const yes = await dialog({
      title: "Remove this source?",
      message: `<b>${esc(d.name)}</b> will be deleted from your library and will no longer be used in answers. Existing conversations keep their quoted passages.`,
      confirmLabel: "Remove", danger: true,
    });
    if (!yes) return;
    try {
      await api(`/api/documents/${id}`, { method: "DELETE" });
      state.excluded.delete(id); saveExcluded();
      if (state.activeDoc === id) closeEvidence();
      toast(`Removed <b>${esc(d.name)}</b>.`);
      loadDocs();
    } catch (e) { toast(esc(e.message), "error"); }
  }

  // ------------------------------------------------------------------ scope chips (composer)
  function renderScope() {
    const el = $("#scope");
    const ready = readyDocs();
    const sel = selectedIds();
    if (!ready.length) { el.innerHTML = `<span>No documents yet</span>`; return; }
    if (state.mode === "compare") {
      const chips = sel.slice(0, 5).map((id) => `<span class="chip" data-toggle="${id}" title="Click to remove from the comparison">${esc(shortName(docById(id).name))} ✕</span>`).join("");
      el.innerHTML = sel.length < 2
        ? `<button class="text-btn pick-docs" data-pick>Tick 2 to 5 documents in the library to compare</button>${chips}`
        : sel.length > 5 ? `<span style="color:var(--danger)">Compare up to 5 at once (${sel.length} ticked)</span>`
        : `<span>Comparing</span>${chips}`;
      return;
    }
    el.innerHTML = sel.length === ready.length
      ? `<span>Searching all ${ready.length} document${ready.length === 1 ? "" : "s"}</span>`
      : sel.length === 0 ? `<span style="color:var(--danger)">No documents selected</span>`
      : `<span>Searching</span>` + sel.slice(0, 4).map((id) => `<span class="chip" data-toggle="${id}" title="Click to exclude">${esc(shortName(docById(id).name))}</span>`).join("") + (sel.length > 4 ? `<span>+${sel.length - 4}</span>` : "");
  }
  const shortName = (n) => (n.length > 26 ? n.slice(0, 23) + "…" : n);

  // ------------------------------------------------------------------ chats
  async function loadChats() {
    state.chats = (await api("/api/chats")).chats;
    renderChats();
  }

  function renderChats() {
    const visible = state.chats.filter((c) => c.count || c.id === state.chatId && state.messages.length);
    $("#chatList").innerHTML = visible.length
      ? visible.map((c) => `<li class="chat-item ${c.id === state.chatId ? "active" : ""}">
          <button class="chat-open" data-chat="${c.id}"${langAttrs(c.title)} title="${esc(c.title)}">${esc(c.title)}</button>
          <button class="icon-btn" data-rename="${c.id}" aria-label="Rename conversation">${icon.edit}</button>
          <button class="icon-btn" data-delchat="${c.id}" aria-label="Delete conversation">${icon.trash}</button></li>`).join("")
      : `<li class="doc-empty">Your conversations will appear here.</li>`;
    const cur = state.chats.find((c) => c.id === state.chatId);
    $("#chatTitle").textContent = cur && cur.count ? cur.title : "";
  }

  async function openChat(id) {
    if (state.streaming) return;
    try {
      const chat = await api(`/api/chats/${id}`);
      state.chatId = chat.id; store.set("chatId", chat.id);
      state.messages = chat.messages;
      renderChats(); renderThread(true); closeSidebar();
      switchView("chat");
    } catch {
      state.chatId = null; store.set("chatId", null); state.messages = []; renderThread();
    }
  }

  function newChat() {
    if (state.streaming) return;
    state.chatId = null; store.set("chatId", null);
    state.messages = [];
    renderChats(); renderThread(); closeEvidence(); closeSidebar();
    switchView("chat");
    $("#question").focus();
  }

  async function ensureChat() {
    if (state.chatId) return state.chatId;
    const chat = await api("/api/chats", { method: "POST" });
    state.chatId = chat.id; store.set("chatId", chat.id);
    return chat.id;
  }

  // ------------------------------------------------------------------ thread rendering
  function welcomeHTML() {
    const ready = readyDocs();
    const samples = [
      { label: "English", q: "What are the main findings, and what evidence supports them?" },
      { label: "Roman Urdu", q: "Is document ka khulasa 5 points mein batao" },
      { label: "اردو", q: "اس دستاویز کے اہم نکات کیا ہیں؟", ur: true },
    ];
    let suggestions = "";
    if (ready.length) {
      const qs = [];
      const pool = ready.filter((d) => !state.excluded.has(d.id));
      (pool.length ? pool : ready).forEach((d) => (d.suggested_questions || []).slice(0, 2).forEach((q) => qs.push({ q, d })));
      const pick = qs.slice(0, 6);
      if (ready.length >= 2 && pick.length) pick.push({ q: `Compare ${shortName(ready[0].name)} and ${shortName(ready[1].name)}`, d: null, compare: [ready[0].id, ready[1].id] });
      if (pick.length) suggestions = `<div class="suggest-block"><h2>Suggested questions</h2><div class="suggestions">${
        pick.map((p) => `<button class="suggestion" data-q="${esc(p.q)}" ${p.compare ? `data-compare="${p.compare.join(",")}"` : ""}><span${langAttrs(p.q)}>${esc(p.q)}</span><small>${p.d ? esc(p.d.name) : "Comparison"}</small></button>`).join("")
      }</div></div>`;
    }
    const mark = `<svg class="welcome-mark" viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="8" class="bm-bg"/><path d="M10 8h9l4 4v12H10z" class="bm-page"/><rect x="13" y="15" width="7" height="2" rx="1" class="bm-line1"/><rect x="13" y="19" width="5" height="2" rx="1" class="bm-line2"/></svg>`;
    const sel = ready.filter((d) => !state.excluded.has(d.id)).length;
    return `<div class="welcome">
      ${mark}
      <h1>${ready.length ? "What would you like to know?" : "Start by adding your sources"}</h1>
      <p>${ready.length
        ? `Answers come from the ${sel === ready.length ? `${ready.length} source${ready.length === 1 ? "" : "s"}` : `${sel} selected source${sel === 1 ? "" : "s"}`} in your library, with numbered references to the exact page. Ask in English, Urdu or Roman Urdu.`
        : "Upload PDFs, Word files, notes or scanned pages. Sanad reads them and answers your questions with references to the exact page."}</p>
      ${ready.length ? "" : `<button class="upload-card" data-upload>
          <span class="uc-icons">${fileIcon(null, ".pdf")}${fileIcon(null, ".docx")}${fileIcon(null, ".txt")}</span>
          <span class="uc-text"><b>Upload sources</b><span>Click to choose files, or drop them anywhere on this page</span></span>
          <span class="btn primary">Choose files</span>
        </button>`}
      <div class="welcome-langs"><span class="try">Try</span>${samples.map((s) => `<button class="lang-sample" data-q="${esc(s.q)}" ${ready.length ? "" : "disabled"} title="${s.label}"><span${s.ur ? ' lang="ur" dir="rtl"' : ""}>${esc(s.q)}</span></button>`).join("")}</div>
      ${suggestions || (ready.length ? "" : `<div class="welcome-steps">
        <div><b>Add sources</b><span>Add several files at once. Scanned PDFs and photos are read with OCR.</span></div>
        <div><b>Ask or compare</b><span>Ask in any of three languages, or compare two to five documents side by side.</span></div>
        <div><b>Check the source</b><span>Click a reference number to open the exact passage on its page.</span></div>
      </div>`)}
    </div>`;
  }

  function renderThread(scrollEnd = false) {
    const t = $("#thread");
    if (!state.messages.length) { t.innerHTML = welcomeHTML(); return; }
    t.innerHTML = "";
    state.messages.forEach((m, i) => t.appendChild(m.role === "user" ? userEl(m) : aiEl(m, i)));
    if (scrollEnd) t.scrollTop = t.scrollHeight;
  }

  function userEl(m) {
    const el = document.createElement("div");
    el.className = "msg msg-user";
    el.innerHTML = `<div class="bubble ${m.mode === "compare" ? "compare" : ""}"${langAttrs(m.content)}>${esc(m.content)}</div>`;
    return el;
  }

  function answerClass(m) {
    return m.language === "Urdu" || isUrdu(m.content) ? "answer urdu" : "answer";
  }

  function aiEl(m, index) {
    const el = document.createElement("div");
    el.className = "msg msg-ai";
    el.dataset.index = index;
    fillAi(el, m);
    return el;
  }

  function fillAi(el, m) {
    const urdu = m.language === "Urdu" || isUrdu(m.content);
    const sources = m.sources || [];
    const cited = new Set(m.cited || []);
    const conf = m.confidence || "none";
    const confText = { high: "Strong match in documents", medium: "Partial match", low: "Weak match", none: "No document lookup", keyword: "Keyword match (backup search)" }[conf];
    const t = m.timing || {};
    const interp = +el.dataset.index >= 3 && m.mode !== "compare" && m.plan && m.plan.standalone && m.plan.standalone !== (state.messages[(+el.dataset.index) - 1] || {}).content
      ? `<div class="interpreted"${langAttrs(m.plan.standalone)}>Understood as: <b>${esc(m.plan.standalone)}</b></div>` : "";
    const citedSources = sources.filter((s) => cited.has(s.n));
    const otherSources = sources.filter((s) => !cited.has(s.n));
    el.innerHTML = `
      <div class="meta-row">
        ${m.mode === "compare" ? `<span class="chip">Comparison</span>` : `<span class="chip conf-${conf}" title="How closely the best passage matched your question"><span class="dot"></span>${confText}</span>`}
        ${m.language ? `<span class="chip">${esc(m.language)}</span>` : ""}
        ${t.total_s ? `<span class="chip" title="Time to answer">${t.total_s}s</span>` : ""}
        ${m.model ? `<span class="chip ${m.provider === "ollama" ? "backup" : ""}" ${m.provider === "ollama" ? 'title="OpenAI was unavailable, so the backup provider answered"' : ""}>${m.provider === "ollama" ? "Backup: " : ""}${esc(m.model)}</span>` : ""}
      </div>
      ${interp}
      <div class="${urdu ? "answer urdu" : "answer"}"${urdu ? ' lang="ur" dir="rtl"' : ""}>${window.Markdown.render(m.content, { maxCite: sources.length })}</div>
      ${citedSources.length ? `<div class="refs"><div class="refs-title">Sources</div><div class="ref-list">${citedSources.map(refHTML).join("")}</div></div>` : ""}
      ${otherSources.length ? `<details class="more-refs"><summary>${otherSources.length} more passage${otherSources.length === 1 ? "" : "s"} were read but not cited</summary><div class="ref-list">${otherSources.map((s) => refHTML(s, true)).join("")}</div></details>` : ""}
      <div class="actions">
        <button class="act" data-act="copy">${icon.copy}<span>Copy</span></button>
        ${sources.length ? `<button class="act" data-act="verify" title="Check the answer against its sources">${icon.shield}<span>Check answer</span></button>` : ""}
        ${"speechSynthesis" in window ? `<button class="act" data-act="speak">${icon.speak}<span>Listen</span></button>` : ""}
      </div>
      ${m.verify ? verifyHTML(m.verify) : ""}
      ${(m.followups || []).length ? `<div class="followups">${m.followups.map((q) => `<button class="followup" data-q="${esc(q)}"${langAttrs(q)}>${esc(q)}</button>`).join("")}</div>` : ""}`;
  }

  function refHTML(s, uncited = false) {
    const snippet = s.text.replace(/(^|\s)#{1,6}\s/g, " ").replace(/\s+/g, " ").trim().slice(0, 220);
    return `<button class="ref ${uncited ? "uncited" : ""}" data-n="${s.n}">
      <span class="ref-top"><span class="cite" aria-hidden="true">${s.n}</span><span${langAttrs(s.doc_name)}>${esc(s.doc_name)}</span></span>
      <span class="ref-loc">${esc(s.location_label)} ${s.page}</span>
      <span class="ref-snip"${langAttrs(snippet)}>${esc(snippet)}</span></button>`;
  }

  function verifyHTML(v) {
    if (v.error) return `<div class="verify-card"><h4>Answer check</h4><p>${esc(v.error)}</p></div>`;
    const sc = (label, val, hint) => {
      const cls = val >= 0.8 ? "" : val >= 0.5 ? "mid" : "low";
      return `<div class="score" title="${hint}"><small>${label}</small><b>${pct(val)}</b><div class="bar ${cls}"><i style="width:${Math.round(val * 100)}%"></i></div></div>`;
    };
    return `<div class="verify-card"><h4>Answer check</h4>
      <div class="scores">
        ${sc("Grounded in sources", v.faithfulness, "Share of claims supported by the passages")}
        ${sc("Answers the question", v.answer_relevance, "How directly the answer addresses the question")}
        ${sc("Relevant passages", v.context_relevance, "How relevant the retrieved passages are")}
        ${sc("Correct references", v.citation_accuracy, "How often the numbered references support their sentence")}
      </div>
      ${v.verdict ? `<p>${esc(v.verdict)}</p>` : ""}
      ${v.unsupported_claims && v.unsupported_claims.length ? `<ul>${v.unsupported_claims.map((c) => `<li${langAttrs(c)}>Not supported: ${esc(c)}</li>`).join("")}</ul>` : ""}
    </div>`;
  }

  // ------------------------------------------------------------------ asking
  function setStreaming(on) {
    $("#sendBtn").classList.toggle("stop", !!on);
    $("#sendBtn").setAttribute("aria-label", on ? "Stop" : "Send");
    $("#question").disabled = false;
    updateSend();
  }

  function updateSend() {
    const q = $("#question").value.trim();
    const sel = selectedIds();
    let ok = !!state.streaming || (state.mode === "compare" ? sel.length >= 2 && sel.length <= 5 : q && sel.length > 0);
    $("#sendBtn").disabled = !ok;
    const len = $("#question").value.length;
    const max = (state.config && state.config.max_question_chars) || 2000;
    $("#composerHint").innerHTML = `<span>${state.mode === "compare" ? "Optional: name a focus, like “fees and deadlines”, or leave it empty for a general comparison." : "Answers can be wrong. Open the numbered sources to check."}</span>${len > max * 0.8 ? `<span>${len} / ${max}</span>` : ""}`;
  }

  async function send(textOverride, compareIds) {
    if (state.streaming) { state.streaming.abort(); return; }
    const input = $("#question");
    const text = (textOverride ?? input.value).trim();
    const mode = compareIds ? "compare" : state.mode;
    const ids = compareIds || selectedIds();
    if (!readyDocs().length) { toast("Add a document first, then ask a question about it.", "error"); return; }
    if (mode === "ask" && !text) return;
    if (mode === "ask" && !ids.length) { toast("Select at least one document in the library.", "error"); return; }
    if (mode === "compare" && (ids.length < 2 || ids.length > 5)) { toast("Select two to five documents to compare.", "error"); return; }

    let chatId;
    try { chatId = await ensureChat(); } catch (e) { toast(esc(e.message), "error"); return; }
    input.value = ""; autosize();

    const label = mode === "compare"
      ? `Compare ${ids.map((i) => docById(i).name).join(", ")}${text ? " — " + text : ""}`
      : text;
    const userMsg = { role: "user", content: label, mode };
    if (!state.messages.length) $("#thread").innerHTML = "";
    state.messages.push(userMsg);
    $("#thread").appendChild(userEl(userMsg));

    const m = { role: "assistant", content: "", sources: [], cited: [], mode, followups: [] };
    state.messages.push(m);
    const el = document.createElement("div");
    el.className = "msg msg-ai";
    el.dataset.index = state.messages.length - 1;
    el.innerHTML = `<div class="thinking"><span class="dots"><i></i><i></i><i></i></span><span class="think-text">${mode === "compare" ? "Reading each document…" : "Understanding your question…"}</span></div>`;
    $("#thread").appendChild(el);
    scrollToBottom(true);

    const ctrl = new AbortController();
    state.streaming = ctrl;
    setStreaming(true);

    const body = mode === "compare"
      ? { doc_ids: ids, focus: text, chat_id: chatId, model: state.settings.model }
      : { question: text, chat_id: chatId, doc_ids: ids, model: state.settings.model, top_k: +state.settings.topk, temperature: +state.settings.temp };

    let answerEl = null, raf = 0, gotDone = false;
    const paint = () => {
      raf = 0;
      if (!answerEl) {
        el.innerHTML = `<div class="meta-row"><span class="chip">${mode === "compare" ? "Comparing" : "Writing answer"}</span>${m.language ? `<span class="chip">${esc(m.language)}</span>` : ""}</div><div></div>`;
        answerEl = el.lastElementChild;
      }
      const urdu = m.language === "Urdu" || isUrdu(m.content);
      answerEl.className = urdu ? "answer urdu" : "answer";
      answerEl.setAttribute("dir", urdu ? "rtl" : "auto");
      answerEl.innerHTML = window.Markdown.render(m.content, { maxCite: m.sources.length }) + '<span class="caret"></span>';
      // keep the caret inline with the last block
      const last = answerEl.children[answerEl.children.length - 2];
      if (last && /^(P|LI|H\d)$/.test(last.tagName)) last.appendChild(answerEl.lastElementChild);
      else if (last && (last.tagName === "UL" || last.tagName === "OL") && last.lastElementChild) last.lastElementChild.appendChild(answerEl.lastElementChild);
      scrollToBottom();
    };

    try {
      const res = await fetch(mode === "compare" ? "/api/compare" : "/api/ask", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal: ctrl.signal,
      });
      if (!res.ok) {
        let msg = `Request failed (${res.status})`;
        try { msg = (await res.json()).error || msg; } catch {}
        throw new Error(msg);
      }
      const reader = res.body.getReader();
      const dec = new TextDecoder();
      let buf = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let idx;
        while ((idx = buf.indexOf("\n\n")) >= 0) {
          const chunk = buf.slice(0, idx); buf = buf.slice(idx + 2);
          if (!chunk.startsWith("data: ")) continue;
          const ev = JSON.parse(chunk.slice(6));
          if (ev.type === "plan") {
            m.language = ev.plan.language; m.plan = ev.plan;
            const tt = $(".think-text", el);
            if (tt) tt.textContent = ev.plan.intent === "chitchat" ? "Replying…" : `Searching ${ids.length} document${ids.length === 1 ? "" : "s"}…`;
          } else if (ev.type === "sources") {
            m.sources = ev.sources; m.confidence = ev.confidence;
            const tt = $(".think-text", el);
            if (tt && ev.sources.length) tt.textContent = `Reading ${ev.sources.length} passages…`;
          } else if (ev.type === "token") {
            m.content += ev.text;
            if (!raf) raf = requestAnimationFrame(paint);
          } else if (ev.type === "done") {
            gotDone = true;
            Object.assign(m, { content: ev.answer, cited: ev.cited, language: ev.language, timing: ev.timing, model: ev.model, provider: ev.provider });
            cancelAnimationFrame(raf); raf = 0;
            fillAi(el, m);
            const tail = document.createElement("div");
            tail.className = "thinking followup-wait";
            tail.innerHTML = `<span class="dots"><i></i><i></i><i></i></span><span>Suggesting next questions…</span>`;
            if (mode === "ask") el.appendChild(tail);
          } else if (ev.type === "followups") {
            m.followups = ev.questions;
            fillAi(el, m);
          } else if (ev.type === "error") {
            throw new Error(ev.message);
          }
        }
      }
      if (!gotDone) throw new Error("The answer was interrupted. Try again.");
    } catch (e) {
      cancelAnimationFrame(raf);
      if (e.name === "AbortError") {
        if (m.content) { m.content += "\n\n_(stopped)_"; fillAi(el, m); }
        else {
          el.previousElementSibling?.remove(); el.remove();
          state.messages.splice(-2, 2);
          input.value = text; autosize();
          if (!state.messages.length) renderThread();
        }
        toast("Stopped. Partial answers are not saved to the conversation.");
      } else {
        state.messages.pop();
        el.innerHTML = `<div class="error-card"><span>${esc(e.message)}</span><button class="btn" data-retry-q="${esc(text)}" ${mode === "compare" ? `data-retry-compare="${ids.join(",")}"` : ""}>Try again</button></div>`;
      }
    } finally {
      $$(".followup-wait", el).forEach((x) => x.remove());
      state.streaming = null;
      setStreaming(false);
      loadChats();
      checkProviders();
    }
  }

  function scrollToBottom(force) {
    const t = $("#thread");
    const near = t.scrollHeight - t.scrollTop - t.clientHeight < 220;
    if (force || near) t.scrollTop = t.scrollHeight;
  }

  // ------------------------------------------------------------------ evidence panel
  // Join PDF hard line-breaks that fall mid-sentence so the page reads as paragraphs.
  const reflow = (t) => t.replace(/([^\n.!?:;۔؟|])\n(?=[^\n#|\-•*\d])/g, "$1 ");

  async function getPages(docId) {
    if (!state.pages[docId]) {
      const { pages } = await api(`/api/documents/${docId}/pages`);
      state.pages[docId] = pages.map((p) => ({ ...p, text: reflow(p.text).replace(/^#{1,6}\s+/gm, "") }));
    }
    return state.pages[docId];
  }

  function highlight(pageText, chunk) {
    const words = chunk.split(/\s+/).filter((w) => w && !/^#+$/.test(w)).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
    const tryMatch = (ws) => { try { return new RegExp(ws.join("\\s+")).exec(pageText); } catch { return null; } };
    let m = words.length ? tryMatch(words) : null;
    if (!m && words.length > 24) {
      const a = tryMatch(words.slice(0, 16)), b = tryMatch(words.slice(-16));
      if (a && b && b.index + b[0].length > a.index) m = { index: a.index, 0: pageText.slice(a.index, b.index + b[0].length) };
      else m = a || b;
    }
    if (!m) return { html: esc(pageText), found: false };
    const end = m.index + m[0].length;
    return { html: esc(pageText.slice(0, m.index)) + `<mark id="hl">${esc(pageText.slice(m.index, end))}</mark>` + esc(pageText.slice(end)), found: true };
  }

  function openEvidence() {
    $("#evidence").hidden = false;
    if (matchMedia("(max-width: 1180px)").matches) $("#scrim").hidden = false;
  }
  function closeEvidence() {
    $("#evidence").hidden = true;
    $("#scrim").hidden = !$("#sidebar").classList.contains("open");
    $$(".cite.on, .ref.on").forEach((x) => x.classList.remove("on"));
    state.activeDoc = null;
    renderDocs();
  }

  async function openSource(msgIndex, n) {
    const m = state.messages[msgIndex];
    if (!m || !m.sources) return;
    const s = m.sources.find((x) => x.n === n);
    if (!s) return;
    const ev = $("#evidence");
    ev.dataset.kind = "source";
    state.activeDoc = null;
    openEvidence();
    $$(".cite.on, .ref.on").forEach((x) => x.classList.remove("on"));
    $$(`.msg-ai[data-index="${msgIndex}"] [data-n="${n}"]`).forEach((x) => x.classList.add("on"));

    $("#evKicker").textContent = `Reference ${n}, ${s.location_label} ${s.page}`;
    $("#evTitle").innerHTML = `<span${langAttrs(s.doc_name)}>${esc(s.doc_name)}</span>`;
    const tabs = [...new Set([...(m.cited || []), n])].sort((a, b) => a - b);
    $("#evTabs").innerHTML = m.sources.length > 1
      ? m.sources.filter((x) => tabs.includes(x.n)).map((x) => `<button class="ev-tab ${x.n === n ? "active" : ""}" data-evn="${x.n}" data-msg="${msgIndex}">[${x.n}] ${esc(shortName(x.doc_name))}, ${x.location_label === "Page" ? "p." : "§"}${x.page}</button>`).join("")
      : "";

    const body = $("#evBody");
    body.innerHTML = `<div class="thinking"><span class="dots"><i></i><i></i><i></i></span>Opening ${esc(s.location_label.toLowerCase())}…</div>`;
    const doc = docById(s.doc_id);
    let pages = [];
    try { pages = doc ? await getPages(s.doc_id) : []; } catch {}
    const page = pages.find((p) => p.number === s.page);
    const isPdf = doc && doc.ext === ".pdf";
    const actions = `<div class="ev-actions">
        ${doc ? `<button class="btn" data-opendoc="${doc.id}">${icon.info} About this document</button>` : ""}
        ${isPdf ? `<button class="btn" data-pdf="${doc.id}" data-page="${s.page}">Show original page</button>` : ""}
        ${doc ? `<a class="btn ghost" href="/api/documents/${doc.id}/file${isPdf ? "#page=" + s.page : ""}" target="_blank" rel="noopener">${icon.ext} Open file</a>` : ""}
      </div>`;
    if (!doc) {
      body.innerHTML = `<div class="ev-note">This document has been removed from the library. The passage that was used:</div><div class="page-text"${langAttrs(s.text)}><mark>${esc(s.text)}</mark></div>`;
      return;
    }
    if (!page) {
      body.innerHTML = actions + `<div class="page-text"${langAttrs(s.text)}><mark>${esc(s.text)}</mark></div>`;
      return;
    }
    const { html, found } = highlight(page.text, s.text);
    body.innerHTML = actions
      + `<div class="ev-note">${found ? "The highlighted passage is what the answer used." : "The passage used is shown below."}${page.ocr ? " This page was read with OCR, so small transcription errors are possible." : ""}</div>`
      + (found ? "" : `<div class="page-text"${langAttrs(s.text)}><mark>${esc(s.text)}</mark></div><div class="page-sep">Full ${esc(s.location_label.toLowerCase())} ${s.page}</div>`)
      + `<div class="page-text"${langAttrs(page.text)}>${html}</div>`;
    const hl = $("#hl", body);
    if (hl) requestAnimationFrame(() => hl.scrollIntoView({ block: "center", behavior: "smooth" }));
    else body.scrollTop = 0;
  }

  async function openDoc(id, silent) {
    const d = docById(id);
    if (!d) return;
    const ev = $("#evidence");
    ev.dataset.kind = "doc";
    state.activeDoc = id;
    renderDocs();
    openEvidence();
    if (!silent) closeSidebar();
    $("#evKicker").textContent = d.status === "ready" ? (d.doc_type ? d.doc_type[0].toUpperCase() + d.doc_type.slice(1) : "Document") : "Document";
    $("#evTitle").innerHTML = `<span${langAttrs(d.title || d.name)}>${esc(d.title || d.name)}</span>`;
    $("#evTabs").innerHTML = "";
    const body = $("#evBody");
    if (d.status !== "ready") {
      body.innerHTML = `<div class="doc-detail"><p class="muted">${esc(d.name)}</p>${d.status === "error"
        ? `<div class="error-card" style="margin-top:14px"><span>${esc(d.error)}</span></div>`
        : `<div class="thinking"><span class="dots"><i></i><i></i><i></i></span>${esc(d.stage || "Waiting")}…</div>`}
        <div class="ev-actions" style="margin-top:16px"><button class="btn danger" data-del="${d.id}">${icon.trash} Remove</button></div></div>`;
      return;
    }
    const loc = (d.location_label || "Page").toLowerCase();
    body.innerHTML = `<div class="doc-detail">
      <p class="muted" style="font-family:var(--font-ui);font-size:13px;margin-bottom:12px"${langAttrs(d.name)}>${esc(d.name)}</p>
      <div class="facts">
        <div><small>${d.location_label || "Page"}s</small><b>${fmtNum(d.page_count)}</b></div>
        <div><small>Words</small><b>${fmtNum(d.word_count)}</b></div>
        <div><small>Passages</small><b>${fmtNum(d.chunk_count)}</b></div>
        <div><small>Language</small><b style="font-size:14px">${esc(d.doc_language || "–")}</b></div>
        <div><small>Size</small><b style="font-size:14px">${fmtBytes(d.size)}</b></div>
        <div><small>Read with OCR</small><b style="font-size:14px">${d.ocr_pages ? d.ocr_pages + " " + loc + (d.ocr_pages === 1 ? "" : "s") : "No"}</b></div>
      </div>
      ${d.summary ? `<h3>Summary</h3><p>${esc(d.summary)}</p>` : ""}
      ${(d.key_points || []).length ? `<h3>Key points</h3><ul>${d.key_points.map((k) => `<li${langAttrs(k)}>${esc(k)}</li>`).join("")}</ul>` : ""}
      ${(d.topics || []).length ? `<h3>Topics</h3><div class="tags">${d.topics.map((t) => `<span class="chip"${langAttrs(t)}>${esc(t)}</span>`).join("")}</div>` : ""}
      ${(d.suggested_questions || []).length ? `<h3>Ask this document</h3><div class="qlist">${d.suggested_questions.map((q) => `<button data-askdoc="${d.id}" data-q="${esc(q)}"${langAttrs(q)}>${esc(q)}</button>`).join("")}</div>` : ""}
      ${(d.warnings || []).length ? `<div class="warn-box">${d.warnings.map(esc).join("<br>")}</div>` : ""}
      <h3>Actions</h3>
      <div class="ev-actions">
        <button class="btn" data-viewtext="${d.id}">Read extracted text</button>
        <a class="btn" href="/api/documents/${d.id}/file" target="_blank" rel="noopener">${icon.ext} Open file</a>
        <button class="btn danger" data-del="${d.id}">${icon.trash} Remove</button>
      </div>
    </div>`;
    if (!silent) body.scrollTop = 0;
  }

  async function viewText(id) {
    const d = docById(id);
    const body = $("#evBody");
    body.innerHTML = `<div class="thinking"><span class="dots"><i></i><i></i><i></i></span>Loading text…</div>`;
    try {
      const pages = await getPages(id);
      body.innerHTML = `<div class="ev-actions"><button class="btn" data-opendoc="${id}">Back to summary</button></div>` +
        pages.map((p) => `<div class="page-sep">${esc(d.location_label || "Page")} ${p.number}${p.ocr ? " (OCR)" : ""}</div><div class="page-text"${langAttrs(p.text)}>${esc(p.text) || '<span class="muted">No text on this page.</span>'}</div>`).join("");
      body.scrollTop = 0;
    } catch (e) { body.innerHTML = `<div class="error-card">${esc(e.message)}</div>`; }
  }

  function showPdf(id, page) {
    const body = $("#evBody");
    const back = body.innerHTML;
    body.innerHTML = `<div class="ev-actions"><button class="btn" id="pdfBack">Back to passage</button></div><iframe class="pdf-frame" title="Original PDF page" src="/api/documents/${id}/file#page=${page}&view=FitH"></iframe>`;
    $("#pdfBack").onclick = () => { body.innerHTML = back; const hl = $("#hl", body); if (hl) hl.scrollIntoView({ block: "center" }); };
  }

  // ------------------------------------------------------------------ message actions
  async function messageAction(act, index, btn) {
    const m = state.messages[index];
    if (!m) return;
    if (act === "copy") {
      const cited = new Set(m.cited || []);
      const refs = (m.sources || []).filter((s) => cited.has(s.n)).map((s) => `[${s.n}] ${s.doc_name}, ${s.location_label} ${s.page}`);
      const text = m.content + (refs.length ? "\n\nReferences:\n" + refs.join("\n") : "");
      try { await navigator.clipboard.writeText(text); }
      catch { const ta = document.createElement("textarea"); ta.value = text; document.body.appendChild(ta); ta.select(); document.execCommand("copy"); ta.remove(); }
      btn.innerHTML = `${icon.check}<span>Copied</span>`;
      setTimeout(() => (btn.innerHTML = `${icon.copy}<span>Copy</span>`), 1600);
    } else if (act === "verify") {
      const q = (state.messages[index - 1] || {}).content || "";
      btn.classList.add("busy"); btn.querySelector("span").textContent = "Checking…";
      try { m.verify = await api("/api/verify", { method: "POST", body: { question: q, answer: m.content, sources: m.sources } }); }
      catch (e) { m.verify = { error: e.message }; }
      fillAi(btn.closest(".msg-ai"), m);
    } else if (act === "speak") {
      if (speechSynthesis.speaking) { speechSynthesis.cancel(); return; }
      const plain = m.content.replace(/\[\d+(?:,\s*\d+)*\]/g, "").replace(/[#*_`|>-]/g, " ");
      const u = new SpeechSynthesisUtterance(plain);
      u.lang = m.language === "Urdu" ? "ur-PK" : m.language === "Roman Urdu" ? "en-IN" : "en-US";
      const voice = speechSynthesis.getVoices().find((v) => v.lang.toLowerCase().startsWith(u.lang.slice(0, 2).toLowerCase()));
      if (voice) u.voice = voice;
      else if (m.language === "Urdu") toast("Your browser has no Urdu voice installed, so playback may not work.");
      speechSynthesis.speak(u);
    }
  }

  // ------------------------------------------------------------------ evaluation view
  function renderTests() {
    store.set("tests", state.tests);
    $("#testList").innerHTML = state.tests.length
      ? state.tests.map((t, i) => `<div class="test"><div><div class="test-q"${langAttrs(t.question)}>${esc(t.question)}</div>
          ${t.reference ? `<div class="test-r"${langAttrs(t.reference)}>Expected: ${esc(t.reference)}</div>` : ""}
          <div class="doc-meta" style="margin-top:4px">${t.language ? `<span class="chip">${esc(t.language)}</span>` : ""}${t.doc_name ? `<span class="chip">${esc(shortName(t.doc_name))}, ${t.page}</span>` : `<span class="chip">Your question</span>`}</div></div>
          <button class="icon-btn" data-deltest="${i}" aria-label="Remove question">${icon.trash}</button></div>`).join("")
      : `<p class="muted" style="margin:0">No test questions yet. Generate some from your documents or add your own.</p>`;
    $("#runEval").disabled = !state.tests.length;
  }

  async function generateTests() {
    const btn = $("#genTests");
    const langs = $$(".langs input:checked").map((x) => x.value);
    const ids = selectedIds();
    if (!ids.length) { toast("Select at least one document in the library.", "error"); return; }
    btn.disabled = true; btn.textContent = "Writing questions…";
    try {
      const { testset } = await api("/api/eval/generate", { method: "POST", body: { doc_ids: ids, n: +$("#evalN").value || 6, languages: langs.length ? langs : ["English"] } });
      state.tests = testset;
      renderTests();
      if (!testset.length) toast("No passages were long enough to write questions from.", "error");
    } catch (e) { toast(esc(e.message), "error"); }
    btn.disabled = false; btn.textContent = "Generate from selected documents";
  }

  let evalTimer = null;
  async function runEval() {
    $("#runEval").disabled = true;
    try {
      const run = await api("/api/eval/run", { method: "POST", body: { doc_ids: selectedIds(), testset: state.tests, model: state.settings.model, top_k: +state.settings.topk } });
      pollEval(run.id);
    } catch (e) { toast(esc(e.message), "error"); $("#runEval").disabled = false; }
  }

  async function pollEval(id) {
    clearTimeout(evalTimer);
    let run;
    try { run = await api(`/api/eval/runs/${id}`); } catch (e) { toast(esc(e.message), "error"); return; }
    const p = run.progress || { done: 0, total: 1 };
    $("#evalProgress").innerHTML = run.status === "running"
      ? `<div class="progress"><small>Answering and scoring question ${Math.min(p.done + 1, p.total)} of ${p.total}…</small><div class="bar"><i style="width:${(p.done / p.total) * 100}%"></i></div></div>`
      : run.status === "error" ? `<div class="error-card" style="margin-top:12px">${esc(run.error)}</div>` : "";
    renderEvalResults(run);
    if (run.status === "running") evalTimer = setTimeout(() => pollEval(id), 1500);
    else { $("#runEval").disabled = !state.tests.length; loadRunHistory(); }
  }

  function renderEvalResults(run) {
    const s = run.summary;
    const rows = run.results || [];
    if (!rows.length) { $("#evalResults").innerHTML = ""; return; }
    const metric = (v, label, hint, raw) => `<div class="metric"><b>${raw ?? pct(v)}</b><span>${label}</span><small>${hint}</small></div>`;
    $("#evalResults").innerHTML = (s ? `<div class="metrics">
        ${metric(s.hit_rate, "Found the right passage", `Hit rate at ${run.top_k} passages`)}
        ${metric(s.mrr, "Ranking quality", "Mean reciprocal rank", s.mrr == null ? "–" : s.mrr.toFixed(2))}
        ${metric(s.faithfulness, "Grounded", "Claims supported by sources")}
        ${metric(s.correctness, "Correct", "Matches the expected answer")}
        ${metric(s.answer_relevance, "On topic", "Answers the question asked")}
        ${metric(null, "Average time", "Per answer", (s.avg_latency_s ?? 0).toFixed(1) + "s")}
      </div>` : `<div style="height:20px"></div>`) +
      `<table class="results-table"><thead><tr><th>Question</th><th>Passage found</th><th>Grounded</th><th>Correct</th><th>Time</th></tr></thead><tbody>${
        rows.map((r, i) => `<tr class="row" data-row="${i}"><td${langAttrs(r.question)}>${esc(r.question)}<div class="doc-meta">${esc(r.language || "")}${r.detected_language && r.detected_language !== r.language ? ` · detected ${esc(r.detected_language)}` : ""}</div></td>
          <td>${r.hit == null ? "–" : r.hit ? `<span class="pill yes">Yes, #${r.rank}</span>` : `<span class="pill no">No</span>`}</td>
          <td class="num">${pct(r.faithfulness)}</td><td class="num">${pct(r.correctness)}</td><td class="num">${r.latency_s}s</td></tr>
          <tr class="detail" data-detail="${i}" hidden><td colspan="5"><div class="answer" style="font-size:15px"${langAttrs(r.answer)}>${window.Markdown.render(r.answer || "", {})}</div>
          ${r.reference ? `<p><b>Expected:</b> ${esc(r.reference)}</p>` : ""}<p class="muted">${esc(r.verdict || "")}</p></td></tr>`).join("")
      }</tbody></table>`;
  }

  async function loadRunHistory() {
    try {
      const { runs } = await api("/api/eval/runs");
      $("#runHistory").innerHTML = runs.length ? runs.slice(0, 8).map((r) => `<li><button data-run="${r.id}"><span>${new Date((r.started_at || 0) * 1000).toLocaleString()}<br><small class="muted">${esc(r.model || "")}, ${r.progress ? r.progress.total : "?"} questions</small></span><span>${r.summary ? pct(r.summary.faithfulness) + " grounded" : esc(r.status)}</span></button></li>`).join("")
        : `<li class="muted" style="font-size:13px">No runs yet.</li>`;
    } catch {}
  }

  // ------------------------------------------------------------------ view & layout
  function switchView(v) {
    state.view = v;
    $$(".tab").forEach((t) => { const on = t.dataset.view === v; t.classList.toggle("active", on); t.setAttribute("aria-selected", on); });
    $("#viewChat").hidden = v !== "chat";
    $("#viewEval").hidden = v !== "eval";
    if (v === "eval") { renderTests(); loadRunHistory(); }
  }

  function setMode(mode) {
    state.mode = mode;
    $$(".mode").forEach((b) => { const on = b.dataset.mode === mode; b.classList.toggle("active", on); b.setAttribute("aria-checked", on); });
    $("#question").placeholder = mode === "compare"
      ? "What should the comparison focus on? (optional)"
      : "Ask about your sources in English, اردو or Roman Urdu";
    renderScope(); updateSend();
    $("#question").focus();
  }

  function autosize() {
    const q = $("#question");
    q.style.height = "auto";
    q.style.height = Math.min(q.scrollHeight, 200) + "px";
    q.classList.toggle("urdu", isUrdu(q.value));
    updateSend();
  }

  function openSidebar() { $("#sidebar").classList.add("open"); $("#scrim").hidden = false; }
  function closeSidebar() {
    $("#sidebar").classList.remove("open");
    if ($("#evidence").hidden || !matchMedia("(max-width: 1180px)").matches) $("#scrim").hidden = true;
  }

  // ------------------------------------------------------------------ events
  function bind() {
    // upload
    $("#fileInput").addEventListener("change", (e) => { uploadFiles(e.target.files); e.target.value = ""; });
    $("#dropzone").addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("#fileInput").click(); } });
    let dragDepth = 0;
    window.addEventListener("dragenter", (e) => { if ([...(e.dataTransfer?.types || [])].includes("Files")) { dragDepth++; $("#dropOverlay").hidden = false; } });
    window.addEventListener("dragleave", () => { dragDepth = Math.max(0, dragDepth - 1); if (!dragDepth) $("#dropOverlay").hidden = true; });
    window.addEventListener("dragover", (e) => e.preventDefault());
    window.addEventListener("drop", (e) => { e.preventDefault(); dragDepth = 0; $("#dropOverlay").hidden = true; if (e.dataTransfer?.files?.length) uploadFiles(e.dataTransfer.files); });

    // library
    $("#docList").addEventListener("change", (e) => {
      const li = e.target.closest(".doc");
      if (!e.target.classList.contains("doc-check") || !li) return;
      if (e.target.checked) state.excluded.delete(li.dataset.id); else state.excluded.add(li.dataset.id);
      saveExcluded(); renderScope(); updateSend();
      if (!state.messages.length) renderThread();
    });
    $("#docList").addEventListener("click", (e) => {
      const del = e.target.closest("[data-del]"); if (del) return deleteDoc(del.dataset.del);
      const retry = e.target.closest("[data-retry]");
      if (retry) return api(`/api/documents/${retry.dataset.retry}/retry`, { method: "POST" }).then(loadDocs).catch((x) => toast(esc(x.message), "error"));
      const open = e.target.closest("[data-open]"); if (open) openDoc(open.dataset.open);
    });
    $("#docFilter").addEventListener("input", renderDocs);
    $("#selectAll").onclick = () => { state.excluded.clear(); saveExcluded(); renderDocs(); renderScope(); updateSend(); };
    $("#selectNone").onclick = () => { readyDocs().forEach((d) => state.excluded.add(d.id)); saveExcluded(); renderDocs(); renderScope(); updateSend(); };
    $("#scope").addEventListener("click", (e) => {
      if (e.target.closest("[data-pick]")) {
        if (matchMedia("(max-width: 860px)").matches) openSidebar();
        else { $("#docList").classList.add("flash"); setTimeout(() => $("#docList").classList.remove("flash"), 900); }
        return;
      }
      const c = e.target.closest("[data-toggle]"); if (!c) return;
      const id = c.dataset.toggle;
      if (state.excluded.has(id)) state.excluded.delete(id); else state.excluded.add(id);
      saveExcluded(); renderDocs(); renderScope(); updateSend();
    });

    // chats
    $("#newChatSide").onclick = newChat;
    $("#chatList").addEventListener("click", async (e) => {
      const open = e.target.closest("[data-chat]"); if (open) return openChat(open.dataset.chat);
      const ren = e.target.closest("[data-rename]");
      if (ren) {
        const c = state.chats.find((x) => x.id === ren.dataset.rename);
        const title = await dialog({ title: "Rename conversation", input: c ? c.title : "", confirmLabel: "Rename" });
        if (title && title.trim()) { await api(`/api/chats/${ren.dataset.rename}`, { method: "PATCH", body: { title } }).catch((x) => toast(esc(x.message), "error")); loadChats(); }
        return;
      }
      const del = e.target.closest("[data-delchat]");
      if (del && await dialog({ title: "Delete this conversation?", message: "Its questions and answers will be deleted permanently. Your sources are not affected.", confirmLabel: "Delete", danger: true })) {
        await api(`/api/chats/${del.dataset.delchat}`, { method: "DELETE" }).catch(() => {});
        if (del.dataset.delchat === state.chatId) newChat();
        loadChats();
      }
    });

    // composer
    const q = $("#question");
    q.addEventListener("input", autosize);
    q.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); if (!$("#sendBtn").disabled) send(); }
    });
    $("#sendBtn").onclick = () => send();
    $$(".mode").forEach((b) => (b.onclick = () => setMode(b.dataset.mode)));

    // thread interactions (delegated)
    $("#thread").addEventListener("click", (e) => {
      if (e.target.closest("[data-upload]")) return $("#fileInput").click();
      const cite = e.target.closest(".cite, .ref");
      const msg = e.target.closest(".msg-ai");
      if (cite && msg) return openSource(+msg.dataset.index, +cite.dataset.n);
      const act = e.target.closest("[data-act]");
      if (act && msg) return messageAction(act.dataset.act, +msg.dataset.index, act);
      const sug = e.target.closest("[data-q]");
      if (sug) {
        if (sug.dataset.compare) { const ids = sug.dataset.compare.split(","); return send("", ids); }
        if (state.mode !== "ask") setMode("ask");
        return send(sug.dataset.q);
      }
      const retry = e.target.closest("[data-retry-q]");
      if (retry) {
        retry.closest(".msg-ai").previousElementSibling?.remove();
        retry.closest(".msg-ai").remove();
        state.messages.pop();
        return retry.dataset.retryCompare ? send(retry.dataset.retryQ, retry.dataset.retryCompare.split(",")) : send(retry.dataset.retryQ);
      }
    });

    // evidence panel
    $("#closeEvidence").onclick = closeEvidence;
    $("#evTabs").addEventListener("click", (e) => { const t = e.target.closest("[data-evn]"); if (t) openSource(+t.dataset.msg, +t.dataset.evn); });
    $("#evBody").addEventListener("click", (e) => {
      const od = e.target.closest("[data-opendoc]"); if (od) return openDoc(od.dataset.opendoc);
      const pdf = e.target.closest("[data-pdf]"); if (pdf) return showPdf(pdf.dataset.pdf, pdf.dataset.page);
      const vt = e.target.closest("[data-viewtext]"); if (vt) return viewText(vt.dataset.viewtext);
      const del = e.target.closest("[data-del]"); if (del) return deleteDoc(del.dataset.del);
      const ask = e.target.closest("[data-askdoc]");
      if (ask) {
        state.excluded = new Set(readyDocs().map((d) => d.id).filter((id) => id !== ask.dataset.askdoc));
        saveExcluded(); renderDocs(); renderScope();
        switchView("chat"); setMode("ask"); closeEvidence();
        send(ask.dataset.q);
      }
    });

    // top bar
    $$(".tab").forEach((t) => (t.onclick = () => switchView(t.dataset.view)));
    $("#themeBtn").onclick = () => {
      const t = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
      document.documentElement.dataset.theme = t; localStorage.setItem("sanad.theme", t);
    };
    $("#exportBtn").onclick = () => {
      if (!state.chatId || !state.messages.length) return toast("Ask a question first. There is nothing to export yet.");
      window.location.href = `/api/chats/${state.chatId}/export`;
    };
    $("#printBtn").onclick = () => {
      if (!state.messages.length) return toast("Ask a question first. There is nothing to print yet.");
      window.print();
    };
    const pop = $("#settingsPop");
    $("#settingsBtn").onclick = (e) => { e.stopPropagation(); pop.hidden = !pop.hidden; $("#settingsBtn").setAttribute("aria-expanded", !pop.hidden); };
    document.addEventListener("click", (e) => { if (!pop.hidden && !pop.contains(e.target)) { pop.hidden = true; $("#settingsBtn").setAttribute("aria-expanded", "false"); } });
    $("#modelSelect").onchange = (e) => { state.settings.model = e.target.value; store.set("settings", state.settings); };
    $("#topk").oninput = (e) => { state.settings.topk = +e.target.value; $("#topkOut").textContent = e.target.value; store.set("settings", state.settings); };
    $("#temp").oninput = (e) => { state.settings.temp = +e.target.value; $("#tempOut").textContent = e.target.value; store.set("settings", state.settings); };

    // evaluation
    $("#genTests").onclick = generateTests;
    $("#runEval").onclick = runEval;
    $("#addTest").onclick = () => {
      const question = $("#customQ").value.trim();
      if (!question) return $("#customQ").focus();
      state.tests.push({ question, reference: $("#customRef").value.trim(), language: isUrdu(question) ? "Urdu" : "" });
      $("#customQ").value = ""; $("#customRef").value = "";
      renderTests();
    };
    $("#customQ").addEventListener("keydown", (e) => { if (e.key === "Enter") $("#addTest").click(); });
    $("#testList").addEventListener("click", (e) => { const d = e.target.closest("[data-deltest]"); if (d) { state.tests.splice(+d.dataset.deltest, 1); renderTests(); } });
    $("#runHistory").addEventListener("click", (e) => { const r = e.target.closest("[data-run]"); if (r) pollEval(r.dataset.run); });
    $("#evalResults").addEventListener("click", (e) => { const r = e.target.closest("[data-row]"); if (r) { const d = $(`[data-detail="${r.dataset.row}"]`); d.hidden = !d.hidden; } });

    // pick up changes made elsewhere (another tab, the API) when the user comes back to this tab
    document.addEventListener("visibilitychange", () => { if (!document.hidden) { loadDocs().catch(() => {}); loadChats().catch(() => {}); checkProviders(); } });
    window.addEventListener("focus", () => loadDocs().catch(() => {}));

    // mobile + keyboard
    $("#openSidebar").onclick = openSidebar;
    $("#closeSidebar").onclick = closeSidebar;
    $("#scrim").onclick = () => { closeSidebar(); closeEvidence(); };
    document.addEventListener("keydown", (e) => {
      if (document.querySelector(".modal-backdrop")) return;
      if (e.key === "Escape") { if (!$("#settingsPop").hidden) $("#settingsPop").hidden = true; else if (!$("#evidence").hidden) closeEvidence(); else closeSidebar(); }
      if (e.key === "/" && document.activeElement.tagName !== "TEXTAREA" && document.activeElement.tagName !== "INPUT") { e.preventDefault(); switchView("chat"); $("#question").focus(); }
    });
  }

  // ------------------------------------------------------------------ provider status (OpenAI / Ollama backup)
  let providerTimer = null;
  async function checkProviders() {
    clearTimeout(providerTimer);
    try {
      const { providers: p } = await api("/api/health");
      const el = $("#providerStatus");
      if (!p || p.active === "openai") { el.hidden = true; }
      else if (p.active === "ollama") {
        el.hidden = false; el.className = "provider-status backup";
        el.textContent = "Backup AI in use";
        el.title = `OpenAI is unavailable (${p.openai.reason || "not configured"}). Answers come from ${p.backup_model} via Ollama, and search uses keywords only. Sanad retries OpenAI automatically${p.openai.retry_in_s ? ` in about ${Math.ceil(p.openai.retry_in_s / 60)} min` : ""}.`;
      } else {
        el.hidden = false; el.className = "provider-status down";
        el.textContent = "AI unavailable";
        el.title = [p.openai.reason && `OpenAI: ${p.openai.reason}`, p.ollama.reason && `Ollama: ${p.ollama.reason}`].filter(Boolean).join(" ") || "No AI provider is configured.";
      }
    } catch {}
    providerTimer = setTimeout(checkProviders, 30000);
  }

  // ------------------------------------------------------------------ boot
  async function init() {
    bind();
    try {
      state.config = await api("/api/config");
    } catch (e) {
      $("#thread").innerHTML = `<div class="welcome"><div class="error-card">${esc(e.message)}</div></div>`;
      return;
    }
    const cfg = state.config;
    if (!cfg.models.some((m) => m.id === state.settings.model)) state.settings.model = cfg.default_model;
    $("#modelSelect").innerHTML = cfg.models.map((m) => `<option value="${m.id}" ${m.id === state.settings.model ? "selected" : ""}>${esc(m.label)} — ${esc(m.note)}</option>`).join("");
    $("#topk").value = state.settings.topk; $("#topkOut").textContent = state.settings.topk;
    $("#temp").value = state.settings.temp; $("#tempOut").textContent = state.settings.temp;
    $("#aboutLine").innerHTML = `Embeddings: ${esc(cfg.embedding_model)}. Passages of about ${cfg.chunk_tokens} tokens with ${cfg.chunk_overlap} overlap, found by combined meaning and keyword search.<br>Built by Abdullah Imran and Mubeen Tariq.`;

    await Promise.all([loadDocs(), loadChats(), checkProviders()]);
    if (state.chatId && state.chats.some((c) => c.id === state.chatId)) await openChat(state.chatId);
    else { state.chatId = null; renderThread(); }
    setMode("ask");
  }

  init();
})();
