# Using your books: reports in Fava + SimpleFIN feeds

## Part 1 — Reports in Fava that match QuickBooks

Fava is running at **http://localhost:8080**. The left sidebar has everything QB gave you:

| QuickBooks report | Fava equivalent | Where |
|---|---|---|
| Profit and Loss | **Income Statement** | left sidebar |
| Balance Sheet | **Balance Sheet** | left sidebar |
| Trial Balance | **Trial Balance** | left sidebar |
| General Ledger | **Journal**, or click any account name to see its ledger | sidebar / account pages |
| Transaction detail | click any number → drilldown to the transactions behind it | anywhere |

### Setting the period (matches QB's "Report period")

Every report has a **filter bar** at the top. The first box is time. Type things like:

- `2025` → the whole year (matches QB "This year" / a calendar-year report)
- `2024` , `2023` … → any single year
- `2025-01 - 2025-03` → a custom range (Q1 2025)
- leave it **empty** → All Dates (matches the QB all-dates reports we validated)

With the time box empty you get the all-dates report — if you converted from QuickBooks, this is the view to tie out against QB's all-dates P&L and Balance Sheet.

### Reports "by Business" (per entity)

Your QB "Business" tag lives as the **second segment** of every account name (`Income:RentalCo:Rents`, `Expenses:SideBiz:PayrollExpenses`, `Expenses:Personal:Meals`). Two ways to see a single entity:

1. **Just read the tree.** On the Income Statement, income and expenses are already grouped `Income:RentalCo`, `Income:SideBiz`, `Expenses:Personal`, … — expand a branch to see that entity's P&L. No filtering needed.
2. **Filter to one entity.** In the filter bar's account box, type `RentalCo` (or `SideBiz`, `Personal`, `ConsultCo`, `OldBiz`). The whole report narrows to that entity — that's your "P&L by Business" for one business.

Combine both boxes for "Rental Holdings, 2024": time `2024`, account `RentalCo`.

### Two cosmetic differences from QB (numbers still tie)

- QuickBooks splits expenses into **Expenses / COGS / Other Expenses** sections; Fava shows one **Expenses** tree. The totals net identically.
- Beancount reports what's booked (which matched QB's **Cash basis** to the penny for your data). There's no cash/accrual toggle — it just shows the journal, and your journal *is* the cash-basis truth.

### Handy extras QB didn't give you easily

- **Any date range, instantly** — no re-running a report.
- Click **any figure** to see the exact transactions behind it.
- The sidebar has **Balance Sheet over time**, **net worth**, **holdings**, and a **Query** page (BQL) if you ever want a custom report like `SELECT account, sum(position) WHERE year = 2024 AND account ~ 'RentalCo'`.

---

## Part 2 — Setting up SimpleFIN feeds (three commands)

SimpleFIN is the bank-feed source (like Plaid, but built for personal use, ~$15/yr, read-only). One-time setup:

### Step 1 — Get a SimpleFIN Setup Token (their site, ~5 min)

1. Go to **https://bridge.simplefin.org**, create an account, pay the ~$15/yr.
2. Connect your banks/cards there (your banks and cards, …).
3. It gives you a **Setup Token** — a long Base64 string. Copy it.

*(Do this part yourself — it involves your bank logins and payment, which I can't and shouldn't touch.)*

### Step 2 — Claim it and map your accounts (two commands in the `beanbuild` folder)

```bash
python3 simplefin_to_beancount.py --claim <PASTE_YOUR_SETUP_TOKEN>
python3 simplefin_to_beancount.py --discover
```

- `--claim` exchanges the token for an access URL and saves it to `config.json` (that URL holds read-only bank credentials — it stays on your machine, and `config.json` is git-ignored).
- `--discover` lists your real accounts and **auto-drafts the account map**, matching each bank account to the right Beancount account (e.g. Citi → `Liabilities:Personal:RewardsCard`). Open `config.json` and fix any it guessed wrong — especially confirm credit cards map to `Liabilities:…` and checking/savings to `Assets:…`.

### Step 3 — Sync

```bash
./sync.sh
```

Pulls the last 120 days, appends new transactions to `books/feed.beancount`, categorizes them by `rules.csv`, and **de-dupes by SimpleFIN id** so you can run it as often as you like. Refresh Fava and the new activity shows up in your reports. Anything a rule didn't catch lands in `Expenses:<entity>:Uncategorized` — recategorize those right in the feed file or add a rule.

### Keeping it current automatically (optional)

Add a weekly cron on your Mac:

```bash
(crontab -l 2>/dev/null; echo "0 7 * * 1 cd $HOME/path/to/beanbuild && /usr/bin/python3 simplefin_to_beancount.py") | crontab -
```

That syncs every Monday at 7am. (Adjust the path to wherever `beanbuild` lives.)

### Editing categorization rules

`rules.csv` is `pattern,field,account`. Example rows already there:
```
RENT PORTAL FUNDING,description,Income:RentalCo:Rents
COUNTY TAX COLL,description,Expenses:RentalCo:PropertyTaxes
```
Add a row for any merchant you want auto-categorized; the first matching rule wins; manual edits in the feed file always stick.

---

That's the whole loop: **QuickBooks history (validated) + SimpleFIN feed (going forward) → Fava reports**, all local, all yours.
