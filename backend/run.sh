#!/usr/bin/env bash
# Serve the backend over HTTPS on :3000 — required because the Enable Banking
# application's registered redirect URL is https://localhost:3000/api/enablebanking/callback
cd "$(dirname "$0")"
exec .venv/bin/uvicorn app.main:app \
  --port 3000 \
  --ssl-keyfile data/certs/localhost-key.pem \
  --ssl-certfile data/certs/localhost.pem \
  "$@"
