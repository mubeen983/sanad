/* Small, safe Markdown renderer for model answers.
 * Escapes all HTML first, then supports: headings, paragraphs, bold/italic, inline code, code blocks,
 * ordered/unordered lists (one nesting level), tables, blockquotes, horizontal rules, http(s) links
 * and citation markers like [1] or [2, 3] which become clickable chips.
 */
(function () {
  const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

  function inline(text, opts) {
    let s = esc(text);
    const codes = [];
    s = s.replace(/`([^`]+)`/g, (_, c) => { codes.push(c); return `\u0000${codes.length - 1}\u0000`; });
    s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>").replace(/__([^_]+)__/g, "<strong>$1</strong>");
    s = s.replace(/(^|[^*\w])\*([^*\n]+)\*(?!\w)/g, "$1<em>$2</em>");
    s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
    // citations: [1] [1, 2] [1][2] — also Urdu comma
    s = s.replace(/\[(\d{1,2}(?:\s*[,،]\s*\d{1,2})*)\]/g, (m, nums) => {
      return nums.split(/[,،]/).map((n) => {
        n = n.trim();
        const valid = !opts.maxCite || (Number(n) >= 1 && Number(n) <= opts.maxCite);
        return valid ? `<button class="cite" data-n="${n}" aria-label="Show source ${n}">${n}</button>` : `[${n}]`;
      }).join("");
    });
    s = s.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${codes[i]}</code>`);
    return s;
  }

  function isTableSep(line) { return /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(line); }
  function cells(line) {
    let l = line.trim();
    if (l.startsWith("|")) l = l.slice(1);
    if (l.endsWith("|")) l = l.slice(0, -1);
    return l.split("|").map((c) => c.trim());
  }

  function render(md, opts = {}) {
    const lines = (md || "").replace(/\r/g, "").split("\n");
    const out = [];
    let i = 0;
    const dir = ' dir="auto"';

    while (i < lines.length) {
      const line = lines[i];

      if (/^\s*```/.test(line)) {
        const buf = [];
        i++;
        while (i < lines.length && !/^\s*```/.test(lines[i])) buf.push(lines[i++]);
        i++;
        out.push(`<pre><code>${esc(buf.join("\n"))}</code></pre>`);
        continue;
      }
      if (/^\s*$/.test(line)) { i++; continue; }

      const h = line.match(/^\s*(#{1,6})\s+(.*)$/);
      if (h) {
        const level = Math.min(h[1].length + 1, 5); // h2..h5 inside answers
        out.push(`<h${level}${dir}>${inline(h[2].replace(/#+\s*$/, ""), opts)}</h${level}>`);
        i++; continue;
      }
      if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) { out.push("<hr>"); i++; continue; }

      if (line.includes("|") && i + 1 < lines.length && isTableSep(lines[i + 1])) {
        const head = cells(line);
        i += 2;
        const rows = [];
        while (i < lines.length && lines[i].includes("|") && lines[i].trim()) rows.push(cells(lines[i++]));
        out.push(`<div class="table-wrap"><table><thead><tr>${head.map((c) => `<th${dir}>${inline(c, opts)}</th>`).join("")}</tr></thead><tbody>${
          rows.map((r) => `<tr>${head.map((_, j) => `<td${dir}>${inline(r[j] || "", opts)}</td>`).join("")}</tr>`).join("")
        }</tbody></table></div>`);
        continue;
      }

      if (/^\s*>/.test(line)) {
        const buf = [];
        while (i < lines.length && /^\s*>/.test(lines[i])) buf.push(lines[i++].replace(/^\s*>\s?/, ""));
        out.push(`<blockquote${dir}>${inline(buf.join(" "), opts)}</blockquote>`);
        continue;
      }

      const listRe = /^(\s*)([-*+•]|\d+[.)])\s+(.*)$/;
      if (listRe.test(line)) {
        const ordered = /^\s*\d/.test(line);
        const items = [];
        while (i < lines.length && (listRe.test(lines[i]) || (/^\s{2,}\S/.test(lines[i]) && items.length))) {
          const m = lines[i].match(listRe);
          if (m && m[1].length < 2 && /^\d/.test(m[2]) !== ordered) break; // list type changed
          if (m && m[1].length < 2) items.push({ text: m[3], sub: [] });
          else if (m) items[items.length - 1].sub.push(m[3]);
          else items[items.length - 1].text += " " + lines[i].trim();
          i++;
          if (i < lines.length && /^\s*$/.test(lines[i]) && i + 1 < lines.length && listRe.test(lines[i + 1]) &&
              /^\s*\d/.test(lines[i + 1]) === ordered) i++;
        }
        const tag = ordered ? "ol" : "ul";
        out.push(`<${tag}>${items.map((it) => `<li${dir}>${inline(it.text, opts)}${
          it.sub.length ? `<ul>${it.sub.map((s) => `<li${dir}>${inline(s, opts)}</li>`).join("")}</ul>` : ""
        }</li>`).join("")}</${tag}>`);
        continue;
      }

      const buf = [line];
      i++;
      while (i < lines.length && lines[i].trim() && !/^\s*(#{1,6}\s|```|>|([-*+•]|\d+[.)])\s)/.test(lines[i]) &&
             !(lines[i].includes("|") && i + 1 < lines.length && isTableSep(lines[i + 1]))) buf.push(lines[i++]);
      out.push(`<p${dir}>${buf.map((b) => inline(b, opts)).join("<br>")}</p>`);
    }
    return out.join("");
  }

  window.Markdown = { render, escape: esc };
})();
