#!/usr/bin/env bash
# Build the portfolio page: Tailwind CSS, then cache-busting ?v=<hash> on local assets.
set -euo pipefail
cd "$(dirname "$0")"
[ -d node_modules ] || npm ci --no-audit --no-fund
npx tailwindcss -i src/input.css -o site/site.css --minify
PYTHON=python3
"$PYTHON" -c "" 2>/dev/null || PYTHON=python   # Git Bash on Windows often has only "python"
"$PYTHON" stamp.py
