"""Fava extension: Transaction Review — batch-edit UI behind every drill-down.

Declared in main.beancount (and joint/books/main.beancount via shim):
    2015-01-01 custom "fava-extension" "fava_txn_review"

Clicking any amount in QB Reports or the P&L Drill-Down lands here with the
account + period pre-filtered. The page lists the underlying transactions in a
sortable table with, per row: date, payee/narration, amount, current category,
the rules.csv rule that categorized it (if any), a free-text note, and two
checkboxes — "Recat" (recategorize based on the note) and "+Rule" (also create
an auto-categorization rule from the note).

Hybrid save semantics (the owner's choice):
  - If the note names an existing category exactly (full path, or a leaf/suffix
    like "Dining" resolved within the transaction's entity), Save applies it
    IMMEDIATELY: category leg rewritten, bean-check run, and for "+Rule" a
    payee-derived rule appended to rules.csv and applied to other matches.
  - Anything else (e.g. "piano teacher") is QUEUED to review_queue.json for
    Claude to interpret — on demand in a session, and swept by the monthly
    reconciliation task.

Edits go through mcp_beancount.py's helpers, so the write path (category leg
only, bean-check after every write) is identical to the MCP tools'.
"""
import datetime as dt
import json
import os
import re
import sys

from flask import jsonify, request
from fava.ext import FavaExtensionBase, extension_endpoint

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import mcp_beancount as core  # shared ledger-editing logic

QUEUE = os.path.join(ROOT, "review_queue.json")


def _load_queue():
    if not os.path.exists(QUEUE):
        return []
    try:
        return json.load(open(QUEUE, encoding="utf-8"))
    except Exception:
        return []


def _save_queue(items):
    json.dump(items, open(QUEUE, "w", encoding="utf-8"), indent=1)


def _parse_time(time_str):
    """Accept '2026', '2026-07', '2026-04 - 2026-06', '2026-04-01 - 2026-06-30'.
    Returns (start_date, end_date) inclusive, or (None, None)."""
    toks = re.findall(r"\d{4}(?:-\d{2})?(?:-\d{2})?", time_str or "")
    if not toks:
        return None, None

    def lo(t):
        p = t.split("-")
        return dt.date(int(p[0]), int(p[1]) if len(p) > 1 else 1,
                       int(p[2]) if len(p) > 2 else 1)

    def hi(t):
        p = t.split("-")
        if len(p) == 1:
            return dt.date(int(p[0]), 12, 31)
        if len(p) == 2:
            y, m = int(p[0]), int(p[1])
            return dt.date(y, 12, 31) if m == 12 else dt.date(y, m + 1, 1) - dt.timedelta(days=1)
        return dt.date(int(p[0]), int(p[1]), int(p[2]))

    return lo(toks[0]), hi(toks[-1])


def _derive_pattern(payee):
    """Mechanical rule pattern from a payee: leading letters before store
    numbers / city noise. 'City Market #0428 ExampleBank' -> 'CITY MARKET'."""
    up = re.sub(r"\s+", " ", (payee or "").upper()).strip()
    m = re.match(r"^[A-Z&.' -]{4,}", up)
    if m:
        pat = m.group(0).strip(" -.&'")
        if len(pat) >= 4:
            return pat
    return up


class TxnReview(FavaExtensionBase):
    report_title = "Transaction Review"
    has_js_module = True  # interactivity lives in TxnReview.js (inline <script> is not executed by Fava)

    # ------------------------------------------------------------------
    def _ledger_key(self):
        path = os.path.abspath(str(self.ledger.beancount_file_path))
        return "joint" if f"{os.sep}joint{os.sep}" in path else "main"

    def _rows(self, account, time_str):
        """Posting-level rows over the FULL ledger (all files), so the list and
        its total match the reports exactly — including multi-leg entries like
        PM statements and split deposits that the old feed-file parser missed.

        Sign convention matches the P&L: Income shown negated (rents positive),
        Expenses as booked. Rows from simple 2-leg feed/backfill entries are
        instantly editable; everything else is queue-only (notes go to Claude).
        """
        from beancount.core import data as bdata
        lk = self._ledger_key()
        L = core._L(lk)
        rules = core._load_rules(L)
        editable_files = set(L["editable"])
        start, end = _parse_time(time_str)
        al = (account or "").lower()
        rows = []
        for e in self.ledger.all_entries:
            if not isinstance(e, bdata.Transaction):
                continue
            if start and (e.date < start or e.date > end):
                continue
            payee = e.payee or ""
            narr = e.narration or ""
            fn = os.path.basename(e.meta.get("filename") or "")
            simple = fn in editable_files and len(e.postings) == 2
            # bank/source leg: first Assets/Liabilities posting
            src = next((p.account for p in e.postings
                        if p.account.split(":")[0] in ("Assets", "Liabilities")), "")
            # stable key compatible with mcp_beancount._key()
            sfid = e.meta.get("sfid")
            if sfid:
                key = str(sfid)
            else:
                bank_amt = next((float(p.units.number) for p in e.postings
                                 if p.units is not None and p.units.number is not None
                                 and p.account.split(":")[0] in ("Assets", "Liabilities")), 0.0)
                key = f"{e.date}|{bank_amt}|{payee[:16]}"
            rule = ""
            for r in rules:
                pn = core._norm(r.get("pattern"))
                hay = core._norm(narr if r.get("field") == "description" else payee)
                if pn and pn in hay:
                    rule = f'{r["pattern"]} → {r["account"]}'
                    break
            for pi, p in enumerate(e.postings):
                acct = p.account
                cl = acct.lower()
                if account:
                    if not (cl == al or cl.startswith(al + ":") or al in cl):
                        continue
                elif not (core.UNCAT.fullmatch(acct) and fn in editable_files):
                    continue  # no account given -> default view: uncategorized feed txns
                num = float(p.units.number) if (p.units is not None and p.units.number is not None) else 0.0
                amt = -num if acct.startswith("Income") else num
                # property attribution: explicit posting metadata, else the
                # transaction's #tag (how PM-statement entries are attributed)
                biz = (p.meta or {}).get("business") or ""
                if not biz:
                    try:
                        import qb_reports as _qr
                        for _tag in (e.tags or ()):
                            if _tag in _qr.TAG_BUSINESS:
                                biz = _qr.TAG_BUSINESS[_tag]
                                break
                    except Exception:
                        pass
                rows.append({
                    "key": key, "rowid": f"{key}#{pi}", "date": str(e.date),
                    "payee": payee, "narr": narr + (f"  [{biz}]" if biz else ""),
                    "amt": amt, "cat": acct, "rule": rule, "file": fn,
                    "src": src, "editable": simple,
                })
        rows.sort(key=lambda r: (r["date"], r["key"]))
        return rows, lk

    def report_data(self):
        account = request.args.get("account", "")
        time_str = request.args.get("time", "")
        rows, lk = self._rows(account, time_str)
        pending = [q for q in _load_queue()
                   if q.get("status") == "pending" and q.get("ledger") == lk]
        cats = sorted(a for a in self.ledger.accounts
                      if a.split(":")[0] in ("Income", "Expenses", "Equity", "Assets", "Liabilities"))
        return {
            "account": account, "time": time_str, "ledger": lk,
            "rows": rows, "total": round(sum(r["amt"] for r in rows), 2),
            "queue_pending": len(pending), "categories": cats,
        }

    # ------------------------------------------------------------------
    def _known_accounts(self):
        known = set(self.ledger.accounts)
        lower_full = {a.lower(): a for a in known}
        suffix = {}
        for a in known:
            parts = a.split(":")
            if parts[0] in ("Income", "Expenses") and len(parts) >= 3:
                suffix.setdefault(parts[1], {})[":".join(parts[2:]).lower()] = a
        return lower_full, suffix

    def _resolve(self, note, entity, lower_full, suffix):
        n = re.sub(r"\s+", " ", (note or "").strip().strip("."))
        if not n:
            return None
        return lower_full.get(n.lower()) or suffix.get(entity, {}).get(n.lower())

    @extension_endpoint("save", ["POST"])
    def save(self):
        payload = request.get_json(force=True, silent=True) or {}
        items = payload.get("rows", [])
        lk = self._ledger_key()
        L = core._L(lk)
        index = {core._key(t): t for _, _, _, t in core._iter_transactions(L)}
        lower_full, suffix = self._known_accounts()

        applied, rules_added, queued, errors = [], [], [], []
        by_target = {}      # target account -> [keys]  (batch => 1 bean-check per target)
        rule_jobs = []      # (pattern, account)
        queue = _load_queue()
        queue_dirty = False

        for it in items:
            key = it.get("key", "")
            t = index.get(key)
            note = (it.get("note") or "").strip()
            newcat = (it.get("newcat") or "").strip()
            recat = bool(it.get("recat")) or bool(newcat)
            mkrule = bool(it.get("mkrule"))
            if not (note or newcat or recat or mkrule):
                continue
            if not t:
                # not an editable feed-style txn (PM statement, QB history,
                # multi-leg split, …) -> queue the note for Claude instead
                newcat_ro = (it.get("newcat") or "").strip()
                if newcat_ro:
                    note = (note + " | category: " + newcat_ro).strip(" |")
                if not note:
                    errors.append({"key": key, "error": "read-only entry - add a note for Claude"})
                    continue
                queue = [q for q in queue
                         if not (q.get("key") == key and q.get("ledger") == lk
                                 and q.get("status") == "pending")]
                queue.append({
                    "ledger": lk, "key": key, "date": it.get("date", ""),
                    "payee": it.get("payee", ""), "narration": it.get("narr", ""),
                    "amount": it.get("amt"), "category": it.get("cat", ""),
                    "note": note, "recat": recat, "mkrule": mkrule,
                    "readonly_source": True,
                    "status": "pending", "created": dt.date.today().isoformat(),
                })
                queued.append({"key": key, "payee": it.get("payee", "")[:40], "note": note})
                queue_dirty = True
                continue
            entity = (t["bank_account"] or "Assets:X:X").split(":")[1]
            target = None
            if newcat:
                target = self._resolve(newcat, entity, lower_full, suffix)
                if target is None:
                    note = (note + " | category: " + newcat).strip(" |")
            if target is None and note:
                target = self._resolve(note, entity, lower_full, suffix)

            if recat and target:
                by_target.setdefault(target, []).append(key)
                applied.append({"key": key, "payee": t["payee"][:40],
                                "from": t["category"], "to": target})
                if mkrule:
                    rule_jobs.append((_derive_pattern(t["payee"]), target))
                n0 = len(queue)
                queue = [q for q in queue
                         if not (q.get("key") == key and q.get("ledger") == lk
                                 and q.get("status") == "pending")]
                queue_dirty = queue_dirty or len(queue) != n0
            else:
                # needs interpretation -> queue for Claude (replace stale entry)
                queue = [q for q in queue
                         if not (q.get("key") == key and q.get("ledger") == lk
                                 and q.get("status") == "pending")]
                queue.append({
                    "ledger": lk, "key": key, "date": t["date"],
                    "payee": t["payee"], "narration": t["narration"],
                    "amount": t["amount"], "category": t["category"],
                    "note": note, "recat": recat, "mkrule": mkrule,
                    "status": "pending", "created": dt.date.today().isoformat(),
                })
                queued.append({"key": key, "payee": t["payee"][:40], "note": note})
                queue_dirty = True

        bean_check = "no writes"
        for target, keys in by_target.items():
            res = json.loads(core.t_categorize(",".join(keys), target, ledger=lk))
            bean_check = res.get("bean_check", "?")
            if res.get("not_found"):
                errors.append({"keys": res["not_found"], "error": "not applied"})

        seen = set()
        for pattern, account in rule_jobs:
            if (pattern, account) in seen:
                continue
            seen.add((pattern, account))
            res = json.loads(core.t_add_rule(pattern, "payee", account,
                                             apply_to_uncategorized=True, ledger=lk))
            bean_check = res.get("bean_check", bean_check)
            rules_added.append({"rule": res.get("rule_added"),
                                "also_applied": len(res.get("applied_now", []))})

        if queue_dirty:
            _save_queue(queue)

        return jsonify({
            "applied": applied, "rules_added": rules_added,
            "queued": queued, "errors": errors, "bean_check": bean_check,
        })
