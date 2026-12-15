# Deploying the live demo on Render

`render.yaml` describes the three services as free Render web services, built from this
repository's Dockerfiles. Opening the Render account, connecting it to GitHub and creating the
services are steps for the repository owner. Nothing here costs money on the free plan.

## 1. Choose the demo password

The auth service needs one secret: the password for the `demo` user, 12 to 128 characters. Choose
it now and keep it somewhere safe; you type it into Render in step 2 and use it to sign in. Nothing
needs to be made beforehand: the auth service makes its own signing key when it starts and keeps it
only in memory, because free Render services have no disk.

## 2. Create the services

1. On [render.com](https://render.com), sign up and connect your GitHub account. You can limit
   Render's access to this one repository.
2. Choose **New → Blueprint**, pick `readmission-risk-ml` and the `main` branch. Render reads
   `render.yaml` and lists three services: `readmission-auth`, `readmission-api` and
   `readmission-web`, all on the free plan in Singapore.
3. Render asks for the values marked `sync: false`:

   | Service | Setting | Value |
   | --- | --- | --- |
   | readmission-auth | `AUTH_DEMO_PASSWORD` | the password from step 1 |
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

If a deploy fails, open that service's **Logs** tab. A line such as `1 validation error for
AuthSettings` is followed by the name of the setting that is missing or wrong.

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
  and the auth service signs tokens only for the `demo` user.
- **Signing key:** the auth service makes a new key each time it starts, including when it wakes
  from sleep, so anyone signed in is signed out then. Tokens last 15 minutes anyway, and the
  model service fetches the new public key by itself.
- **Rate limits:** the services see Render's proxy, not the visitor, as the caller, so the limits
  (5 sign-ins and 60 model calls a minute) are shared by everyone using the demo. That keeps
  password guessing slow; it also means a busy minute can briefly refuse sign-ins.
- **Deploys:** `autoDeployTrigger: checksPass` redeploys a service after a push to `main` only when
  that commit's checks pass, and only if the push changed files that service is built from.

## Changing the password later

Render asks for `sync: false` values only when the Blueprint is first created. To change the demo
password later, open `readmission-auth`, then **Environment**, edit `AUTH_DEMO_PASSWORD` and choose
**Save, rebuild, and deploy**.

## A Blueprint made before December 15, 2026

The first version of this guide had the auth service take a signing key and a password hash
(`AUTH_SIGNING_KEY` and `AUTH_DEMO_USERS`) made with Docker beforehand. If your services were
created from that version, change the auth service's settings once:

1. Open `readmission-auth` on Render, then **Environment**, and choose **Edit**.
2. Delete `AUTH_SIGNING_KEY` and `AUTH_DEMO_USERS`. Render does not remove settings that leave
   `render.yaml`, and the service refuses to start if a key setting is left beside the new one.
3. Make sure these two are there, and add any that is missing:
   - `AUTH_EPHEMERAL_KEY` with the value `true`
   - `AUTH_DEMO_PASSWORD` with your demo password (12 to 128 characters)
4. Choose **Save, rebuild, and deploy**. If Render offers only **Save**, save, then use
   **Manual Deploy → Deploy latest commit** at the top of the page.
5. Check `https://readmission-auth.onrender.com/health` as in step 3, then sign in to the web app.
