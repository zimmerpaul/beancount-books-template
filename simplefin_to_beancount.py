#!/usr/bin/env python3
"""
Pull transactions from SimpleFIN and append them to a Beancount feed file as
balanced double-entry postings. De-duplicates by SimpleFIN transaction id.

Usage:
    python3 simplefin_to_beancount.py --claim <SETUP_TOKEN>   # one-time: turn your SimpleFIN
                                                              #   setup token into a saved access URL
    python3 simplefin_to_beancount.py --discover              # list your accounts + draft account_map
    python3 simplefin_to_beancount.py                         # sync last 120 days into feed.beancount
    python3 simplefin_to_beancount.py --demo                  # mock feed, no account needed: reads
                                                              #   demo/demo_feed.json (see demo.sh) if
                                                              #   present, else a tiny built-in sample.
                                                              #   config.json {"demo": true} implies it.

Guards on every sync:
  - duplicate guard: a new transaction matching an EXISTING entry's account +
    amount within 4 days is appended flagged '!' with a dupwarn: note, for a
    human to adjudicate against the statement (common after a feed repair
    re-delivers history under new ids). Blind spot: two identical txns arriving
    in the same batch — eyeball repeated amounts on consecutive days.
  - staleness warning: a mapped account whose balance-date is >5 days old has
    probably lost its bank link — repair it at bridge.simplefin.org.

Config (config.json):
    {
      "access_url": "https://user:pass@bridge.simplefin.org/simplefin",
      "default_entity": "Personal",
      "account_map": { "<simplefin_account_id>": "Assets:Personal:Citi-7203", ... }
    }
Rules (rules.csv):  pattern,field,account   (field = description|payee; account = full beancount account)
"""
import base64, csv, json, os, re, sys, time, ssl, shutil, subprocess, urllib.request, urllib.parse, urllib.error
from datetime import datetime, timezone

# SimpleFIN sits behind Cloudflare, which fingerprints and 403s Python's TLS stack
# regardless of User-Agent, while it lets curl through. So we route HTTP via curl
# when it's available (it's on every Mac), and fall back to urllib otherwise.
CURL = shutil.which("curl")
try:
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except Exception:
    SSL_CTX = ssl.create_default_context()

def http(url, method="GET", creds=""):
    """GET/POST returning the response body as text. Prefers curl; falls back to urllib."""
    if CURL:
        cmd = [CURL, "-sS", "-X", method, "-w", "\n%{http_code}"]
        if creds: cmd += ["-u", creds]
        cmd += [url]
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=90).stdout
        body, _, code = out.rpartition("\n")
        if not code.strip().startswith("2"):
            raise SystemExit(
                f"\nSimpleFIN returned HTTP {code.strip()}.\nURL: {url}\n"
                f"Server said: {(body.strip() or '(empty body)')[:400]}\n\n"
                "If 403/410 on a claim: the setup token is spent/expired — generate a fresh one.\n")
        return body
    # urllib fallback (may be Cloudflare-blocked; here for non-Mac environments)
    req = urllib.request.Request(url, method=method, data=b"" if method == "POST" else None)
    if creds: req.add_header("Authorization", "Basic " + base64.b64encode(creds.encode()).decode())
    req.add_header("User-Agent", "curl/8.4.0")
    return urllib.request.urlopen(req, timeout=60, context=SSL_CTX).read().decode()

HERE = os.path.dirname(os.path.abspath(__file__))
FEED = os.path.join(HERE, "books", "feed.beancount")
CONFIG = os.path.join(HERE, "config.json")
RULES = os.path.join(HERE, "rules.csv")

def load_json(p, default): return json.load(open(p)) if os.path.exists(p) else default
def fmt_date(ts): return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d")

def sf_fetch(access_url, start_ts):
    if "simplefin" not in access_url.lower():
        raise SystemExit(
            f"\nThat doesn't look like a SimpleFIN access URL:\n  {access_url}\n"
            "It should look like  https://USER:PASS@beta-bridge.simplefin.org/simplefin\n"
            "Tip: when copying from `curl -i`, take the LAST line (the body), not a header line.\n")
    p = urllib.parse.urlparse(access_url)
    creds, netloc = ("", p.netloc)
    if "@" in netloc: creds, netloc = netloc.split("@", 1)
    url = urllib.parse.urlunparse((p.scheme, netloc, p.path.rstrip("/") + "/accounts",
                                   "", urllib.parse.urlencode({"start-date": int(start_ts)}), ""))
    return json.loads(http(url, "GET", creds))

def load_rules():
    if not os.path.exists(RULES): return []
    with open(RULES, newline="") as f: return list(csv.DictReader(f))

ROOTS = ("Assets", "Liabilities", "Equity", "Income", "Expenses")
def _norm(s):
    """Collapse to uppercase alphanumerics so 'TRADER JOE'S' matches feed's 'TRADER JOES'."""
    return re.sub(r'[^A-Z0-9]', '', str(s or "").upper())
def categorize(payee, desc, rules):
    """Return the matched rule's raw category (leaf or full account), or None."""
    hp, hd = _norm(payee), _norm(desc)
    for r in rules:
        pat = _norm(r["pattern"])
        if pat and pat in (hd if r["field"] == "description" else hp):
            return r["account"]
    return None

def sanitize_component(name):
    """Make a bank-provided account name a VALID beancount account component:
    letters/digits/dashes only, CamelCase, starting with a letter.
    'MYBANK CLASSIC CHECKING (1234)' -> 'MybankClassicChecking1234'."""
    words = re.findall(r"[A-Za-z0-9]+", str(name or "Unknown"))
    comp = "".join(w.capitalize() for w in words) or "Unknown"
    if not comp[0].isalpha():
        comp = "Acct" + comp
    return comp


def expand(cat, entity):
    """Turn a rule value into a full account. Bare leaf -> Expenses:<entity>:<leaf>;
       full account (optionally with {e}) -> used verbatim with {e} = the bank's entity."""
    if cat is None: return f"Expenses:{entity}:Uncategorized"
    if cat.split(":")[0] in ROOTS: return cat.replace("{e}", entity)
    return f"Expenses:{entity}:{cat}"

def existing_ids():
    if not os.path.exists(FEED): return set()
    ids = set()
    for line in open(FEED):
        if "sfid:" in line:
            ids.add(line.split('"')[1])
    return ids

# ---- duplicate guard: index every (account, amount) posting in the ledger ----
import glob as _glob
from datetime import date as _date
_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}) [*!] ")
_POST_RE = re.compile(r"^\s{2,}(\S+)\s+(-?\d[\d,]*\.\d{2}) USD\b")

def ledger_posting_index():
    """(account, '<amount>.2f') -> [dates] across every books/*.beancount file."""
    idx, cur = {}, None
    for p in sorted(_glob.glob(os.path.join(os.path.dirname(FEED), "*.beancount"))):
        for line in open(p):
            m = _DATE_RE.match(line)
            if m:
                cur = m.group(1); continue
            pm = _POST_RE.match(line)
            if pm and cur:
                idx.setdefault((pm.group(1), pm.group(2).replace(",", "")), []).append(cur)
    return idx

def dup_candidates(idx, account, amount, date_s, tol_days=4):
    """Existing posting dates with the same account+amount within tol_days."""
    try:
        d0 = _date.fromisoformat(date_s)
    except ValueError:
        return []
    out = []
    for x in idx.get((account, f"{amount:.2f}"), []):
        try:
            if abs((_date.fromisoformat(x) - d0).days) <= tol_days:
                out.append(x)
        except ValueError:
            pass
    return out

def q(s): return str(s or "").replace('"', "'").strip()

def save_config(cfg): json.dump(cfg, open(CONFIG, "w"), indent=2)

def sf_claim(setup_token):
    """Base64-decode a SimpleFIN Setup Token -> claim URL, POST it, return the Access URL."""
    claim_url = base64.b64decode(setup_token.strip()).decode()
    return http(claim_url, "POST").strip()

def existing_beancount_accounts():
    """Read account names already used in the ledger so we can suggest matches."""
    accts = set()
    for fn in ("full.beancount", "feed.beancount", "2025.beancount"):
        p = os.path.join(HERE, "books", fn)
        if not os.path.exists(p): continue
        for line in open(p):
            for tok in line.split():
                if tok.count(":") >= 2 and tok.split(":")[0] in ("Assets","Liabilities"):
                    accts.add(tok)
    return sorted(accts)

GENERIC = {"checking","savings","account","bank","card","credit","inc","the","real","act","visa",
           "mastercard","master","online","platinum","select","world","elite","gold","corp","acct"}
def suggest_account(sf_acct, existing):
    """Best-guess a beancount account for a SimpleFIN account, scoring specific keyword/mask matches."""
    name = (sf_acct.get("name","") + " " + sf_acct.get("id","")).lower()
    digits = "".join(ch for ch in name if ch.isdigit())
    mask = digits[-4:] if len(digits) >= 4 else ""
    kws = [w for w in ''.join(c if c.isalnum() else ' ' for c in name).split()
           if len(w) > 3 and w not in GENERIC and not w.isdigit()]
    best, best_score = None, 0
    for a in existing:
        al = a.lower()
        score = (10 if mask and mask in al else 0) + sum(1 for k in kws if k in al)
        if score > best_score: best, best_score = a, score
    if best_score > 0: return best
    is_card = any(k in name for k in ["card","credit","visa","master","amex","citi","chase","costco","delta"])
    root = "Liabilities" if is_card else "Assets"
    clean = "".join(w.capitalize() for w in ''.join(c if c.isalnum() else ' ' for c in sf_acct.get("name","Acct")).split())
    return f"{root}:Personal:{clean or 'Account'}"

def do_discover(cfg):
    data = sf_fetch(cfg["access_url"], time.time() - 45*86400)   # 45d so we have sample txns to identify each
    existing = existing_beancount_accounts()
    amap = dict(cfg.get("account_map", {}))
    print(f"\nFound {len(data.get('accounts', []))} SimpleFIN account(s). Review each, then edit config.json:\n")
    for a in data.get("accounts", []):
        cur = amap.get(a["id"])
        sugg = cur or suggest_account(a, existing)
        amap[a["id"]] = sugg
        bal = a.get("balance", "")
        try: neg = float(bal) < 0
        except Exception: neg = False
        samples = [ (t.get("payee") or t.get("description") or "")[:36] for t in a.get("transactions", [])[:3] ]
        hint = "looks like a CARD/LIABILITY" if neg else "looks like an ASSET (checking/savings/etc.)"
        print(f"  id:      {a['id']}")
        print(f"  name:    {a.get('name','')}   balance: {bal}   ({hint})")
        if samples: print(f"  recent:  " + " | ".join(s for s in samples if s))
        print(f"  mapped:  {sugg}{'' if cur else '   <-- NEW, please verify'}")
        print()
    cfg["account_map"] = amap
    save_config(cfg)
    print(f"Wrote suggested account_map into {os.path.relpath(CONFIG, HERE)}.")
    print("Fix any wrong mapping (cards -> Liabilities:..., checking/savings -> Assets:...),")
    print("then:  rm books/feed.beancount   &&   ./sync.sh    (delete lets it re-pull with the fixes)")

def main():
    # Optional overrides so a second ledger (e.g. joint/) can reuse this script:
    #   python3 simplefin_to_beancount.py --config joint/config.json \
    #       --feed joint/books/feed.beancount --rules joint/rules.csv
    global CONFIG, FEED, RULES
    for flag, var in (("--config", "CONFIG"), ("--feed", "FEED"), ("--rules", "RULES")):
        if flag in sys.argv:
            globals()[var] = os.path.abspath(sys.argv[sys.argv.index(flag) + 1])
    cfg = load_json(CONFIG, {})
    # --claim <token>: exchange a setup token for an access URL and save it
    if "--claim" in sys.argv:
        i = sys.argv.index("--claim")
        if i+1 >= len(sys.argv):
            print("Usage: python3 simplefin_to_beancount.py --claim <SETUP_TOKEN>", file=sys.stderr); sys.exit(1)
        cfg["access_url"] = sf_claim(sys.argv[i+1])
        cfg.setdefault("default_entity", "Personal")
        save_config(cfg)
        print("Claimed. Access URL saved to config.json. Next: python3 simplefin_to_beancount.py --discover")
        return
    # --discover: list accounts and draft the account_map
    if "--discover" in sys.argv:
        if not cfg.get("access_url"): print("Run --claim <token> first (or add access_url to config.json).", file=sys.stderr); sys.exit(1)
        do_discover(cfg); return

    demo = "--demo" in sys.argv or cfg.get("demo") is True
    if demo:
        demo_feed = os.path.join(HERE, "demo", "demo_feed.json")
        if os.path.exists(demo_feed):
            data = json.load(open(demo_feed))   # staged by demo/seed_demo.py (./demo.sh)
        else:
            data = MOCK
        cfg.setdefault("account_map", {"acc_chk": "Assets:RentalCo:OperatingChecking",
                                       "acc_cc": "Liabilities:Personal:RewardsCard"})
        cfg.setdefault("default_entity", "Personal")
    else:
        if not cfg.get("access_url"):
            print("No access_url in config.json (or run with --demo).", file=sys.stderr); sys.exit(1)
        data = sf_fetch(cfg["access_url"], time.time() - 120 * 86400)

    rules = load_rules()
    amap = cfg.get("account_map", {})
    dent = cfg.get("default_entity", "Personal")
    seen = existing_ids()
    os.makedirs(os.path.dirname(FEED), exist_ok=True)
    idx = ledger_posting_index()
    new, dups, stale = [], [], []
    now_ts = time.time()
    for a in data.get("accounts", []):
        bd = a.get("balance-date")
        if a["id"] in amap and bd and now_ts - int(bd) > 5 * 86400:
            stale.append(f'{a.get("name", "?")} ({amap[a["id"]]}): balance-date is '
                         f'{int((now_ts - int(bd)) / 86400)} days old')
    for a in data.get("accounts", []):
        if cfg.get("only_mapped") and a["id"] not in amap:
            print(f"  (skipping unmapped account: {a.get('name','?')} — add it to account_map to track it)")
            continue   # this ledger only tracks explicitly mapped accounts
        bank_acct = amap.get(a["id"]) or f"Assets:{dent}:{sanitize_component(a.get('name','Unknown'))}"
        bank_entity = bank_acct.split(":")[1] if bank_acct.count(":") >= 2 else dent
        for t in a.get("transactions", []):
            if t["id"] in seen: continue
            seen.add(t["id"])
            amt = float(t["amount"])
            payee = q(t.get("payee") or t.get("description"))
            desc = q(t.get("description"))
            cat = expand(categorize(payee, desc, rules), bank_entity)
            d_s = fmt_date(t["posted"])
            flag, meta = "*", []
            cands = dup_candidates(idx, bank_acct, amt, d_s)
            if cands:
                flag = "!"
                meta = [f'  dupwarn: "possible duplicate of {cands[0]} (same account+amount '
                        f'within 4 days) — verify against the statement, then fix flag"']
                dups.append(f"{d_s}  {amt:>10.2f}  {payee[:32]:32}  ~ existing {', '.join(cands)}")
            blk = [f'{d_s} {flag} "{payee}" "{desc[:70]}"',
                   f'  sfid: "{t["id"]}"',
                   *meta,
                   f'  {bank_acct:50} {amt:>12.2f} USD',
                   f'  {cat}']
            new.append("\n".join(blk))
    if new:
        with open(FEED, "a") as f:
            if os.path.getsize(FEED) == 0 if os.path.exists(FEED) else True:
                f.write(';; SimpleFIN feed — appended automatically. Safe to edit categories.\n\n')
            f.write("\n\n".join(new) + "\n\n")
    print(f"Sync complete: {len(new)} new transactions appended to {os.path.relpath(FEED, HERE)}")
    if not new: print("(all transactions already present — de-duplicated by sfid)")
    if dups:
        print(f"\nPOSSIBLE DUPLICATES — {len(dups)} flagged '!' (same account+amount within 4 days"
              " of an existing entry):")
        for s in dups: print("  " + s)
        print("  Adjudicate against the statement: two genuine charges -> keep both;"
              " a re-delivery -> remove one copy. Then change ! back to *.")
    if stale:
        print("\nSTALE CONNECTIONS (no fresh data — the bank link likely needs repair):")
        for s in stale: print("  " + s)
        print("  Fix: log in at bridge.simplefin.org, 'repair' (don't delete) the connection, re-run"
              " — and backfill any gap from the PDF statement meanwhile.")

# built-in mock for --demo (spec-compliant SimpleFIN shape)
MOCK = {"errors": [], "accounts": [
  {"id": "acc_chk", "name": "RentalCo Checking", "org": {"name": "Bank of America"}, "balance": "5547.41",
   "transactions": [
     {"id": "f1", "posted": int(time.time()) - 2*86400, "amount": "1401.99",
      "description": "RENT PORTAL FUNDING INDN:RENTAL HOLDINGS", "payee": "Rent Portal"},
     {"id": "f2", "posted": int(time.time()) - 4*86400, "amount": "-371.87",
      "description": "CITY UTILITIES DES:BILLPAY", "payee": "City Utilities"}]},
  {"id": "acc_cc", "name": "Citi AAdvantage", "org": {"name": "Citibank"}, "balance": "-4196.42",
   "transactions": [
     {"id": "f3", "posted": int(time.time()) - 1*86400, "amount": "-20.00",
      "description": "OPENAI *CHATGPT SUBSCR", "payee": "OpenAI"},
     {"id": "f4", "posted": int(time.time()) - 3*86400, "amount": "-33.24",
      "description": "UBER *TRIP", "payee": "Uber"}]}]}

if __name__ == "__main__":
    main()
