# Beancount Books — local double-entry accounting (Beancount v3 + Fava + SimpleFIN)

A template for a local, own-your-data replacement for QuickBooks Online, sanitized
from a working setup where a decade of QuickBooks history was converted to a
plain-text [Beancount](https://beancount.github.io/) ledger and validated against
QB **to the penny**, then kept current from three sources: a **SimpleFIN bank/card
feed**, **property-manager owner statements** (parsed per-door), and **monthly
investment marks**. [Fava](https://beancount.github.io/fava/) is the web UI; custom
Fava extensions add the QuickBooks-style reports and an in-browser
transaction-review workflow.

Start at [Adapting this for your own books](#adapting-this-for-your-own-books).

This repo is the **code**: sync scripts, parsers, report generators, Fava
extensions, categorization rules, docs, and tests. The ledger data itself
(`books/*.beancount`), bank credentials (`config.json`), statements, and
generated reports are git-ignored — see [Code vs. data](#code-vs-data-two-repos).

```
SimpleFIN bridge ──▶ simplefin_to_beancount.py ──▶ books/feed.beancount ─┐
PM owner stmts   ──▶ pm_statements_to_beancount.py ─▶ books/pm_2026.beancount ├─▶ books/main.beancount ──▶ Fava UI
QB history       ──▶ build_full.py ───────────────▶ books/full.beancount ─┘        │
                                                                                   ├─▶ qb_reports.py   (P&L / BS / by-business, xlsx+html+pdf)
joint bank feed  ──▶ joint/sync.sh ──▶ joint/books/ ──▶ separate Fava ledger       ├─▶ schedule_e.py    (per-property tax worksheets)
                                                                                   └─▶ re_metrics.py    (cap rate, NOI, cash-on-cash)
```

## Quick start

```bash
./run.sh          # Fava web UI at http://localhost:8080 (not 5000 — macOS AirPlay squats there)
./sync.sh         # pull new bank/card transactions from SimpleFIN (de-duped, rule-categorized)
./joint/sync.sh   # same, for the joint-household ledger
python3 pm_statements_to_beancount.py --dir <owner statements folder> --year 2026 --out books/pm_2026.beancount
python3 qb_reports.py --period 2026-07:2026-07 --out reports/qb_2026-07 --format xlsx,html
./run_tests.sh    # 32 tests, stdlib unittest
```

## Demo mode (kick the tires with zero real data)

```bash
./demo.sh    # seed ~14 months of synthetic books + a pending "this month" feed
./run.sh     # browse Fava on the demo books
./sync.sh    # live: pulls the demo month — rules categorize it, one planted
             #   duplicate gets flagged '!', a few land in Uncategorized
```

No SimpleFIN account, no credentials, nothing real. `demo.sh` generates
deterministic sample data relative to today — re-run it anytime to reset (do it
the morning you show it off, so "this month" is genuinely this month). The
planted duplicate and the uncategorized leftovers are the point: resolve them
on the **Transaction Review** page and you've walked the whole monthly loop —
sync → auto-categorize → adjudicate the `!` flag → categorize the strays →
watch the PM clearing account net back to zero. Demo mode is active while
`config.json` says `"demo": true`; to start your own books, delete
`config.json` and `books/*.beancount`, then follow
[Adapting this for your own books](#adapting-this-for-your-own-books).

## The monthly close

`docs/RECONCILIATION_TASK.md` is the runbook (written to be executed by a
person or by a Claude session): sync both feeds → categorize the leftovers →
regenerate the PM statement file → split the mortgage payment
(interest/principal/escrow) → mark investments → `bean-check` → tie every fed
account to its live bank balance → reconcile any newly downloaded PDF statements
→ run the test suite → generate the QB-format statements → snapshot the data
repo. The rule that matters most: **when a number is off, investigate — never
"just update" a book balance or a test's expected value to make it pass.**

## Repo tour

| File | What it is |
|---|---|
| `simplefin_to_beancount.py` | bank feed: `--claim` a SimpleFIN token, `--discover` accounts, then run bare to sync; de-dupes by SimpleFIN id, categorizes via `rules.csv`, flags amount+date lookalikes `!`, warns on stale bank links |
| `demo.sh` + `demo/seed_demo.py` | synthetic demo books (~14 months) plus a staged "this month" feed — rehearse or present the whole workflow with nothing real |
| `rules.csv` / `joint/rules.csv` | `pattern,field,account` categorization rules; first match wins; bare leaves expand to `Expenses:{entity}:<leaf>` |
| `pm_statements_to_beancount.py` | parses the property manager's monthly owner-statement workbooks into per-door income/expense entries offsetting a clearing account |
| `build_full.py` | one-time conversion of the QuickBooks All-Dates journal export into `books/full.beancount` |
| `qb_reports.py` | QuickBooks-format P&L (with Gross Profit / NOI), per-entity "P&L by Business", Current/Fixed Balance Sheet — xlsx/html/pdf; section structure from `classification.json` |
| `qb_compare.py` / `qb_style_reports.py` | line-by-line validation of the books against archived QBO exports (how the history was proven to the penny) |
| `re_metrics.py` | per-property NOI, cap rate (on cost and on `custom "property-value"` marks), cash-on-cash, occupancy |
| `schedule_e.py` | yearly IRS Schedule E (Part I) worksheets per property, for the accountant |
| `books/fava_*.py` + `books/templates/` | Fava extensions (see below) |
| `mcp_beancount.py` | MCP server exposing the books to Claude sessions — see `README-MCP.md` |
| `datagit.sh` | git wrapper for the separate ledger-data repo (`.gitdata`) |
| `tests/` + `run_tests.sh` | engine tests over synthetic fixture ledgers |
| `docs/` | runbook, financial-picture notes, feed/report how-to, original QB tie-out |

### The ledger files (git-ignored data, listed for orientation)

`books/main.beancount` includes: `full.beancount` (QB history),
`feed.beancount` (bank feed), `qb_backfill_2026.beancount` (transactions
recovered from QB's unposted queues), `pm_2026.beancount` (PM statements),
`investments.beancount` (monthly marks → `Equity:…:UnrealizedGains`),
`register_trueup_2026.beancount` (documented corrections, each verified against
bank statements). The joint ledger (`joint/books/`) is deliberately a separate
set of books: the personal ledger shows contributions to the household as one
expense category; the joint ledger shows what the joint money actually bought
and who funded it, with the house, mortgage, and escrow on its balance sheet.

## Conventions

- **Entity as the 2nd account segment**: `Expenses:RentalCo:RepairMaintenance`,
  `Assets:Personal:PersonalChecking`, `Income:Joint:…`. Fava's account filter
  then gives per-entity statements for free.
- Per-property attribution inside an entity rides on posting metadata
  (`business: "100 Main St."`) or transaction tags; `qb_reports.py`
  turns those into by-business columns.
- Cards are `Liabilities`, checking/savings are `Assets`; transfers between own
  accounts are never income.
- PM deposits land in a clearing account; the parsed statement zeroes it out.
  Clearing drift beyond about one month's net = investigate.
- `plugin "beancount.plugins.auto_accounts"` — no `open` directives needed.
- Every manual correction carries a narration explaining *why*, and points at
  the statement that proves it.

## Fava extensions

Four extensions, registered per-ledger via `custom "fava-extension"` directives
in `main.beancount`:

- **TxnReview** (`fava_txn_review.py`) — spreadsheet-style review page over the
  whole journal: checkbox + category autocomplete per row; exact matches apply
  instantly to the feed files, free-text notes queue to `review_queue.json` for
  a later (human or Claude) pass.
- **PnlDrillDown** (`fava_pnl_drilldown.py`) — monthly P&L where every figure
  expands to its transactions.
- **QBReports** (`fava_qb_reports.py`) — the QuickBooks-format statements,
  rendered live with download links.
- **REMetrics** (`fava_re_metrics.py`) — the per-property metrics page.

Two Fava 1.30.x gotchas, learned the hard way: every extension class needs a
one-line template shim at `books/templates/<ClassName>.html` containing
`{{ extension.render() | safe }}`, and Fava auto-reloads *ledger* files but not
extension *code* — restart Fava after editing a `.py`.

## Tests

`./run_tests.sh` runs 32 stdlib-unittest tests of engine behavior (rule matching,
by-business allocation, review-queue helpers) against synthetic fixture ledgers.
Once your books are reconciled, add **golden history tests** that pin known-good
real numbers (yearly net income, reconciled balances at fixed dates) — the
original setup keeps a `tests/test_golden_history.py` for exactly this. If a
golden test fails, the books changed — find out why; never edit the expected
value to make it green.

## Code vs. data: two repos

One working tree, two git repositories. This repo tracks code and docs. A
second repo with its git dir at `.gitdata` (driven by `./datagit.sh`) tracks
only the `*.beancount` ledger files, so financial data never rides along with a
code push. `./datagit.sh snapshot "message"` stages and commits the ledgers;
any other argument passes through to git (`./datagit.sh log --oneline`).

Secrets: `config.json` / `joint/config.json` hold the SimpleFIN access URL — a
long-lived **read-only** bank credential. Both are git-ignored, have never been
in history, and should be rotated at bridge.simplefin.org if ever exposed.

## Adapting this for your own books

Everything Example-specific is data (git-ignored) or clearly-marked constants.
The pipeline itself is generic. To reuse it:

1. **Install**: `pip3 install beancount fava openpyxl` (Python 3.10+;
   `run.sh` installs on first run). Beancount v3 / Fava 1.30.x.
2. **Start a ledger**: create `books/main.beancount` with your `option "title"`,
   `plugin "beancount.plugins.auto_accounts"`, the `custom "fava-extension"`
   lines you want, and `include "feed.beancount"`. (No QuickBooks history
   needed — the feed alone gives you living books from day one.)
3. **Bank feed**: sign up at bridge.simplefin.org (~$15/yr, read-only),
   connect your banks, copy `config.example.json` → `config.json`, then
   `python3 simplefin_to_beancount.py --claim <setup-token>` and `--discover`
   to auto-draft your account map. Check the map: cards → `Liabilities:…`,
   checking/savings → `Assets:…`. Then `./sync.sh` forever after.
4. **Rules**: empty out `rules.csv` and add rows as uncategorized transactions
   appear (`pattern,field,account`). Pick your own entity names for the second
   account segment; set `default_entity` in `config.json`.
5. **Delete or rewrite what doesn't apply**:
   - `pm_statements_to_beancount.py` is written for one property manager's
     Excel statement layout — treat it as a worked example of statement parsing.
   - `re_metrics.py` and `schedule_e.py` have property lists, unit counts, and
     account names as constants at the top — edit them or drop the files.
   - `build_full.py`, `qb_compare.py`, `qb_style_reports.py`, and
     `classification.json` only matter if you're migrating from QuickBooks:
     export your all-dates journal and per-year reports from QBO first, convert,
     then *prove* the conversion line-by-line before trusting it.
   - add a `tests/test_golden_history.py` pinning your own numbers once your
     books are reconciled.
6. **Set up your own data repo**: `git init --separate-git-dir=.gitdata … ` or
   just adapt `datagit.sh`; keep ledgers and credentials out of the code repo
   (the `.gitignore` here already does).

The one philosophical commitment worth keeping: **every balance ties to a bank
statement, and every correction says why.** The tooling exists to make that
cheap.

## History

Sanitized from a working setup that converted a decade of QuickBooks Online
history in 2026 and has run monthly closes since. Entity names, properties,
banks, amounts, and rules in this template are placeholders; the structure,
scripts, and workflow are the real thing. The original books are maintained
partly by Claude sessions via the MCP server (`README-MCP.md`) and the monthly
reconciliation runbook in `docs/`.
