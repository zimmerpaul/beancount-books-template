"""Fava extension: Property Metrics — per-property real-estate KPIs by year.

Declared in main.beancount via:
    2015-01-01 custom "fava-extension" "fava_re_metrics"

Shows NOI, cap rate, cash-on-cash, opex ratio, occupancy and friends for
1111 / 102 Main St. and 200 Oak Ave, computed from the by-business
P&L (re_metrics.py). Set the Fava time filter to a year (e.g. 2025) to pick
the detail year; below the detail table an all-years trend is shown.

Market values: add directives like
    2026-01-01 custom "property-value" "200 Oak Ave" 1250000 USD
to main.beancount and cap-on-market appears automatically.
"""
import datetime as dt
import os, sys

from fava.ext import FavaExtensionBase, extension_endpoint

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import re_metrics as rm


def _money(v):
    return f"{float(v):,.0f}" if v is not None else "—"


def _pct(v):
    return f"{float(v) * 100:.1f}%" if v is not None else "—"


class REMetrics(FavaExtensionBase):
    report_title = "Property Metrics"
    has_js_module = False

    def _detail_year(self):
        try:
            from flask import g
            dr = getattr(g.filtered, "date_range", None)
            if dr is not None:
                return dr.begin.year
        except Exception:
            pass
        return rm.all_years(self.ledger.all_entries)[-1]

    def _csv_rows(self, year):
        r = rm.year_metrics(year, entries=self.ledger.all_entries,
                            ents_for_period=self.ledger.all_entries)
        head = ["metric"] + rm.PROPS + ["Portfolio"]
        rows = [head]
        d = r["rows"]
        tot = lambda k: sum(d[p][k] for p in rm.PROPS if d[p][k] is not None)
        spec = [
            ("Units", "units", str, sum(d[p]["units"] for p in rm.PROPS)),
            ("Rent collected", "rent", _money, tot("rent")),
            ("Other income", "other_income", _money, tot("other_income")),
            ("OpEx (direct)", "opex_direct", _money, tot("opex_direct")),
            ("OpEx (entity alloc)", "opex_alloc", _money, tot("opex_alloc")),
            ("NOI", "noi", _money, tot("noi")),
            ("NOI annualized", "noi_ann", _money, tot("noi_ann")),
        ]
        for label, key, fmt, total in spec:
            rows.append([label] + [fmt(d[p][key]) for p in rm.PROPS] +
                        [fmt(total) if not isinstance(total, str) else total])
        return rows

    @extension_endpoint("download_csv", ["GET"])
    def download_csv(self):
        import csv, io
        from flask import send_file
        year = self._detail_year()
        buf = io.StringIO()
        csv.writer(buf).writerows(self._csv_rows(year))
        return send_file(io.BytesIO(buf.getvalue().encode()), as_attachment=True,
                         download_name=f"property_metrics_{year}.csv", mimetype="text/csv")

    def render(self):
        ents = self.ledger.all_entries
        year = self._detail_year()
        r = rm.year_metrics(year, entries=ents, ents_for_period=ents)
        d = r["rows"]
        P = rm.PROPS

        def tot(k):
            vals = [d[p][k] for p in P if d[p][k] is not None]
            return sum(vals) if vals else None

        noi_ann_t, basis_t = tot("noi_ann"), tot("cost_basis")
        mv_all = all(d[p]["market_value"] for p in P)
        mv_t = tot("market_value") if mv_all else None
        cf_t = tot("cash_flow_ann")

        ann_note = (f" <span class='warn'>(YTD through month {r['months']}, "
                    f"annualized ×12/{r['months']})</span>") if r["annualized"] else ""

        def row(label, key, fmt, total=None, cls=""):
            cells = "".join(f"<td class='num'>{fmt(d[p][key])}</td>" for p in P)
            t = f"<td class='num'>{total}</td>" if total is not None else "<td class='num'>—</td>"
            return f"<tr class='{cls}'><td>{label}</td>{cells}{t}</tr>"

        h = [f"<h1>Property Metrics — {year}{ann_note}</h1>"]
        h.append("<table><thead><tr><th></th>" +
                 "".join(f"<th class='num'>{p}</th>" for p in P) +
                 "<th class='num'>Portfolio</th></tr></thead><tbody>")
        h.append(row("Units", "units", lambda v: str(v), str(sum(d[p]['units'] for p in P))))
        h.append(row("Rent collected", "rent", _money, _money(tot("rent"))))
        h.append(row("Other income", "other_income", _money, _money(tot("other_income"))))
        h.append(row("Economic occupancy", "occupancy", _pct,
                     _pct((tot("rent") / (sum(rm.SCHEDULED_2026.values()) * r["months"]))
                          if year >= 2026 else None)))
        h.append(row("OpEx — direct", "opex_direct", _money, _money(tot("opex_direct"))))
        h.append(row("OpEx — entity allocation", "opex_alloc", _money, _money(tot("opex_alloc"))))
        h.append(row("OpEx ratio", "opex_ratio", _pct,
                     _pct((tot("opex_direct") + tot("opex_alloc")) /
                          (tot("rent") + tot("other_income")))))
        h.append(row("<b>NOI</b>", "noi", _money, f"<b>{_money(tot('noi'))}</b>", "tot"))
        h.append(row("NOI (annualized)", "noi_ann", _money, _money(noi_ann_t)))
        h.append(row("NOI / unit / month", "noi_per_unit_mo", _money, ""))
        h.append(row("Cash flow (after financing costs, ann.)", "cash_flow_ann", _money, _money(cf_t)))
        h.append(row("Cost basis (books)", "cost_basis", _money, _money(basis_t)))
        h.append(row("<b>Cap rate on cost</b>", "cap_on_cost", _pct,
                     f"<b>{_pct(noi_ann_t / basis_t if basis_t else None)}</b>", "tot"))
        h.append(row("Market value (directive)", "market_value", _money,
                     _money(mv_t) if mv_t else "—"))
        h.append(row("<b>Cap rate on market</b>", "cap_on_market", _pct,
                     f"<b>{_pct(noi_ann_t / mv_t) if mv_t else '—'}</b>", "tot"))
        h.append(row("Cash-on-cash (unlevered, on cost)", "coc", _pct,
                     _pct(cf_t / basis_t if basis_t else None)))
        h.append("</tbody></table>")

        # all-years trend
        h.append("<h2>NOI & cap-on-cost by year</h2>")
        h.append("<table><thead><tr><th>Year</th>" +
                 "".join(f"<th class='num' colspan='2'>{p}</th>" for p in P) +
                 "<th class='num' colspan='2'>Portfolio</th></tr>"
                 "<tr><th></th>" + "<th class='num'>NOI</th><th class='num'>cap</th>" * 4 +
                 "</tr></thead><tbody>")
        for y in rm.all_years(ents):
            ry = rm.year_metrics(y, entries=ents, ents_for_period=ents)
            cells = ""
            noi_sum = basis_sum = 0
            for p in P:
                dy = ry["rows"][p]
                noi_sum += dy["noi_ann"]; basis_sum += dy["cost_basis"]
                cells += (f"<td class='num'>{_money(dy['noi_ann'])}</td>"
                          f"<td class='num'>{_pct(dy['cap_on_cost'])}</td>")
            mark = "*" if ry["annualized"] else ""
            h.append(f"<tr><td>{y}{mark}</td>{cells}"
                     f"<td class='num'>{_money(noi_sum)}</td>"
                     f"<td class='num'>{_pct(noi_sum / basis_sum if basis_sum else None)}</td></tr>")
        h.append("</tbody></table>")
        h.append("<p class='foot'>* current year annualized from YTD. "
                 "Shared 100/102 costs split 50/50; entity-level LLC costs allocated "
                 "pro-rata by rent. NOI excludes financing costs (interest, card/finance "
                 "charges); cash flow includes them. Properties are unlevered, so "
                 "cash-on-cash on cost tracks cap-on-cost. Cost basis = building + land "
                 "(split 50/50 between 100/102) + improvements + furniture from the books. "
                 "Occupancy = rent collected ÷ scheduled rent (2026 the rent portal coupons); "
                 "&gt;100% means collections above schedule. Add market values with "
                 "<code>custom \"property-value\"</code> directives for market cap rates.</p>")

        from flask import request
        qs = request.query_string.decode()
        btn = ('display:inline-block;padding:6px 14px;border:1px solid #2b6cb0;'
               'border-radius:5px;text-decoration:none;font-weight:600;margin:6px 0 14px')
        dl = f'<a data-remote href="download_csv{"?" + qs if qs else ""}" style="{btn}">⬇ CSV ({year})</a>'

        css = """
        .rem table{border-collapse:collapse;margin:0 0 1.5em;font-size:.93em}
        .rem td,.rem th{padding:5px 12px;border-bottom:1px solid var(--table-border,#eee);text-align:left}
        .rem th.num,.rem td.num{text-align:right;font-family:var(--font-family-monospaced,monospace)}
        .rem tr.tot td{border-top:1.5px solid var(--text-color,#333);font-weight:600}
        .rem h1{font-size:1.25em}.rem h2{font-size:1.05em;margin-top:1.2em}
        .rem .warn{color:#b7791f;font-size:.75em;font-weight:400}
        .rem .foot{color:var(--text-color-lighter,#888);font-size:.82em;max-width:900px}
        """
        return f"<style>{css}</style><div class='rem'>{dl}{''.join(h)}</div>"
