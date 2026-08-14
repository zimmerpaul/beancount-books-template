# Beancount MCP server — interactive ledger sessions with Claude

`mcp_beancount.py` exposes the Beancount Bookkeeping ledger to Claude as tools, so a
conversation can list uncategorized transactions, categorize them, preview and add
auto-categorization rules, and run queries — directly against the books.

Because the Claude desktop app proxies local MCP servers into cloud Cowork
sessions, these tools work both in local chats **and** in remote sessions (they
appear as `remote-devices > beancount > …`). The monthly reconciliation task can
use them too.

## Install (one time, ~2 minutes)

1. Install the MCP SDK for your Python:

       pip3 install mcp

2. Register the server with the Claude desktop app. Open
   **Settings → Developer → Edit Config** (this opens
   `claude_desktop_config.json`) and add inside `mcpServers`:

       {
         "mcpServers": {
           "beancount": {
             "command": "python3",
             "args": ["/path/to/your/books/mcp_beancount.py"]
           }
         }
       }

   (If `mcpServers` already has entries — e.g. playwright — just add the
   `"beancount"` block alongside them.)

3. Quit and reopen the Claude desktop app.

4. Test: ask Claude *"what's my ledger status?"* or *"list my uncategorized
   transactions"*. You should see it call the `beancount` tools.

## The tools

| Tool | What it does |
|---|---|
| `ledger_status` | bean-check validity, uncategorized count, rule count, PM clearing balance |
| `list_uncategorized` | uncategorized transactions, largest first, with keys |
| `search_transactions` | search by payee/narration text and/or account |
| `categorize_transactions` | set the category for one or more transactions by key (only the category leg changes; bean-check runs after every write) |
| `preview_rule` | dry-run a rule — see exactly what it would match before committing |
| `add_rule` | append a rule to rules.csv (used by every future sync) and optionally apply it to current uncategorized items |
| `list_rules` | browse rules.csv |
| `run_bql` | raw bean-query (BQL) SELECT |
| `balances` | account balances by substring/year |

## Safety properties

- The server only ever rewrites the **category leg** of a transaction — bank
  postings and amounts are untouched, so cash reality can't be corrupted.
- Every write is followed by `bean-check`; the result is reported in the tool
  output.
- Rules added here go into the same `rules.csv` the SimpleFIN puller reads, so
  interactive decisions automatically improve future syncs.
- The server reads/writes only files inside this folder. It has no network
  access and never touches `config.json`'s bank credential.

## Example session

> **You:** Let's go through my uncategorized transactions.
> **Claude:** *(calls `list_uncategorized`)* You have 22. The largest is PayPal
> −$288.53 on Feb 18 from USE Personal checking…
> **You:** That was a garden supplies order — and make anything from that vendor
> go to Gardening in the future.
> **Claude:** *(calls `preview_rule`, shows matches, then `add_rule` with
> apply_to_uncategorized=true)* Done — rule added, 2 transactions recategorized,
> bean-check clean.
