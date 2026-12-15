#!/usr/bin/env bash
# Make the two secret settings the Render auth service needs, and print them once to paste into
# Render. Nothing is written to disk and nothing is sent anywhere.
#
#   scripts/render_secrets.sh
#
# Needs Docker. Run it from the repository root, on your own machine or in a GitHub Codespace.
# It asks for the demo password twice; use at least 12 characters and keep it somewhere safe.
set -euo pipefail

image=readmission-risk-auth:local
if ! docker image inspect "$image" >/dev/null 2>&1; then
  docker build --quiet -f services/auth/Dockerfile -t "$image" . >/dev/null
fi

key=$(docker run --rm "$image" readmission-auth gen-key --out - | awk 'BEGIN{ORS="\\n"} {print}')
key=${key%\\n}

read -rsp "Demo password: " password; echo
read -rsp "Again: " again; echo
[[ "$password" == "$again" ]] || { echo "The passwords don't match." >&2; exit 1; }
hash=$(printf '%s\n' "$password" | docker run --rm -i "$image" readmission-auth hash-password --stdin)
unset password again

cat <<OUT

Paste each value into the matching setting of the readmission-auth service on Render.
They are shown once; this script keeps no copy.

AUTH_SIGNING_KEY
$key

AUTH_DEMO_USERS
{"demo": {"password_hash": "$hash"}}

Sign in to the web app as "demo" with the password you just typed.
OUT
