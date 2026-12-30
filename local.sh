#!/bin/sh
set -eu
umask 077
set -a
. ./.env
set +a
export OMP_THREAD_LIMIT=1 TOKENIZERS_PARALLELISM=false
env -u FOLIO_KEY .venv/bin/python worker.py &
worker=$!
trap 'kill "$worker" 2>/dev/null || true' EXIT
.venv/bin/uvicorn app:app --host 127.0.0.1 --port "${PORT:-8000}" --no-access-log
