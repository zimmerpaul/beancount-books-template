"""Fava extension: QuickBooks-format statements as a live report inside Fava.

Declared in main.beancount via:
    2015-01-01 custom "fava-extension" "fava_qb_reports"

Adds a "QB Reports" entry to Fava's sidebar rendering the same four sections as
qb_reports.py (P&L with Gross Profit / Net Operating Income, P&L by Business,
Rental Holdings by Property, QB-style Balance Sheet) — computed live from the
ledger and honoring Fava's time filter (type e.g. 2025 or 2026-04 - 2026-06 in
the filter bar and the whole report re-renders for that period).
"""
import datetime as dt
import os, sys

from fava.ext import FavaExtensionBase, extension_endpoint

# qb_reports.py lives in the project root, one level above books/
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import qb_reports as qr  # loads the ledger once for section maps; report uses Fava's entries


class QBReports(FavaExtensionBase):
    report_title = "QB Reports"
    has_js_module = False

    def _period(self):
        """(start, end, label, entries) honoring Fava's time filter (Fava >= 1.27 date_range)."""
        begin = end_ex = None
        try:
            from flask import g
            dr = getattr(g.filtered, "date_range", None)
            if dr is not None:
                begin, end_ex = dr.begin, dr.end   # end is exclusive
        except Exception:
            pass
        entries = self.ledger.all_entries
        if begin and end_ex:
            end = end_ex - dt.timedelta(days=1)
            if (begin.month, begin.day) == (1, 1) and (end.month, end.day) == (12, 31) and begin.year == end.year:
                label = str(begin.year)
            else:
                label = f"{begin} to {end}"
            return begin, end, label, entries
        return None, None, "All Dates", entries

    @extension_endpoint("download", ["GET"])
    def download(self):
        """Stream the current filter period's reports as an Excel workbook."""
        import io
        from flask import send_file, Response
        start, end, label, entries = self._period()
        try:
            wb = qr.build_workbook(start, end, label, ents=entries)
        except ModuleNotFoundError:
            return Response("Excel export needs openpyxl: run  pip3 install openpyxl  "
                            "(or restart via run.sh, which installs it), then retry. "
                            "The CSV download works without it.", mimetype="text/plain")
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in label)
        return send_file(buf, as_attachment=True,
                         download_name=f"books_{safe}.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    @extension_endpoint("download_csv", ["GET"])
    def download_csv(self):
        """Stream the current filter period's reports as a zip of CSVs (stdlib only)."""
        import io
        from flask import send_file
        start, end, label, entries = self._period()
        data = qr.build_csv_zip(start, end, label, ents=entries)
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in label)
        return send_file(io.BytesIO(data), as_attachment=True,
                         download_name=f"books_{safe}_csv.zip",
                         mimetype="application/zip")

    def render(self):
        import urllib.parse
        start, end, label, entries = self._period()
        if start and end:
            if (start.month, start.day) == (1, 1) and (end.month, end.day) == (12, 31):
                timeq = str(start.year) if start.year == end.year else f"{start.year} - {end.year}"
            else:
                timeq = f"{start} - {end}"
        else:
            timeq = ""

        def linker(disp, acct_hint):
            """Row labels become drill-down links into the Transaction Review
            page, filtered to the account (substring match) and the period."""
            params = {"account": acct_hint}
            if timeq:
                params["time"] = timeq
            return f'<a href="../TxnReview/?{urllib.parse.urlencode(params)}">{disp}</a>'

        qr.LINKER = linker
        try:
            body = qr.report_body(start, end, label, ents=entries)
        except Exception as exc:  # never take Fava down with us
            return f'<pre>QB Reports error: {exc}</pre>'
        finally:
            qr.LINKER = None
        from flask import request
        qs = request.query_string.decode()
        btn = ('display:inline-block;padding:6px 14px;border:1px solid #2b6cb0;border-radius:5px;'
               'text-decoration:none;font-weight:600;margin-right:8px')
        q = "?" + qs if qs else ""
        dl = (f'<div style="margin:6px 0 14px">'
              f'<a data-remote href="download{q}" style="{btn}">⬇ Excel ({label})</a>'
              f'<a data-remote href="download_csv{q}" style="{btn}">⬇ CSV ({label})</a></div>')
        body = dl + body
        # scope our styles under .qb-report so Fava's own UI is untouched
        css = qr.CSS.replace("body{", ".qb-report{").replace("\ntable", "\n.qb-report table") \
                    .replace("td,th", ".qb-report td,.qb-report th") \
                    .replace(".num", ".qb-report .num").replace(".ind", ".qb-report .ind") \
                    .replace(".sec", ".qb-report .sec").replace(".sub", ".qb-report .sub") \
                    .replace(".tot", ".qb-report .tot").replace(".grand", ".qb-report .grand") \
                    .replace(".warn", ".qb-report .warn").replace(".foot", ".qb-report .foot") \
                    .replace(".period", ".qb-report .period").replace(".co", ".qb-report .co") \
                    .replace("h1{", ".qb-report h1{").replace("h2{", ".qb-report h2{")
        return f'<style>{css}</style><div class="qb-report">{body}</div>'
