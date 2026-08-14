#!/bin/bash
# Sync the joint the bank account into the joint ledger.
cd "$(dirname "$0")"
python3 ../simplefin_to_beancount.py --config config.json --feed books/feed.beancount --rules rules.csv "$@"
