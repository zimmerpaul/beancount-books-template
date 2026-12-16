#!/bin/bash
# Seed DEMO BOOKS: ~14 months of synthetic activity + a pending "this month"
# feed, so you can browse Fava and rehearse the workflow with zero real data.
# Safe: refuses to touch non-demo books. Re-run anytime to reset the demo.
cd "$(dirname "$0")"
command -v fava >/dev/null || { echo "Installing beancount + fava (one time)..."; pip3 install --quiet beancount fava; }
python3 demo/seed_demo.py || exit 1
cat <<'EOF'

Suggested demo walkthrough:
  1. ./run.sh                   -> browse Fava at http://localhost:8080
       Income Statement / Balance Sheet; filter account: RentalCo;
       QB Reports, P&L Drill-Down, RE Metrics, Transaction Review (sidebar).
  2. ./sync.sh                  -> LIVE: pulls this month's pending feed
       - most transactions auto-categorize via rules.csv
       - one is flagged '!' as a possible duplicate (adjudicate it)
       - a few land in Expenses:...:Uncategorized
  3. Transaction Review page    -> categorize the unknowns; tick "+Rule" on
       one to grow rules.csv; watch the clearing account net to zero.
  4. ./demo.sh                  -> reset it all for the next run-through.
EOF
