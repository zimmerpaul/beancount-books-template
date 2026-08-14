"""Shared, cached ledger loads for the test suite (loading is slow)."""
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)  # modules assume repo-root cwd

_cache = {}

def main_ledger():
    if "main" not in _cache:
        from beancount import loader
        _cache["main"] = loader.load_file(os.path.join(ROOT, "books", "main.beancount"))
    return _cache["main"]

def joint_ledger():
    if "joint" not in _cache:
        from beancount import loader
        _cache["joint"] = loader.load_file(os.path.join(ROOT, "joint", "books", "main.beancount"))
    return _cache["joint"]
