"""Shim: reuse the main books' P&L Drill-Down extension for the joint ledger.

Fava resolves extension modules relative to the ledger file's directory, so the
joint ledger needs a module here — but the real implementation (and its
template) lives in books/fava_pnl_drilldown.py. This loads that file and
re-exports its extension class; the template resolves from books/templates/.
"""
import importlib.util
import os
import sys

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir, os.pardir))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
_SRC = os.path.join(_ROOT, "books", "fava_pnl_drilldown.py")

_loaded = sys.modules.get("fava_pnl_drilldown")
if _loaded is not None and getattr(_loaded, "__file__", "") == _SRC:
    # main ledger already imported the real module — reuse it
    PnlDrillDown = _loaded.PnlDrillDown
else:
    _spec = importlib.util.spec_from_file_location("_zb_fava_pnl_drilldown", _SRC)
    _mod = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_mod)
    PnlDrillDown = _mod.PnlDrillDown
