#!/bin/bash
# Launch Fava (local web UI) on your books.
# NOTE: we use port 8080, NOT 5000 — on macOS the AirPlay Receiver squats on
# port 5000 and returns a bogus "403 Access denied" page. 8080 avoids that.
cd "$(dirname "$0")"
command -v fava >/dev/null || { echo "Installing beancount + fava (one time)..."; pip3 install --quiet beancount fava; }
python3 -c "import openpyxl" 2>/dev/null || { echo "Installing openpyxl (for Excel report downloads)..."; pip3 install --quiet openpyxl; }
PORT="${1:-8080}"
echo "Fava starting → http://localhost:$PORT   (Ctrl-C to stop)"
LEDGERS=(books/main.beancount)
if [ -s joint/config.json ]; then LEDGERS+=(joint/books/main.beancount); fi
fava -p "$PORT" "${LEDGERS[@]}"
