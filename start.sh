#!/bin/sh
cd "$(dirname "$0")"
python3 -m pip install -q -r requirements.txt
# The built dashboard ships in frontend/dist. Rebuild only if it is missing and Node is available.
if [ ! -f frontend/dist/index.html ] && command -v npm >/dev/null 2>&1; then
  (cd frontend && npm install --no-audit --no-fund && npm run build)
fi
python3 app.py
