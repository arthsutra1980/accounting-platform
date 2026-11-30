#!/usr/bin/env bash
# Railway: run the API and the RQ worker in one container. They share the
# /data volume, which holds the uploaded originals (storage_backend=local).
# If either process exits, stop the other and exit non-zero so Railway restarts
# the container. On SIGTERM (redeploy), forward it: the worker finishes its job.
set -u

python -m app.worker &
WORKER=$!
uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" &
API=$!

trap 'kill -TERM "$WORKER" "$API" 2>/dev/null; wait; exit 0' TERM INT

wait -n "$WORKER" "$API"
echo "railway-start: a process exited; stopping the other" >&2
kill -TERM "$WORKER" "$API" 2>/dev/null
wait
exit 1
