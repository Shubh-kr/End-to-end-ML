# Deploying the live demo on Render

`render.yaml` describes the three services as free Render web services, built from this
repository's Dockerfiles. Opening the Render account, connecting it to GitHub and creating the
services are steps for the repository owner. Nothing here costs money on the free plan.

## 1. Make the two secrets

The auth service needs a signing key and the demo user's password hash. Make them with Docker,
on your own computer or in a GitHub Codespace (**Code → Codespaces → Create codespace on main**):

```bash
git clone https://github.com/Shubh-kr/readmission-risk-ml.git   # skip this in a Codespace
cd readmission-risk-ml
scripts/render_secrets.sh
```

It asks for a demo password (at least 12 characters) and prints two values, once:
`AUTH_SIGNING_KEY` (the key on one line, with `\n` between its lines) and `AUTH_DEMO_USERS`. Keep
the terminal open for step 2. Nothing is saved to disk; if you lose them, run it again.

## 2. Create the services

1. On [render.com](https://render.com), sign up and connect your GitHub account. You can limit
   Render's access to this one repository.
2. Choose **New → Blueprint**, pick `readmission-risk-ml` and the `main` branch. Render reads
   `render.yaml` and lists three services: `readmission-auth`, `readmission-api` and
   `readmission-web`, all on the free plan in Singapore.
3. Render asks for the values marked `sync: false`:

   | Service | Setting | Value |
   | --- | --- | --- |
   | readmission-auth | `AUTH_SIGNING_KEY` | from step 1 |
   | readmission-auth | `AUTH_DEMO_USERS` | from step 1 |
   | readmission-api | `AUTH_JWKS_URL` | `https://readmission-auth.onrender.com/.well-known/jwks.json` |
   | readmission-web | `AUTH_URL` | `https://readmission-auth.onrender.com` |
   | readmission-web | `MODEL_URL` | `https://readmission-api.onrender.com` |

4. Choose **Deploy Blueprint**. The first builds take several minutes each.

If a service name is already taken on Render, its address gets a short suffix, such as
`readmission-auth-x1y2.onrender.com`. Check each service's address at the top of its page, then
correct `AUTH_JWKS_URL`, `AUTH_URL` and `MODEL_URL` under **Environment** and save; Render
redeploys the service.

## 3. Check it

- `https://readmission-auth.onrender.com/health` and `https://readmission-api.onrender.com/health`
  answer with `"status": "ok"` (the model one also names the model version).
- Open `https://readmission-web.onrender.com`, sign in as `demo` with your password, and score the
  example patient.

Then add the web app's address to the README's **Live demo** line.

## How it behaves on the free plan

- **Sleep:** each service sleeps after 15 minutes without requests and takes about a minute to
  wake. The web app waits up to 90 seconds for the other two, so the first sign-in after a quiet
  spell is slow, and may need a second try if a service is still waking.
- **Hours:** the free plan gives 750 running hours a month for the whole account. Sleeping
  services don't use them, so a demo that is visited now and then stays well inside.
- **Memory:** 512 MB per service. Run with Render's settings in Docker, the services peaked at
  about 184 MB (model, scoring 1,000 rows and explaining), 68 MB (web, during a signed-in session)
  and 47 MB (auth).
- **Public addresses:** the free plan has no private network, so the auth and model services have
  public addresses too. The model service scores only with a valid token from the auth service,
  and the auth service signs tokens only for users in `AUTH_DEMO_USERS`.
- **Rate limits:** the services see Render's proxy, not the visitor, as the caller, so the limits
  (5 sign-ins and 60 model calls a minute) are shared by everyone using the demo. That keeps
  password guessing slow; it also means a busy minute can briefly refuse sign-ins.
- **Deploys:** `autoDeployTrigger: checksPass` redeploys a service after a push to `main` only when
  that commit's checks pass, and only if the push changed files that service is built from.

## Changing the secrets later

Render asks for `sync: false` values only when the Blueprint is first created. To change the demo
password or rotate the signing key later, run `scripts/render_secrets.sh` again and paste the new
value under **Environment** for `readmission-auth`. A new key signs out everyone; the model service
fetches the new public key when it first sees a token signed with it.
