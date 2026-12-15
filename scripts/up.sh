#!/usr/bin/env bash
# Start the whole system with Docker Compose: builds the three images, sets a demo password the
# first time, starts the containers and waits until they are healthy.
#
#   scripts/up.sh                       asks for a demo password (12 or more characters)
#   printf '%s\n' "$pw" | scripts/up.sh  reads it from standard input instead (used by CI)
#
# The password is never written anywhere. Only its Argon2id hash goes into .env, as
# AUTH_DEMO_USERS. To change it, delete that line from .env and run this script again.
# Stop everything with: docker compose down   (add -v to delete the signing key too)
set -euo pipefail
cd "$(dirname "$0")/.."

demo_user="demo"

docker compose build

if ! grep -qs '^AUTH_DEMO_USERS=' .env; then
  if [[ -t 0 ]]; then
    read -rsp "Choose a password for the '${demo_user}' user (12 or more characters): " password
    echo
    read -rsp "Type it again: " again
    echo
    if [[ "$password" != "$again" ]]; then
      echo "The two passwords differ. Nothing was changed." >&2
      exit 1
    fi
    unset again
  else
    IFS= read -r password
  fi
  password_hash="$(printf '%s\n' "$password" |
    docker run --rm -i readmission-risk-auth:local readmission-auth hash-password --stdin)"
  unset password
  touch .env
  chmod 600 .env
  # Single quotes stop Compose from reading the $ signs in the hash as variables.
  printf "AUTH_DEMO_USERS='{\"%s\": {\"password_hash\": \"%s\"}}'\n" \
    "$demo_user" "$password_hash" >> .env
  echo "Saved the password's hash in .env."
fi

docker compose up -d --wait

cat <<MSG

Running:
  Web app       http://127.0.0.1:8501   (sign in as '${demo_user}')
  Model API     http://127.0.0.1:8000/docs
  Auth service  http://127.0.0.1:8001/docs
Stop with: docker compose down
MSG
