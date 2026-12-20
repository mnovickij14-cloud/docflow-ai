#!/bin/zsh
set -e
cd "$(dirname "$0")"
if ! [[ -x .venv/bin/python ]]; then
  echo "Спочатку створіть .venv та встановіть залежності з requirements.txt."
  exit 1
fi
echo "DocFlow AI: http://127.0.0.1:8010/"
exec .venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8010
