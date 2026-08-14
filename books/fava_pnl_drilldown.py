"""QB-style drill-down P&L report extension for Fava (restored).

Declared in main.beancount via:
    2015-01-01 custom "fava-extension" "fava_pnl_drilldown"

Renders a monthly comparative Profit & Loss with an entity filter
(QuickBooks "class"-style) where every cell links to the underlying
journal entries, filtered to that account + month.
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from flask import request

from beancount.core import data
from fava.ext import FavaExtensionBase

ZERO = Decimal()

MONTH_LABELS = [
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
]


class _Node:
    __slots__ = ("name", "account", "children", "totals")

    def __init__(self, name: str, account: str) -> None:
        self.name = name
        self.account = account
        self.children: dict[str, _Node] = {}
        self.totals: list[Decimal] = [ZERO] * 13  # 12 months + year total


class PnlDrillDown(FavaExtensionBase):
    """Monthly P&L pivot with drill-down links."""

    report_title = "P&L Drill-Down"

    # ------------------------------------------------------------------
    def report_data(self) -> dict:
        txns = [
            e
            for e in self.ledger.all_entries
            if isinstance(e, data.Transaction)
        ]

        years = sorted({t.date.year for t in txns})
        try:
            year = int(request.args.get("year", ""))
        except ValueError:
            year = 0
        if year not in years:
            year = years[-1] if years else 0

        entity = request.args.get("entity", "All")

        DEFUNCT = {"OldBiz"}
        entities = sorted(
            {
                parts[1]
                for t in txns
                for p in t.postings
                for parts in [p.account.split(":")]
                if parts[0] in ("Income", "Expenses") and len(parts) > 1
                and parts[1] not in DEFUNCT
            }
        )
        if entity != "All" and entity not in entities:
            entity = "All"

        # ---- aggregate: (account, month) -> signed sum -----------------
        cells: dict[tuple[str, int], Decimal] = defaultdict(Decimal)
        for t in txns:
            if t.date.year != year:
                continue
            month = t.date.month
            for p in t.postings:
                parts = p.account.split(":")
                if parts[0] not in ("Income", "Expenses"):
                    continue
                if entity != "All" and (len(parts) < 2 or parts[1] != entity):
                    continue
                if p.units is None or p.units.number is None:
                    continue
                cells[(p.account, month)] += p.units.number

        # ---- build account trees --------------------------------------
        roots = {
            "Income": _Node("Income", "Income"),
            "Expenses": _Node("Expenses", "Expenses"),
        }
        for (account, month), amount in cells.items():
            parts = account.split(":")
            node = roots[parts[0]]
            node.totals[month - 1] += amount
            node.totals[12] += amount
            path = parts[0]
            for part in parts[1:]:
                path += ":" + part
                node = node.children.setdefault(part, _Node(part, path))
                node.totals[month - 1] += amount
                node.totals[12] += amount

        def flatten(node: _Node, depth: int, sign: int, out: list) -> None:
            children = sorted(node.children.values(), key=lambda n: n.name)
            out.append(
                {
                    "name": node.name,
                    "account": node.account,
                    "depth": depth,
                    "is_parent": bool(children),
                    "values": [sign * v for v in node.totals],
                }
            )
            for child in children:
                flatten(child, depth + 1, sign, out)

        income_rows: list = []
        expense_rows: list = []
        flatten(roots["Income"], 0, -1, income_rows)
        flatten(roots["Expenses"], 0, 1, expense_rows)

        net = [
            income_rows[0]["values"][i] - expense_rows[0]["values"][i]
            for i in range(13)
        ]

        month_links = [f"{year}-{m:02d}" for m in range(1, 13)] + [str(year)]

        return {
            "years": years,
            "year": year,
            "entities": entities,
            "entity": entity,
            "month_labels": MONTH_LABELS + ["Total"],
            "month_links": month_links,
            "income_rows": income_rows,
            "expense_rows": expense_rows,
            "net": net,
        }
