"""Shim: reuse the main books' Transaction Review extension for the joint ledger.

Fava resolves extension modules relative to the ledger file's directory; the
real implementation (and its template) lives in books/fava_txn_review.py. The
extension detects which ledger it serves from the ledger file path.
"""
import importlib.util
import os
import sys

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir, os.pardir))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
_SRC = os.path.join(_ROOT, "books", "fava_txn_review.py")

_loaded = sys.modules.get("fava_txn_review")
if _loaded is not None and getattr(_loaded, "__file__", "") == _SRC:
    TxnReview = _loaded.TxnReview
else:
    _spec = importlib.util.spec_from_file_location("_zb_fava_txn_review", _SRC)
    _mod = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_mod)
    TxnReview = _mod.TxnReview
