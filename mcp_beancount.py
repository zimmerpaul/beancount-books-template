#!/usr/bin/env python3
"""MCP server for the Beancount Bookkeeping Beancount ledger.

Exposes the ledger to Claude (via the desktop app) for interactive sessions:
reviewing uncategorized transactions, categorizing them, creating and testing
auto-categorization rules, and running queries — all against the plain-text
books in this directory.

Install (one time):
    pip3 install mcp
Then register in Claude desktop config (see README-MCP.md) and restart the app.

Design notes:
- Transactions are addressed by a stable key: the SimpleFIN id (sfid) when
  present, else "date|amount|payee-prefix".
- Edits only ever touch the *category* leg of a transaction, never the bank leg,
  and every write is followed by a bean-check.
- rules.csv is the same file the SimpleFIN puller uses, so rules added here
  apply to all future syncs automatically.
"""
import csv
import io
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

# Two ledgers share one server: pass ledger="joint" to any tool to work on the
# joint household books instead of the main (business/personal) books.
LEDGERS = {
    "main": {
        "books": os.path.join(HERE, "books"),
        "main": os.path.join(HERE, "books", "main.beancount"),
        "rules": os.path.join(HERE, "rules.csv"),
        # files that contain categorizable (feed-style) transactions
        "editable": ["feed.beancount", "qb_backfill_2026.beancount", "pm_2026.beancount"],
    },
    "joint": {
        "books": os.path.join(HERE, "joint", "books"),
        "main": os.path.join(HERE, "joint", "books", "main.beancount"),
        "rules": os.path.join(HERE, "joint", "rules.csv"),
        "editable": ["feed.beancount", "backfill.beancount"],
    },
}


def _L(ledger):
    if ledger not in LEDGERS:
        raise ValueError(f"ledger must be one of {sorted(LEDGERS)}")
    return LEDGERS[ledger]

UNCAT = re.compile(r"(?:Expenses|Income|Equity):[A-Za-z0-9]+:Uncategorized(?:Income|Expense)?")
ROOTS = ("Assets", "Liabilities", "Equity", "Income", "Expenses")


# ---------------- core ledger helpers ----------------

def _blocks(fn, L):
    path = os.path.join(L["books"], fn)
    if not os.path.exists(path):
        return []
    return open(path, encoding="utf-8").read().split("\n\n")


def _write_blocks(fn, blocks, L):
    open(os.path.join(L["books"], fn), "w", encoding="utf-8").write("\n\n".join(blocks))


def _parse_block(b):
    lines = b.split("\n")
    m = re.match(r'^(\d{4}-\d{2}-\d{2})\s+[*!]\s+"([^"]*)"(?:\s+"([^"]*)")?', lines[0])
    if not m:
        return None
    sfid = None
    amount = None
    bank = None
    cat = None
    for l in lines[1:]:
        sm = re.match(r'\s+sfid:\s*"([^"]+)"', l)
        if sm:
            sfid = sm.group(1)
        pm = re.match(r"\s+(\S+)\s+(-?[\d,]+\.\d{2}) USD", l)
        if pm:
            amount = float(pm.group(2).replace(",", ""))
            bank = pm.group(1)
        else:
            am = re.match(r"\s+((?:Assets|Liabilities|Equity|Income|Expenses):\S+)\s*$", l)
            if am:
                cat = am.group(1)
    return {
        "date": m.group(1), "payee": m.group(2), "narration": m.group(3) or "",
        "sfid": sfid, "amount": amount, "bank_account": bank, "category": cat,
    }


def _key(t):
    if t["sfid"]:
        return t["sfid"]
    return f'{t["date"]}|{t["amount"]}|{t["payee"][:16]}'


def _iter_transactions(L):
    for fn in L["editable"]:
        for i, b in enumerate(_blocks(fn, L)):
            t = _parse_block(b)
            if t:
                yield fn, i, b, t


def _norm(s):
    return re.sub(r"[^A-Z0-9]", "", str(s or "").upper())


def _load_rules(L):
    if not os.path.exists(L["rules"]):
        return []
    with open(L["rules"], newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _expand(cat, entity):
    if cat.split(":")[0] in ROOTS:
        return cat.replace("{e}", entity)
    return f"Expenses:{entity}:{cat}"


def _bean_check(L):
    r = subprocess.run(["bean-check", L["main"]], capture_output=True, text=True, timeout=120)
    return r.returncode == 0, (r.stderr or r.stdout).strip()


def _bean_query(q, L):
    r = subprocess.run(["bean-query", L["main"], q], capture_output=True, text=True, timeout=120)
    return r.stdout.strip() if r.returncode == 0 else f"ERROR: {(r.stderr or r.stdout).strip()[:800]}"


# ---------------- tool implementations (plain functions, testable) ----------------

def t_status(ledger="main"):
    """Ledger overview: file inventory, uncategorized count, validity."""
    L = _L(ledger)
    uncat = sum(1 for _, _, _, t in _iter_transactions(L) if t["category"] and UNCAT.fullmatch(t["category"]))
    ok, msg = _bean_check(L)
    out = {
        "ledger": L["main"], "bean_check": "CLEAN" if ok else msg[:400],
        "uncategorized_transactions": uncat,
        "rules": max(0, sum(1 for _ in open(L["rules"], encoding="utf-8")) - 1) if os.path.exists(L["rules"]) else 0,
    }
    if ledger == "main":
        clearing = _bean_query("SELECT sum(position) WHERE account = 'Assets:RentalCo:PMClearing'", L)
        out["pm_clearing_balance"] = clearing.splitlines()[-1].strip() if clearing else "?"
    else:
        split = _bean_query("SELECT account, sum(position) WHERE account ~ 'Contributions' GROUP BY account", L)
        out["contribution_split"] = split
    return json.dumps(out, indent=1)


def t_uncategorized(limit=30, ledger="main"):
    """List uncategorized transactions (key, date, payee, amount, account)."""
    limit = int(limit)
    L = _L(ledger)
    out = []
    for fn, _, _, t in _iter_transactions(L):
        if t["category"] and UNCAT.fullmatch(t["category"]):
            out.append({"key": _key(t), "date": t["date"], "amount": t["amount"],
                        "payee": t["payee"][:48], "bank_account": t["bank_account"], "file": fn})
    out.sort(key=lambda x: -abs(x["amount"] or 0))
    total = len(out)
    return json.dumps({"total": total, "showing": min(total, limit), "transactions": out[:limit]}, indent=1)


def t_search(text="", account="", limit=30, ledger="main"):
    """Search transactions by payee/narration substring and/or account substring."""
    limit = int(limit)
    L = _L(ledger)
    tl, al = text.lower(), account.lower()
    out = []
    for fn, _, _, t in _iter_transactions(L):
        hay = (t["payee"] + " " + t["narration"]).lower()
        if tl and tl not in hay:
            continue
        if al and al not in (t["bank_account"] or "").lower() + (t["category"] or "").lower():
            continue
        out.append({"key": _key(t), "date": t["date"], "amount": t["amount"],
                    "payee": t["payee"][:48], "category": t["category"], "file": fn})
    out.sort(key=lambda x: x["date"], reverse=True)
    return json.dumps({"matches": len(out), "transactions": out[:limit]}, indent=1)


def t_categorize(keys, account, ledger="main"):
    """Set the category account for transactions given by key (comma-separated)."""
    L = _L(ledger)
    if account.split(":")[0] not in ROOTS:
        return json.dumps({"error": f"account must start with one of {ROOTS}"})
    wanted = {k.strip() for k in keys.split(",") if k.strip()}
    changed = []
    for fn in L["editable"]:
        blocks = _blocks(fn, L)
        dirty = False
        for i, b in enumerate(blocks):
            t = _parse_block(b)
            if not t or _key(t) not in wanted or not t["category"]:
                continue
            nb = b.replace(f"  {t['category']}", f"  {account}", 1)
            if nb != b:
                blocks[i] = nb
                dirty = True
                changed.append({"key": _key(t), "payee": t["payee"][:40],
                                "from": t["category"], "to": account})
                wanted.discard(_key(t))
        if dirty:
            _write_blocks(fn, blocks, L)
    ok, msg = _bean_check(L)
    return json.dumps({"changed": changed, "not_found": sorted(wanted),
                       "bean_check": "CLEAN" if ok else msg[:400]}, indent=1)


def t_preview_rule(pattern, field="payee", ledger="main"):
    """Show what a proposed rule would match: uncategorized hits and already-categorized hits."""
    L = _L(ledger)
    pn = _norm(pattern)
    hits_uncat, hits_cat = [], []
    for fn, _, _, t in _iter_transactions(L):
        hay = _norm(t["narration"] if field == "description" else t["payee"])
        if pn and pn in hay:
            row = {"key": _key(t), "date": t["date"], "amount": t["amount"],
                   "payee": t["payee"][:40], "current": t["category"]}
            (hits_uncat if (t["category"] and UNCAT.fullmatch(t["category"])) else hits_cat).append(row)
    return json.dumps({"pattern": pattern, "field": field,
                       "would_recategorize_uncategorized": hits_uncat[:25],
                       "already_categorized_matches": hits_cat[:10],
                       "uncategorized_hits": len(hits_uncat),
                       "categorized_hits": len(hits_cat)}, indent=1)


def t_add_rule(pattern, field, account, apply_to_uncategorized=True, ledger="main"):
    """Append a rule to rules.csv (used by every future sync) and optionally apply it now."""
    L = _L(ledger)
    if isinstance(apply_to_uncategorized, str):
        apply_to_uncategorized = apply_to_uncategorized.strip().lower() not in ("false", "0", "no", "")
    if field not in ("payee", "description"):
        return json.dumps({"error": "field must be 'payee' or 'description'"})
    with open(L["rules"], "a", newline="", encoding="utf-8") as f:
        f.write(f"{pattern},{field},{account}\n")
    applied = []
    if apply_to_uncategorized:
        pn = _norm(pattern)
        for fn in L["editable"]:
            blocks = _blocks(fn, L)
            dirty = False
            for i, b in enumerate(blocks):
                t = _parse_block(b)
                if not t or not t["category"] or not UNCAT.fullmatch(t["category"]):
                    continue
                hay = _norm(t["narration"] if field == "description" else t["payee"])
                if pn not in hay:
                    continue
                entity = (t["bank_account"] or "Assets:Personal:X").split(":")[1]
                target = _expand(account, entity)
                nb = b.replace(f"  {t['category']}", f"  {target}", 1)
                if nb != b:
                    blocks[i] = nb
                    dirty = True
                    applied.append({"key": _key(t), "payee": t["payee"][:40], "to": target})
            if dirty:
                _write_blocks(fn, blocks, L)
    ok, msg = _bean_check(L)
    return json.dumps({"rule_added": f"{pattern},{field},{account}",
                       "applied_now": applied, "bean_check": "CLEAN" if ok else msg[:400]}, indent=1)


def t_list_rules(contains="", ledger="main"):
    """List categorization rules, optionally filtered by substring."""
    rules = _load_rules(_L(ledger))
    c = contains.lower()
    rows = [r for r in rules if not c or c in json.dumps(r).lower()]
    return json.dumps({"total": len(rules), "matching": len(rows), "rules": rows[-200:]}, indent=1)


QUEUE = os.path.join(HERE, "review_queue.json")


def t_review_queue(status="pending"):
    """List Fava Transaction-Review annotations awaiting interpretation."""
    if not os.path.exists(QUEUE):
        return json.dumps({"total": 0, "items": []})
    try:
        items = json.load(open(QUEUE, encoding="utf-8"))
    except Exception as e:
        return json.dumps({"error": f"queue unreadable: {e}"})
    rows = [q for q in items if not status or q.get("status") == status]
    return json.dumps({"total": len(rows), "items": rows}, indent=1)


def t_review_resolve(keys, resolution=""):
    """Mark queued review annotations done (keys comma-separated), recording how they were resolved."""
    if not os.path.exists(QUEUE):
        return json.dumps({"error": "no queue file"})
    items = json.load(open(QUEUE, encoding="utf-8"))
    wanted = {k.strip() for k in keys.split(",") if k.strip()}
    done = []
    for q in items:
        if q.get("key") in wanted and q.get("status") == "pending":
            q["status"] = "done"
            if resolution:
                q["resolution"] = resolution
            done.append(q["key"])
            wanted.discard(q["key"])
    json.dump(items, open(QUEUE, "w", encoding="utf-8"), indent=1)
    return json.dumps({"resolved": done, "not_found": sorted(wanted)}, indent=1)


def t_query(bql, ledger="main"):
    """Run a raw bean-query (BQL) against the ledger."""
    return _bean_query(bql, _L(ledger))


def t_balances(account_contains="", year="", ledger="main"):
    """Account balances, optionally filtered by substring and year."""
    where = []
    if account_contains:
        where.append(f"account ~ '{account_contains}'")
    if year:
        where.append(f"year = {int(year)}")
    q = "SELECT account, sum(position) " + ("WHERE " + " AND ".join(where) + " " if where else "") + "GROUP BY account ORDER BY account"
    return _bean_query(q, _L(ledger))


# ---------------- MCP wiring ----------------

def main():
    from mcp.server.fastmcp import FastMCP
    srv = FastMCP("beancount")

    srv.tool(name="ledger_status", description="Ledger overview: bean-check validity, uncategorized count, rule count, PM clearing balance (main) or contribution split (joint). All tools accept ledger='main' (default) or 'joint' for the household books.")(t_status)
    srv.tool(name="list_uncategorized", description="List uncategorized transactions, largest first. Returns keys usable with categorize_transactions.")(t_uncategorized)
    srv.tool(name="search_transactions", description="Search transactions by payee/narration text and/or account substring.")(t_search)
    srv.tool(name="categorize_transactions", description="Set the category account for one or more transactions (keys comma-separated). Only the category leg changes; bean-check runs after.")(t_categorize)
    srv.tool(name="preview_rule", description="Dry-run a proposed categorization rule: shows which uncategorized and already-categorized transactions it would match.")(t_preview_rule)
    srv.tool(name="add_rule", description="Add a categorization rule to rules.csv (pattern, field=payee|description, account — bare leaf like 'Meals' expands per entity, '{e}' substitutes the entity). Optionally applies it to current uncategorized transactions.")(t_add_rule)
    srv.tool(name="list_rules", description="List auto-categorization rules from rules.csv.")(t_list_rules)
    srv.tool(name="run_bql", description="Run a raw bean-query (BQL) SELECT against the ledger.")(t_query)
    srv.tool(name="review_queue", description="List annotations the owner made in Fava's Transaction Review page that need interpretation (free-text notes with recat/mkrule flags). Each carries its ledger ('main' or 'joint').")(t_review_queue)
    srv.tool(name="review_resolve", description="Mark review-queue annotations as done after acting on them (keys comma-separated, optional resolution description).")(t_review_resolve)
    srv.tool(name="balances", description="Account balances, filtered by account substring and/or year.")(t_balances)

    srv.run()


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        print(t_status())
    else:
        main()
