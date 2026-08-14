#!/bin/bash
# Test suite: pure-logic unit tests over synthetic fixture ledgers.
# Add golden tests pinning your own reconciled history once your books exist.
# Requires only python3 + beancount (+ fava for the TxnReview helper tests).
cd "$(dirname "$0")"
python3 -m unittest discover -s tests -v "$@"
