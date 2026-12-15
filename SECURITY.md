# Security

This is a portfolio project trained on de-identified public data from 1999 to 2008. It is not a
medical device and holds no patient data. The security work is still done properly, because the
point of the project is to show how a model service should be run.

## Reporting a problem

Please report a vulnerability privately, not in a public issue. If the repository's Security tab
shows **Report a vulnerability**, use that. Otherwise open an issue that says only that you found
something, and I'll reply with a private way to share the details.

## How requests are checked

```
web app ──(user name + password)──> auth service  POST /token
web app <──(token, 15 minutes)────── auth service
web app ──(Authorization: Bearer)──> model service ──(public keys, cached)──> auth service /.well-known/jwks.json
```

- **Passwords:** the auth service stores no passwords, only Argon2id hashes (pwdlib with
  argon2-cffi's default cost). A sign-in for an unknown user name is checked against a dummy hash, so
  it takes as long as a wrong password and doesn't reveal which names exist. Both get the same 401.
- **Tokens:** JWTs signed with Ed25519 (`EdDSA`), valid for 15 minutes (`AUTH_TOKEN_TTL_MINUTES`,
  1 to 60). They carry `iss`, `aud`, `sub`, `scope`, `iat`, `nbf`, `exp` and a random `jti`. The
  header names the key by its RFC 7638 thumbprint (`kid`).
- **Keys:** only the auth service holds the private key. The model service fetches the public key
  set from `AUTH_JWKS_URL` and caches it for 5 minutes. A token naming a key it hasn't seen causes
  one early fetch, at most once every 30 seconds, so made-up key ids can't flood the auth service.
- **Checks in the model service:** `/predict`, `/predict/batch` and `/explain` need a token. Only
  `EdDSA` is accepted, which rules out unsigned (`alg: none`) tokens and the HMAC key-confusion
  trick. Issuer, audience, expiry, not-before, issued-at and subject are all required, with 10
  seconds of clock leeway. `/health` and `/model` stay open.

| Request | Answer |
| --- | --- |
| No token, or not a bearer token | 401, `WWW-Authenticate: Bearer` |
| Expired, not yet valid, tampered, wrong key, wrong issuer or audience, missing claim | 401, `error="invalid_token"` |
| Valid token without the `predict` scope | 403, `error="insufficient_scope"` |
| Auth service's keys can't be fetched | 503 |
| Too many requests from one address | 429 |

`tests/test_api_security.py` and `tests/test_auth_service.py` check every row, and CI signs in,
scores and explains across the two built images on every pull request
(`scripts/smoke_stack.sh`).

## Other protections

- **Rate limits** (slowapi, in memory, per client address): 5 sign-ins a minute on the auth service
  (`AUTH_TOKEN_RATE_LIMIT`) and 60 requests a minute on the model service (`RATE_LIMIT`), counted
  before the token check so unauthenticated floods are limited too. Each service instance keeps its
  own counts, and a restart clears them.
- **Client address behind a proxy:** both services trust `X-Forwarded-For` only from
  `FORWARDED_ALLOW_IPS` (default `127.0.0.1`). Set it to the proxy's address when hosting, or every
  user shares one rate limit.
- **CORS** is off unless `CORS_ORIGINS` lists origins (comma-separated or a JSON list). Credentials
  are never allowed. The Streamlit web app calls the services from its server, so it needs no CORS.
- **Headers:** every answer carries `X-Content-Type-Options: nosniff`, `Referrer-Policy:
  no-referrer` and `Cache-Control: no-store` (the public key set is cacheable for 5 minutes).
- **Input limits:** user names up to 64 characters, passwords up to 128, request bodies validated
  against the training schema, batches up to 1,000 rows.
- **Containers:** all three images run as a non-root user, carry no secrets, and pin the Python base
  image by digest. The auth and web images have no training libraries in them.
- **Models:** saved with skops, never pickle, because loading a pickle can run code. The image checks
  the model file's SHA-256 at build time.
- **Secrets in git:** gitleaks runs in pre-commit and over the full history in CI.
- **Image scanning:** the Integration workflow scans the three images with Trivy on every pull
  request and fails on a critical issue that has a fix. High ones are listed in the run summary.
- **Web app:** the Streamlit app keeps the token in the server-side session, never in the browser,
  and drops the password as soon as sign-in returns. It signs out when the token expires or a
  service answers 401. After 5 wrong passwords (`SIGN_IN_ATTEMPTS`) a session waits 60 seconds
  (`SIGN_IN_LOCKOUT_SECONDS`) before it can try again. Streamlit's XSRF check is on, uploads are
  capped at 2 MB and 1,000 rows (`MAX_CSV_ROWS`), and the service addresses must be plain http or
  https with no user name, password, query or fragment. Text from a service or a CSV file is
  escaped before it is shown as Markdown, and cells in the results file that start with `=`, `+`,
  `-`, `@`, a tab or a carriage return get a leading `'` so a spreadsheet won't run them. The app
  never follows redirects from the services.

## Setting it up

Every setting comes from the environment; `.env.example` lists them with empty values. Nothing
secret goes in the repository.

On one machine, `scripts/up.sh` does all of this with Docker Compose: a one-off container makes the
signing key inside the `auth-keys` volume (readable only by the service user, and mounted read-only
into the auth service), and the demo password you type is hashed and saved in `.env` as
`AUTH_DEMO_USERS`. The steps below are for running the services any other way.

1. Make a signing key. It is written owner-read-only and never overwrites an existing file:

   ```bash
   uv run readmission-auth gen-key --out secrets/auth-signing-key.pem
   ```

   Give it to the auth service as `AUTH_SIGNING_KEY_PATH` (a mounted file) or `AUTH_SIGNING_KEY`
   (the PEM text, for hosts that only take environment values). `secrets/` is in `.gitignore`.

2. Hash a password for each demo user (asks twice, needs 12 characters or more):

   ```bash
   uv run readmission-auth hash-password
   ```

   Put the hashes in `AUTH_DEMO_USERS` as JSON:
   `{"demo": {"password_hash": "$argon2id$...", "scopes": ["predict"]}}`. Only Argon2id hashes are
   accepted, and `predict` is the only scope.

3. Point the model service at the auth service with
   `AUTH_JWKS_URL=https://<auth host>/.well-known/jwks.json`. Use HTTPS anywhere but a private
   network. Without it the model service refuses to start. `AUTH_DISABLED=true` turns the checks off
   and logs a warning; use it only for a service no one else can reach.

## On Render

`render.yaml` and [docs/DEPLOY.md](docs/DEPLOY.md) set up the live demo.

- The free plan has no disk, so the auth service runs with `AUTH_EPHEMERAL_KEY=true`: it makes a new
  Ed25519 key when it starts and keeps it only in memory, so no private key is ever pasted into a
  settings page. Each restart, including waking from sleep, makes a new key and signs everyone out;
  the model service fetches the new public key when it first sees a token signed with it.
- The one secret is `AUTH_DEMO_PASSWORD`, the `demo` user's password (12 to 128 characters). It is
  `sync: false` in `render.yaml`, so Render asks for it when the Blueprint is created and keeps it
  in its environment settings; it is never in the repository. The service hashes it with Argon2id
  when it starts and checks sign-ins against the hash; the password is never logged or returned.
- The free plan has no private network, so all three services have public HTTPS addresses. The
  model service still scores only with a valid token, and the JWKS address is fetched over HTTPS.
- The services trust forwarded headers only from 127.0.0.1, so behind Render's proxy every caller
  shares one rate-limit count. A visitor can't dodge the sign-in limit by sending a made-up
  `X-Forwarded-For` header; the cost is that a busy minute can refuse sign-ins for everyone.
- Render's proxy adds no Content-Security-Policy or frame rules, so the limit on Streamlit's
  headers below applies to the demo too.

## Changing the signing key

Make a new key, give it to the auth service and restart it. New tokens use the new key at once,
and the model service picks it up the first time it sees its key id. Tokens signed with the old key
stop working; with 15-minute tokens, users only sign in again.

## Known limits

- Demo users live in an environment setting, so adding one means a restart. There is no sign-up,
  password change or lockout beyond the rate limit.
- Tokens can't be revoked before they expire; the short lifetime is the control.
- Rate limits are per instance and in memory. Several instances would need a shared store.
- The web app's sign-in lockout is per browser session, so a new session starts with a fresh count.
  The auth service's rate limit still applies, but it sees every web user as the web app's
  address, so all of them share its 5 sign-ins a minute.
- Streamlit sets no security headers of its own (no Content-Security-Policy or frame rules). A
  hosted copy should sit behind a proxy that adds them.
