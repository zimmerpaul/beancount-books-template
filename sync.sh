#!/bin/bash
# Pull new transactions from SimpleFIN into the ledger, then you can refresh Fava.
cd "$(dirname "$0")"
python3 simplefin_to_beancount.py "$@"
