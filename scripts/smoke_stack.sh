#!/usr/bin/env bash
# Start the auth and model service images side by side with a throwaway signing key and demo user,
# then run scripts/smoke_services.py against them. Used by CI; works locally too.
#
#   scripts/smoke_stack.sh AUTH_IMAGE MODEL_IMAGE
#
# The key and password are made fresh on each run and never written to disk. The containers are
# left running (named smoke-auth and smoke-model) so their logs can be read afterwards; the next
# run replaces them.
set -euo pipefail

auth_image="$1"
model_image="$2"
network=smoke-net

docker rm -f smoke-auth smoke-model >/dev/null 2>&1 || true
docker network inspect "$network" >/dev/null 2>&1 || docker network create "$network" >/dev/null

signing_key="$(docker run --rm "$auth_image" readmission-auth gen-key --out -)"
password="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
if [[ -n "${GITHUB_ACTIONS:-}" ]]; then
  echo "::add-mask::${password}"
fi
password_hash="$(printf '%s\n' "$password" | docker run --rm -i "$auth_image" readmission-auth hash-password --stdin)"
demo_users="$(printf '{"smoke": {"password_hash": "%s"}}' "$password_hash")"

docker run -d --name smoke-auth --network "$network" -p 127.0.0.1:8001:8001 \
  -e AUTH_SIGNING_KEY="$signing_key" -e AUTH_DEMO_USERS="$demo_users" \
  "$auth_image" >/dev/null
docker run -d --name smoke-model --network "$network" -p 127.0.0.1:8000:8000 \
  -e AUTH_JWKS_URL=http://smoke-auth:8001/.well-known/jwks.json \
  "$model_image" >/dev/null

SMOKE_USER=smoke SMOKE_PASSWORD="$password" \
  python3 "$(dirname "$0")/smoke_services.py" http://127.0.0.1:8001 http://127.0.0.1:8000
