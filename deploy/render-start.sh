#!/usr/bin/env bash
set -euo pipefail

: "${PORT:?Render must provide PORT}"
: "${DATABASE_URL:?Set the pooled production Neon URL}"
: "${NEON_PRODUCTION_DIRECT_HOST:?Set the verified direct Neon hostname}"
: "${ALLOWED_MCP_HOSTS:?Set the exact public Render host}"
: "${ALLOWED_WEB_ORIGINS:?Set the canonical HTTPS frontend origin}"
: "${JWT_SECRET:?Configure a private JWT signing key}"
: "${JWT_ISSUER:?Set the production JWT issuer}"
: "${GENIE_PREVIEW_ENCRYPTION_KEY:?Configure a private preview encryption key}"
: "${GEMINI_API_KEY:?Configure the private Gemini key}"
if [[ "${APP_ENV:-}" != "production" ]]; then
  echo "Render startup requires APP_ENV=production." >&2
  exit 1
fi
export MCP_INTERNAL_URL="http://127.0.0.1:${PORT}/mcp"
export ALLOWED_MCP_HOSTS="${ALLOWED_MCP_HOSTS},127.0.0.1:${PORT}"

unset VIRTUAL_ENV
uv run --directory backend --locked --no-dev python -m scripts.production_db --competition-runtime --probe
exec uv run --directory backend --locked --no-dev uvicorn app.main:create_app \
  --factory --host 0.0.0.0 --port "${PORT}" --workers 1 --no-proxy-headers --no-access-log
