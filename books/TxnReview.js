// Fava extension JS module for TxnReview (loaded via has_js_module = True).
// Inline <script> tags in extension templates are NOT executed by Fava's
// frontend, so all interactivity lives here. Row data is passed from the
// template via a <script type="application/json" id="txr-data"> element.

function esc(s) {
  return String(s ?? "").replace(/[&<>"]/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
}

function fmt(n) {
  const s = Math.abs(n).toLocaleString("en-US", {minimumFractionDigits: 2});
  return n < 0 ? `<span class="neg">(${s})</span>` : s;
}

function shortCat(c) {
  return esc(c.replace(/^(Expenses|Income):[^:]+:/, ""));
}

function setup() {
  const dataEl = document.getElementById("txr-data");
  const tb = document.querySelector("#txr-tbl tbody");
  if (!dataEl || !tb) return;
  const data = JSON.parse(dataEl.textContent);
  const rows = Array.isArray(data) ? data : data.rows;
  const cats = Array.isArray(data) ? [] : (data.categories || []);
  const dl = document.getElementById("txr-cats");
  if (dl && !dl.children.length) dl.innerHTML = cats.map((c) => `<option value="${esc(c)}">`).join("");
  rows.forEach((r) => { r.note = ""; r.recat = false; r.mkrule = false; r.newcat = ""; });
  let sortKey = "date";
  let asc = true;
  const countEl = document.getElementById("txr-count");
  const saveBtn = document.getElementById("txr-save");
  const resultEl = document.getElementById("txr-result");

  const annotated = () => rows.filter((r) => r.note || r.recat || r.mkrule || r.newcat);

  function refresh() {
    const n = annotated().length;
    countEl.textContent = `${n} annotation${n === 1 ? "" : "s"}`;
    saveBtn.disabled = n === 0;
  }

  function render() {
    const sorted = [...rows].sort((a, b) => {
      const va = a[sortKey] ?? "";
      const vb = b[sortKey] ?? "";
      return (va < vb ? -1 : va > vb ? 1 : 0) * (asc ? 1 : -1);
    });
    tb.innerHTML = sorted.map((r) => `
      <tr data-rowid="${esc(r.rowid || r.key)}" class="${r.note || r.recat || r.mkrule ? "pending" : ""}">
        <td class="date">${esc(r.date)}</td>
        <td><span class="payee">${esc(r.payee)}</span>
            <div class="narr" title="${esc(r.narr)}">${esc(r.narr)}</div></td>
        <td class="num">${fmt(r.amt)}</td>
        <td class="cat" title="${esc(r.src)}">${esc((r.src || "").split(":").pop())}</td>
        <td class="cat ${/Uncategorized/.test(r.cat) ? "uncat" : ""}" title="${esc(r.cat)}">
            <input class="catpick ${r.newcat ? "changed" : ""}" list="txr-cats"
                   value="${esc(r.newcat || r.cat)}" spellcheck="false"
                   title="Type or pick a category; leaf names like Dining work too"></td>
        <td>${r.rule ? `<span class="rule-chip">${esc(r.rule)}</span>` : `<span class="no-rule">—</span>`}</td>
        <td><textarea class="notes" placeholder="category or free text…">${esc(r.note)}</textarea></td>
        <td class="cb"><input type="checkbox" class="recat" ${r.recat ? "checked" : ""} ${r.editable === false ? "disabled title=\"read-only entry (PM statement / QB history / multi-leg) - notes go to Claude\"" : ""}></td>
        <td class="cb"><input type="checkbox" class="mkrule" ${r.mkrule ? "checked" : ""} ${r.editable === false ? "disabled" : ""}></td>
      </tr>`).join("");
    tb.querySelectorAll("tr").forEach((tr) => {
      const r = rows.find((x) => (x.rowid || x.key) === tr.dataset.rowid);
      const mark = () => {
        tr.classList.toggle("pending", !!(r.note || r.recat || r.mkrule || r.newcat));
        refresh();
      };
      tr.querySelector(".notes").addEventListener("input", (e) => {
        r.note = e.target.value;
        if (r.note && !r.recat && r.editable !== false) { r.recat = true; tr.querySelector(".recat").checked = true; }
        mark();
      });
      tr.querySelector(".recat").addEventListener("change", (e) => { r.recat = e.target.checked; mark(); });
      const cp = tr.querySelector(".catpick");
      cp.addEventListener("change", () => {
        const v = cp.value.trim();
        r.newcat = (v && v !== r.cat) ? v : "";
        cp.classList.toggle("changed", !!r.newcat);
        if (r.newcat && r.editable !== false && !r.recat) { r.recat = true; tr.querySelector(".recat").checked = true; }
        mark();
      });
      tr.querySelector(".mkrule").addEventListener("change", (e) => {
        r.mkrule = e.target.checked;
        if (r.mkrule && !r.recat) { r.recat = true; tr.querySelector(".recat").checked = true; }
        mark();
      });
    });
    refresh();
  }

  document.querySelectorAll("#txr-tbl th[data-k]").forEach((th) => {
    th.addEventListener("click", () => {
      const k = th.dataset.k;
      if (sortKey === k) asc = !asc; else { sortKey = k; asc = true; }
      document.querySelectorAll("#txr-tbl th .arrow").forEach((a) => a.remove());
      th.insertAdjacentHTML("beforeend", ` <span class="arrow">${asc ? "▲" : "▼"}</span>`);
      render();
    });
  });

  const csvBtn = document.getElementById("txr-csv");
  if (csvBtn) csvBtn.addEventListener("click", () => {
    const q = (s) => `"${String(s ?? "").replace(/"/g, '""')}"`;
    const sorted = [...rows].sort((a, b) => {
      const va = a[sortKey] ?? "", vb = b[sortKey] ?? "";
      return (va < vb ? -1 : va > vb ? 1 : 0) * (asc ? 1 : -1);
    });
    const lines = ["date,payee,description,amount,source,category,rule,note"];
    for (const r of sorted) {
      lines.push([q(r.date), q(r.payee), q(r.narr), r.amt.toFixed(2),
                  q(r.src), q(r.cat), q(r.rule), q(r.note)].join(","));
    }
    const params = new URLSearchParams(window.location.search);
    const name = ["txn_review", params.get("account") || "uncategorized",
                  params.get("time") || "all"].join("_").replace(/[^A-Za-z0-9_.-]+/g, "-");
    const blob = new Blob([lines.join("\n") + "\n"], {type: "text/csv"});
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = name + ".csv";
    a.click();
    URL.revokeObjectURL(a.href);
  });

  saveBtn.addEventListener("click", async () => {
    saveBtn.disabled = true;
    saveBtn.textContent = "Saving…";
    try {
      // page URL is .../extension/TxnReview/?...  ->  endpoint at ./save
      const url = window.location.pathname.replace(/\/$/, "") + "/save";
      const resp = await fetch(url, {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({rows: annotated().map((r) =>
          ({key: r.key, note: r.note, newcat: r.newcat, recat: r.recat, mkrule: r.mkrule,
            date: r.date, payee: r.payee, narr: r.narr, amt: r.amt, cat: r.cat}))}),
      });
      const res = await resp.json();
      const bits = [];
      if (res.applied.length) bits.push(`<b>${res.applied.length}</b> recategorized (${esc(res.bean_check)})`);
      if (res.rules_added.length) bits.push(res.rules_added.map((r) =>
        `rule <code>${esc(r.rule)}</code>${r.also_applied ? ` (+${r.also_applied} more matches)` : ""}`).join(", "));
      if (res.queued.length) bits.push(`<b>${res.queued.length}</b> queued for Claude`);
      if (res.errors.length) bits.push(`<b>${res.errors.length}</b> errors: ${esc(JSON.stringify(res.errors))}`);
      resultEl.className = "result " + (res.errors.length ? "err" : "ok");
      resultEl.innerHTML = (bits.join(" &middot; ") || "nothing to do") +
        ` &middot; <a href="javascript:location.reload()">refresh page</a>`;
      resultEl.scrollIntoView({block: "nearest"});
    } catch (e) {
      resultEl.className = "result err";
      resultEl.textContent = "Save failed: " + e;
    }
    saveBtn.textContent = "Save annotations";
    refresh();
  });

  render();
}

export default {
  onExtensionPageLoad() {
    setup();
  },
};
