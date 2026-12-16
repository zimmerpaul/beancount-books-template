#!/usr/bin/env python3
"""Seed the template with DEMO BOOKS: ~14 months of synthetic, deterministic,
obviously-fake financial activity, so you can browse Fava and rehearse the
monthly workflow before connecting anything real.

    ./demo.sh          (or: python3 demo/seed_demo.py)

Writes (all git-ignored data):
    books/main.beancount        the demo ledger root (marked DEMO BOOKS)
    books/opening.beancount     opening balances + fixed assets
    books/feed.beancount        13 months of "bank feed" activity (with sfids)
    books/pm_<year>.beancount   property-manager owner statements, per door
    books/investments.beancount monthly brokerage marks (pad + balance)
    demo/demo_feed.json         a pending "this month" SimpleFIN-shaped feed
    config.json                 demo config (ONLY if missing, or already demo)

Dates are generated relative to today, so the demo always looks current:
re-run it the morning you present and "this month" is genuinely this month.
Everything is deterministic apart from the calendar anchor.

The pending feed is the live part of the demo: after seeding, `./sync.sh`
pulls it (no network, no credentials), auto-categorizes by rules.csv, flags a
planted duplicate with `!`, and leaves a few transactions uncategorized for
the Transaction Review page.

SAFETY: refuses to run if books/main.beancount exists without the DEMO BOOKS
marker, so it can never overwrite real books.
"""
import json
import os
import random
import sys
import time
from datetime import date, datetime, timedelta, timezone

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOOKS = os.path.join(HERE, "books")
DEMO_DIR = os.path.join(HERE, "demo")
MARKER = ";; DEMO BOOKS"

# ---------------------------------------------------------------- accounts
CHK_P = "Assets:Personal:PersonalChecking"
CARD = "Liabilities:Personal:RewardsCard"
CHK_R = "Assets:RentalCo:OperatingChecking"
CHK_S = "Assets:SideBiz:SideBizChecking"
BROKER = "Assets:Personal:Brokerage"
CLEARING = "Assets:RentalCo:PMClearing"

SF_ACCOUNTS = {  # simplefin id -> (ledger account, display name, org)
    "demo_pchk": (CHK_P, "Personal Checking", "Example Bank"),
    "demo_card": (CARD, "Rewards Card", "Example Card Co"),
    "demo_rchk": (CHK_R, "RentalCo Operating Checking", "Example Bank"),
    "demo_schk": (CHK_S, "SideBiz Checking", "Example Bank"),
}

# property, tag, scheduled monthly rent, units  (matches re_metrics.py)
PROPS = [("100 Main St.", "100-main", 5000.0, 4),
         ("102 Main St.", "102-main", 5000.0, 4),
         ("200 Oak Ave", "200-oak", 7500.0, 5)]

rng = random.Random(20260101)  # deterministic amounts; only the calendar moves


def add_months(d, n):
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    return date(y, m + 1, 1)


def month_end(first):
    return add_months(first, 1) - timedelta(days=1)


def money(x):
    return round(x + 1e-9, 2)


class Seeder:
    def __init__(self):
        self.today = date.today()
        self.m0 = self.today.replace(day=1)          # first of current month
        self.start = add_months(self.m0, -13)        # 13 full seeded months
        self.months = [add_months(self.start, i) for i in range(13)]
        self.feed = []          # (date, flag, payee, desc, acct, amt, cat)
        self.pm = {}            # year -> [text blocks]
        self.pm_net = {}        # month-first-day -> net owner disbursement
        self.marks = []         # (month_end, value)
        self._sfid = 0

    def tx(self, d, payee, desc, acct, amt, cat):
        self.feed.append((d, payee, desc, acct, money(amt), cat))

    # ------------------------------------------------------------ months
    def seed_month(self, i, m):
        rent_day = min(1, 28)
        # --- Personal: income + fixed costs
        self.tx(m, "Acme Corp", "ACME CORP DES:PAYROLL PPD ID 9000012345",
                CHK_P, 4312.57, "Income:Personal:SalaryIncome")
        self.tx(m.replace(day=15), "Acme Corp", "ACME CORP DES:PAYROLL PPD ID 9000012345",
                CHK_P, 4312.57, "Income:Personal:SalaryIncome")
        self.tx(m.replace(day=rent_day), "Apartment Rental LLC", "APARTMENT RENTAL LLC DES:RENT",
                CHK_P, -2900.00, "Expenses:Personal:RentOrLease")
        self.tx(m.replace(day=3), "Blue Shield", "BLUE SHIELD DES:INS PREM",
                CHK_P, -512.40, "Expenses:Personal:Insurance:Health")
        self.tx(m.replace(day=18), "City Utilities", "CITY UTILITIES DES:BILLPAY",
                CHK_P, -money(rng.uniform(112, 164)), "Expenses:Personal:Utilities")
        self.tx(m.replace(day=20), "Vanguard", "VANGUARD BUY DES:INVESTMENT",
                CHK_P, -1000.00, BROKER)
        self.contrib += 1000.00

        # --- Personal: card spend
        spend = 0.0
        def card(day, payee, desc, amt, cat):
            nonlocal spend
            self.tx(m.replace(day=day), payee, desc, CARD, -amt, cat)
            spend += amt
        for _ in range(rng.randint(6, 8)):
            p = rng.choice([("Trader Joe's", "TRADER JOES #112"), ("Safeway", "SAFEWAY STORE 1482")])
            card(rng.randint(1, 28), p[0], p[1], money(rng.uniform(28, 155)),
                 "Expenses:Personal:GroceriesDrugstores")
        for _ in range(2):
            card(rng.randint(2, 27), "Shell Oil", "SHELL OIL 57444221",
                 money(rng.uniform(42, 68)), "Expenses:Personal:AutoExpense")
        card(11, "Netflix", "NETFLIX.COM", 15.49, "Expenses:Personal:DuesSubscriptions")
        card(8, "Comcast", "COMCAST CABLE COMM", 89.99, "Expenses:Personal:Utilities")
        for _ in range(rng.randint(2, 3)):
            card(rng.randint(1, 28), "Amazon", "AMAZON MKTPL*2246",
                 money(rng.uniform(14, 130)), "Expenses:Personal:AmazonPaypal")
        for _ in range(2):
            card(rng.randint(1, 28), "Chipotle", "CHIPOTLE 2208",
                 money(rng.uniform(12, 34)), "Expenses:Personal:Meals")
        if rng.random() < 0.4:
            card(rng.randint(2, 27), "Home Depot", "HOME DEPOT #0441",
                 money(rng.uniform(25, 180)), "Expenses:Personal:RepairMaintenance")
        # pay LAST month's card balance on the 25th (both legs -> Transfers)
        if self.card_prev > 0:
            self.tx(m.replace(day=25), "Example Card Co", "PAYMENT TO REWARDS CARD",
                    CHK_P, -self.card_prev, "Equity:Personal:Transfers")
            self.tx(m.replace(day=25), "Example Card Co", "ONLINE PAYMENT RECEIVED THANK YOU",
                    CARD, self.card_prev, "Equity:Personal:Transfers")
        self.card_prev = money(spend)

        # --- RentalCo: PM owner statement (per door) + deposit of last month's net
        net = self.pm_month(m)
        self.pm_net[m] = net
        if i > 0:
            prev = self.pm_net[add_months(m, -1)]
            self.tx(m.replace(day=3), "Rent Portal", "RENT PORTAL FUNDING INDN:RENTAL HOLDINGS",
                    CHK_R, prev, CLEARING)
        self.tx(month_end(m), "Example Bank", "INTEREST EARNED",
                CHK_R, money(rng.uniform(2.1, 4.4)), "Income:RentalCo:InterestIncome")
        if m.month in (4, 10):
            self.tx(m.replace(day=10), "County Tax Collector", "COUNTY TAX COLL SECURED PROP",
                    CHK_R, -6850.00, "Expenses:RentalCo:PropertyTaxes")
        if m.month == 6:
            self.tx(m.replace(day=14), "Acme Insurance", "ACME INSURANCE PREM RENTAL POLICY",
                    CHK_R, -4980.00, "Expenses:RentalCo:Insurance:Homeowners")
        if m.month in (3, 6, 9, 12):
            self.tx(m.replace(day=24), "Rental Holdings LLC", "OWNER DISTRIBUTION TRANSFER",
                    CHK_R, -30000.00, "Equity:RentalCo:Distributions")
            self.tx(m.replace(day=24), "Rental Holdings LLC", "OWNER DISTRIBUTION TRANSFER",
                    CHK_P, 30000.00, "Equity:Personal:Distributions")
            self.tx(m.replace(day=27), "Vanguard", "VANGUARD BUY DES:INVESTMENT",
                    CHK_P, -25000.00, BROKER)
            self.contrib += 25000.00

        # --- SideBiz
        self.tx(m.replace(day=4), "GitHub", "GITHUB INC", CHK_S, -49.00,
                "Expenses:SideBiz:DuesSubscriptions")
        if m.month in (1, 4, 7, 10):
            self.tx(m.replace(day=12), "Client Co", "CLIENT PAYMENT ACH CONSULTING SVCS",
                    CHK_S, 6500.00, "Income:SideBiz:SideBizIncome")
        if m.month == 2:
            self.tx(m.replace(day=9), "Secretary of State", "STATE FILING FEE ANNUAL REPORT",
                    CHK_S, -800.00, "Expenses:SideBiz:LicensesFees")

        # --- Investments: month-end mark (contributions + market drift)
        drift = self.value * rng.uniform(-0.018, 0.032)
        if abs(drift) < 1:
            drift = 137.00
        self.value = money(self.value + self.contrib + drift)
        self.contrib = 0.0
        self.marks.append((month_end(m), self.value))

    def pm_month(self, m):
        """One owner-statement month: per-door rent minus itemized expenses,
        net to the clearing account. Returns the net disbursement."""
        lines = self.pm.setdefault(m.year, [])
        total_net = 0.0
        stmt_day = min(month_end(m).day, 28)
        for prop, tag, sched, units in PROPS:
            rent = sched
            if rng.random() < 0.06:  # a vacant unit that month
                rent = money(sched * (units - 1) / units)
            exp = [("Mgmt fee 8%", "CommissionsFees", money(rent * 0.08))]
            for _ in range(rng.randint(0, 2)):
                kind = rng.choice([
                    ("Plumbing repair", "RepairMaintenance", (85, 420)),
                    ("Appliance service", "RepairMaintenance", (95, 520)),
                    ("Landscaping", "Gardening", (110, 240)),
                    ("Pest control", "PestControl", (90, 140)),
                    ("Water/garbage", "Utilities", (180, 340)),
                ])
                exp.append((kind[0], kind[1], money(rng.uniform(*kind[2]))))
            net = money(rent - sum(a for _, _, a in exp))
            total_net += net
            lines.append("\n".join(
                [f'{m.replace(day=stmt_day)} * "Property Manager" "{prop} — {m.strftime("%B")}" #{tag}',
                 f'  {"Income:RentalCo:Rents":44} {-rent:>12.2f} USD'] +
                [f'  {"Expenses:RentalCo:" + cat:44} {amt:>12.2f} USD' for _, cat, amt in exp] +
                [f'  {CLEARING:44} {net:>12.2f} USD']))
        return money(total_net)

    # ------------------------------------------------------------ outputs
    def write_books(self):
        os.makedirs(BOOKS, exist_ok=True)
        start = self.start

        main = [MARKER + " — synthetic data generated by demo/seed_demo.py. Nothing here is real.",
                ";; Regenerate anytime with ./demo.sh ; delete books/*.beancount to start real books.",
                'option "title" "Example Books (DEMO)"',
                'option "operating_currency" "USD"',
                'plugin "beancount.plugins.auto_accounts"',
                "",
                f'{start} custom "fava-extension" "fava_qb_reports"',
                f'{start} custom "fava-extension" "fava_pnl_drilldown"',
                f'{start} custom "fava-extension" "fava_re_metrics"',
                f'{start} custom "fava-extension" "fava_txn_review"',
                "",
                f'{start} custom "property-value" "100 Main St." 1050000 USD',
                f'{start} custom "property-value" "102 Main St." 1010000 USD',
                f'{start} custom "property-value" "200 Oak Ave" 1375000 USD',
                "",
                'include "opening.beancount"',
                'include "feed.beancount"']
        for y in sorted(self.pm):
            main.append(f'include "pm_{y}.beancount"')
        main.append('include "investments.beancount"')
        open(os.path.join(BOOKS, "main.beancount"), "w").write("\n".join(main) + "\n")

        fixed = [("Assets:RentalCo:BuildingRentalCo", 1150000.00),
                 ("Assets:RentalCo:LandRentalCo", 350000.00),
                 ("Assets:RentalCo:LeaseholdImprovements100MainSt", 42000.00),
                 ("Assets:RentalCo:LeaseholdImprovements102MainSt", 36500.00),
                 ("Assets:RentalCo:200OakAve", 980000.00),
                 ("Assets:RentalCo:LeaseholdImprovements200Oak", 61250.00),
                 ("Assets:RentalCo:FixedAssetFurniture200OakAve", 18400.00)]
        cash = [(CHK_P, 12400.00), (CHK_R, 8250.00), (CHK_S, 5100.00),
                (BROKER, 52000.00), (CARD, -1850.00)]
        op = [MARKER + " — opening balances (synthetic)", "",
              f'{start} * "Opening balances" "Demo opening balances, as a statement-proven start"']
        for a, v in cash + fixed:
            op.append(f'  {a:50} {v:>14.2f} USD')
        op.append("  Equity:OpeningBalances")
        open(os.path.join(BOOKS, "opening.beancount"), "w").write("\n".join(op) + "\n\n")

        self.feed.sort(key=lambda r: r[0])
        blocks = [MARKER + " — synthetic bank-feed history (what ./sync.sh would have appended)"]
        for d, payee, desc, acct, amt, cat in self.feed:
            self._sfid += 1
            blocks.append("\n".join([f'{d} * "{payee}" "{desc}"',
                                     f'  sfid: "demo-{self._sfid:06d}"',
                                     f'  {acct:50} {amt:>12.2f} USD',
                                     f'  {cat}']))
        open(os.path.join(BOOKS, "feed.beancount"), "w").write("\n\n".join(blocks) + "\n\n")

        for y, lines in self.pm.items():
            head = (MARKER + f" — property-manager owner statements {y} (synthetic)\n"
                    ";; Net owner disbursement offsets " + CLEARING + ", which the\n"
                    ";; bank feed's RENT PORTAL deposits also hit; the two net to zero.\n\n")
            open(os.path.join(BOOKS, f"pm_{y}.beancount"), "w").write(head + "\n\n".join(lines) + "\n\n")

        inv = [MARKER + " — monthly brokerage marks (synthetic)",
               ";; pattern: month-end pad + first-of-next balance; real flows are transfers in the feed", ""]
        for mend, val in self.marks:
            inv += [f"{mend} pad {BROKER} Equity:Personal:UnrealizedGains",
                    f"{mend + timedelta(days=1)} balance {BROKER} {val:.2f} USD", ""]
        open(os.path.join(BOOKS, "investments.beancount"), "w").write("\n".join(inv))

    def write_demo_feed(self):
        """A SimpleFIN-shaped payload for THIS month, pulled live by ./sync.sh:
        mostly rule-categorized, one planted duplicate, a few unknowns."""
        def ts(d):
            return int(datetime(d.year, d.month, d.day, 12, tzinfo=timezone.utc).timestamp())
        m0 = self.m0
        txns = {k: [] for k in SF_ACCOUNTS}
        n = [0]

        def add(acct_id, day, amount, desc, payee):
            if m0.replace(day=day) > self.today:
                return  # don't deliver the future
            n[0] += 1
            txns[acct_id].append({"id": f"live-{n[0]:04d}", "posted": ts(m0.replace(day=day)),
                                  "amount": f"{amount:.2f}", "description": desc, "payee": payee})

        add("demo_pchk", 1, 4312.57, "ACME CORP DES:PAYROLL PPD ID 9000012345", "Acme Corp")
        add("demo_pchk", 1, -2900.00, "APARTMENT RENTAL LLC DES:RENT", "Apartment Rental LLC")
        add("demo_pchk", 3, -512.40, "BLUE SHIELD DES:INS PREM", "Blue Shield")
        add("demo_pchk", 15, 4312.57, "ACME CORP DES:PAYROLL PPD ID 9000012345", "Acme Corp")
        add("demo_pchk", 18, -138.70, "CITY UTILITIES DES:BILLPAY", "City Utilities")
        add("demo_pchk", 20, -1000.00, "VANGUARD BUY DES:INVESTMENT", "Vanguard")
        add("demo_card", 2, -18.50, "SUNRISE BAKERY", "Sunrise Bakery")                 # unknown
        add("demo_card", 5, -96.40, "TRADER JOES #112", "Trader Joe's")
        add("demo_card", 6, -240.00, "RIVERTOWN VET CLINIC", "Rivertown Vet Clinic")    # unknown
        add("demo_card", 8, -89.99, "COMCAST CABLE COMM", "Comcast")
        add("demo_card", 9, -54.12, "SHELL OIL 57444221", "Shell Oil")
        add("demo_card", 11, -15.49, "NETFLIX.COM", "Netflix")
        add("demo_card", 12, -61.33, "SAFEWAY STORE 1482", "Safeway")
        add("demo_card", 13, -27.80, "CHIPOTLE 2208", "Chipotle")
        add("demo_card", 14, -88.90, "AMAZON MKTPL*2246", "Amazon")
        # RentalCo: last month's PM net lands (clears the clearing account), the
        # planted duplicate (same account+amount as a seeded entry 2 days before
        # the 1st -> the dup-guard flags it with ! for review), one unknown.
        last_net = self.pm_net[add_months(m0, -1)]
        add("demo_rchk", 3, last_net, "RENT PORTAL FUNDING INDN:RENTAL HOLDINGS", "Rent Portal")
        add("demo_rchk", 1, -850.00, "ACME AWNING CO REPAIR", "Acme Awning Co")         # duplicate
        add("demo_rchk", 4, -425.00, "PEAK SNOW REMOVAL", "Peak Snow Removal")          # unknown
        add("demo_schk", 4, -49.00, "GITHUB INC", "GitHub")

        now = int(time.time())
        payload = {"errors": [], "accounts": [
            {"id": aid, "name": name, "org": {"name": org}, "balance": bal,
             "balance-date": now, "transactions": txns[aid]}
            for (aid, (_, name, org)), bal in zip(SF_ACCOUNTS.items(),
                                                  ["64230.11", "-612.52", "55890.77", "27903.00"])]}
        os.makedirs(DEMO_DIR, exist_ok=True)
        json.dump(payload, open(os.path.join(DEMO_DIR, "demo_feed.json"), "w"), indent=1)

    def write_config(self):
        cfg_path = os.path.join(HERE, "config.json")
        if os.path.exists(cfg_path):
            try:
                cur = json.load(open(cfg_path))
            except Exception:
                cur = {}
            if cur.get("demo") is not True:
                print("  config.json exists and is not a demo config — leaving it alone.")
                return
        json.dump({"demo": True, "default_entity": "Personal",
                   "account_map": {aid: acct for aid, (acct, _, _) in SF_ACCOUNTS.items()}},
                  open(cfg_path, "w"), indent=2)

    def run(self):
        mainp = os.path.join(BOOKS, "main.beancount")
        if os.path.exists(mainp) and MARKER not in open(mainp).read(2000):
            sys.exit("REFUSING: books/main.beancount exists and is not demo books.\n"
                     "Move your real books aside first if you truly want the demo here.")
        self.card_prev = 0.0
        self.contrib = 0.0
        self.value = 52000.00
        for i, m in enumerate(self.months):
            self.seed_month(i, m)
        # seeded twin of the planted duplicate: 2 days before this month began
        self.tx(self.m0 - timedelta(days=2), "Acme Awning Co", "ACME AWNING CO REPAIR",
                CHK_R, -850.00, "Expenses:RentalCo:RepairMaintenance")
        self.write_books()
        self.write_demo_feed()
        self.write_config()
        print(f"Demo books seeded: {len(self.feed)} feed transactions, "
              f"{sum(len(v) for v in self.pm.values())} owner-statement blocks, "
              f"{len(self.marks)} investment marks "
              f"({self.start} through {month_end(add_months(self.m0, -1))}).")
        print("A pending 'this month' feed is staged in demo/demo_feed.json.")
        print("\nNext:  ./run.sh   then, live in front of your audience:  ./sync.sh")


if __name__ == "__main__":
    Seeder().run()
