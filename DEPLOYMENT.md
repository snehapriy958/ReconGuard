# Deployment

## Target

Use Vercel Hobby for a personal, non-commercial Next.js portfolio, Render Free for the API container, and Neon Free for PostgreSQL. No resources have been created. Verify current terms and quotas before launch. Vercel Hobby is restricted to personal non-commercial use. Render Free is intended for evaluation and hobby use and sleeps after 15 minutes. Neon Free currently includes 1 GB storage per project, 100 CU-hours and 5 GB public transfer monthly. Usage can suspend service. These tiers provide no production availability guarantee.

Render Free is intended for hobby evaluation and explicitly discourages production applications. Use only synthetic demonstration data. Render Free provides 512 MB and 0.1 CPU. Vercel Hobby functions have a 4.5 MB request limit and a 300-second default maximum duration. The proxy streams responses and limits uploads to 4.5 MB. The application timeout is 120 seconds. Cold starts can exceed local timings.

The proxy and client apply a 120-second POST timeout. The remediated Linux image at 512 MiB and 0.1 CPU needed 81.35 seconds from start to readiness and 90.50 seconds for a warm bounded reconciliation. A sleeping service can add startup delay before a request completes. Verify readiness, end-to-end latency and memory on the actual host. A client timeout can occur while server-side processing continues. Keep demo concurrency bounded and monitor 429 and 503 responses.

Provider references [Vercel](https://vercel.com/legal/terms), [Render](https://render.com/docs/free), [Render compute](https://render.com/docs/compute-plans), [Vercel limits](https://vercel.com/docs/functions/limitations), [Neon](https://neon.com/docs/introduction/plans).

## Local production checks

```sh
docker build -t reconguard-api .
docker run --rm -p 8000:8000 --env-file /secure/path/reconguard.env reconguard-api
cd frontend
npm ci
npm run build
npm start
```

The environment file must be outside Git. Configure a reachable PostgreSQL URL and HTTPS frontend origin. The proxy requires an HTTPS API URL. For local frontend development use `npm run dev` and the local API origin instead.

The Docker build uses the official Ubuntu 24.04 LTS image pinned by digest and the hash-locked Python 3.12 Linux dependency profile. Its target is x86-64. Ubuntu APT supplies Python 3.12, CA certificates and libgomp. The build installs application wheels from the existing hash lock into a pip-free runtime environment. APT packages receive current repository updates at build time, so rebuilds may differ. Direct pins are in `requirements-production.txt`. The lock generation command is recorded in `requirements-production.lock`. Rebuild and scan before each release.

## Hosting configuration

Render web service settings use repository root, Docker runtime, Dockerfile path `./Dockerfile`, Free instance, and health path `/health`. The image runs one Uvicorn worker and applies migrations before startup. The protected `/ready` endpoint checks database and model readiness. Set these values in the provider secret settings.

| Variable | Value |
|---|---|
| DATABASE_URL | Dedicated Neon PostgreSQL SQLAlchemy URL with `sslmode=verify-full` and a trusted CA |
| RECONGUARD_AUTH_SECRET | Random secret of at least 32 bytes |
| RECONGUARD_CORS_ORIGINS | Exact HTTPS frontend origin |
| RECONGUARD_DEMO_ENABLED | 0 |
| RECONGUARD_STAGING_LOCK | 1 |
| RECONGUARD_STAGING_GATE_SECRET | Separate random secret of at least 32 bytes, shared with the server-side proxy |
| RECONGUARD_ENV | production |
| RECONGUARD_EMBEDDING_BACKEND | fallback_ngram_hash |
| PORT | Render supplied port |

Vercel project settings use root directory `frontend`, Node.js 22, Next.js preset, `npm ci` and `npm run build`. Set server-only `RECONGUARD_API_INTERNAL_URL` to the HTTPS Render service URL, `RECONGUARD_STAGING_LOCK=1`, and `RECONGUARD_STAGING_GATE_SECRET` to the same gate key as Render. Leave `NEXT_PUBLIC_API_BASE_URL` unset. The browser uses the same-origin proxy and host-only Secure, HttpOnly, SameSite=Lax cookies. Configure the exact Vercel origin in the API allowlist. Never put credentials in a NEXT_PUBLIC variable.

Run migrations and seed from a trusted environment with the same release image and database URL.

```sh
alembic -c backend/alembic.ini upgrade head
python -m backend.app.seed_showcase
python -m backend.app.demo_sessions
```

The seed is idempotent. If the hosting plan cannot run a one-off command, use the release image locally against the authorized database over TLS. No paid worker is required. Do not run the seed on each web startup.

## Manual restricted staging handover

1. Check out the approved candidate and record `git rev-parse HEAD`. Keep the existing public repository unchanged. If hosting integrations need GitHub, create a separate private repository and transfer only the approved branch. Restrict provider access to that repository. Keep automatic deployments off while configuring protection.
2. Record explicit acceptance of the open LightGBM finding and any current OS findings for synthetic staging only. Review [SECURITY.md](SECURITY.md) and a fresh scan of the exact image. Public launch remains blocked. Confirm free-plan eligibility and quotas. Stop if payment is required or protection is unavailable.
3. Create a dedicated Neon Free project and database role with migration privileges in that database. Store the connection string in a secret manager. Use `postgresql+psycopg2://`, URL-encode credentials and require `sslmode=verify-full` with a trusted CA. The Linux system CA bundle is `/etc/ssl/certs/ca-certificates.crt`, which can be supplied as `sslrootcert` if needed. Confirm the hostname matches the Neon endpoint. Never commit or log the URL.
4. Create the Vercel Hobby project from the private branch with root `frontend`, Next.js, Node.js 22, install `npm ci` and build `npm run build`. Configure **Deployment Protection → All Deployments → Vercel Authentication** before exposing a deployment. Disable bypass links and automation bypass. Restrict tester access and verify generated and production URLs while signed out. Stop if protection cannot be enabled before exposure.
5. Create a Render Free Docker web service from the approved branch with root `.`, Dockerfile `./Dockerfile`, and health path `/health`. The API is publicly reachable, so configure the staging gate before the first deploy. Set the variables below in the respective provider secret settings. Generate two independent random secrets of at least 32 bytes. Set the exact protected frontend HTTPS origin on Render, with no trailing slash. Do not use wildcard origins or `NEXT_PUBLIC_API_BASE_URL`. Configure the frontend with the HTTPS Render URL before deploying it.
6. Deploy the selected commit to Render and then Vercel. Check both deployment details for the exact commit. The backend container runs Alembic to head before starting one worker. Check startup logs for migration success and readiness without printing credentials.
7. From a trusted operator environment, build the same candidate image and supply production settings in a protected environment file outside the repository. The file must contain the database URL and the Render settings below. Replace the file path with the protected local path. The second seed must return the same batch ID. Never seed on every web startup.

```sh
docker build -t reconguard-api .
docker run --rm --env-file /secure/path/reconguard.env reconguard-api alembic -c backend/alembic.ini upgrade head
docker run --rm --env-file /secure/path/reconguard.env reconguard-api alembic -c backend/alembic.ini current
docker run --rm --env-file /secure/path/reconguard.env reconguard-api alembic -c backend/alembic.ini check
docker run --rm --env-file /secure/path/reconguard.env reconguard-api python -m backend.app.seed_showcase
docker run --rm --env-file /secure/path/reconguard.env reconguard-api python -m backend.app.seed_showcase
docker run --rm --env-file /secure/path/reconguard.env reconguard-api python -m backend.app.demo_sessions
```

8. Issue short-lived credentials in a trusted environment with the same `RECONGUARD_AUTH_SECRET` as Render. Run `python -m backend.app.issue_token --workspace tester-a --subject tester-a --role reviewer --ttl 3600` and issue a separate viewer token for `showcase-v1`. Repeat with a distinct workspace for isolation testing. Deliver tokens securely to approved testers only. Use **Access token sign in** in the frontend. Do not put tokens in URLs, logs or Git.
9. Verify signed-out access is blocked for all Vercel URLs and an unapproved account is denied. On Render, `GET /health` must return 200 and direct `GET /ready` and `GET /batches` without the gate key must return 403. Through the protected frontend, confirm sign-in sets a Secure, HttpOnly, SameSite=Lax cookie, anonymous demo creation is disabled, and the shared showcase is read-only. Verify tester A cannot read or change tester B's batches. Run a bounded synthetic reconciliation and inspect decisions, evidence and audit events. Check retry after a timeout by inspecting the existing batch first. Confirm database TLS validation, resource usage, cold and warm latency, storage headroom and expired-session cleanup. Record results and failures before sharing access.
10. Keep staging restricted and public launch disabled. Monitor free-tier usage and 429/503 responses. A sleeping Render service can exceed the 120-second proxy timeout. If a check fails, keep access restricted and investigate before retrying. Rotate exposed secrets and reissue affected tokens.

### Variable placement

| Setting | Render | Vercel |
|---|---|---|
| `DATABASE_URL` | Secret TLS connection string | Unset |
| `RECONGUARD_AUTH_SECRET` | Secret, at least 32 bytes | Unset |
| `RECONGUARD_STAGING_GATE_SECRET` | Secret, at least 32 bytes | Same server-only secret |
| `RECONGUARD_STAGING_LOCK` | `1` | `1` |
| `RECONGUARD_ENV` | `production` | Unset |
| `RECONGUARD_DEMO_ENABLED` | `0` | Unset |
| `RECONGUARD_EMBEDDING_BACKEND` | `fallback_ngram_hash` | Unset |
| `RECONGUARD_CORS_ORIGINS` | Exact protected frontend HTTPS origin | Unset |
| `RECONGUARD_API_INTERNAL_URL` | Unset | HTTPS Render service URL |
| `PORT` | Provider supplied | Unset |

The gate key is injected by the server-side proxy. Keep both secrets out of `NEXT_PUBLIC_` variables. Local checks cannot establish hosted TLS, access protection, capacity or latency.

### Local handover verification

The production frontend build and Linux Docker build were verified for source commit `e297335ca8aeb6fc8f6d75fb63dc5634aee514c5`. The Docker build reused cached layers. A disposable PostgreSQL 17 container and the API container ran without published ports. Alembic reached `e63a1b4c2103`, and `alembic check` found no new upgrade operations. Two consecutive showcase seeds returned the same batch ID. The API returned 200 for liveness, 403 for ungated readiness, 200 for gated readiness and 401 for a gated request without an application identity. The containers were stopped after testing.

These checks used local PostgreSQL without TLS. Verify TLS, provider access protection, cold starts and resource limits on the actual hosts. The subsequent handover documentation commit does not change the application or image inputs.

## Monitoring and recovery

`/health` checks liveness and `/ready` checks database connectivity and the loaded artifact. In locked staging, `/ready` requires the gate key. Monitor 503/429 responses, database size and provider usage. Demo cleanup runs on demo session creation and logout. An operator can run the cleanup command above during idle periods.

Create a backup with `pg_dump -Fc --no-owner --no-acl -f backup.dump "$PGURL"`. Use a libpq URL without the SQLAlchemy driver suffix. Restore to a separate empty database with `pg_restore --no-owner --no-acl -d "$RESTORE_PGURL" backup.dump`. Verify migration head, showcase counts, decision and audit integrity before changing the service URL. Retain the previous image and database backup. For rollback, stop writes, restore into a separate database, verify it and switch the service to the previous compatible image and restored URL. Never downgrade a live database without a tested backup.

## Restricted staging sequence after explicit authorization

1. Accept the open LightGBM and OS risks for synthetic staging only. Confirm free-plan eligibility and quotas. Keep the existing public GitHub repository and its visibility unchanged. Create a separate private repository and transfer only the approved candidate branch and required history after authorization. Disable automatic deployment while configuring protection.
2. Create a dedicated Neon Free project near Render. Use a dedicated database role and a TLS-verified SQLAlchemy URL. The container runs migrations at startup, so the role needs migration privileges in this staging database. Keep credentials in provider secrets. Confirm the container CA bundle validates the Neon hostname.
3. Create a Render Free Docker service from the approved private branch with the settings above. Set the gate and identity secrets independently, disable demos and use `/health` for the public health check. Verify `/ready` with the gate key over HTTPS and reject direct workflow requests without it.
4. From a trusted environment using the same release image and authorized database URL, run the migration and idempotent seed commands above. Verify the migration head and that a second seed returns the same batch ID.
5. Create a Vercel Hobby project for `frontend`. In Deployment Protection select **All Deployments** and **Vercel Authentication** before exposing the application. Verify production, preview and generated URLs while signed out and with an unapproved account. Do not enable bypass links or automation bypass. Hobby permits one external user per account. Confirm personal, non-commercial eligibility. Set the server environment above and the exact frontend origin on Render.
6. Grant the approved tester Vercel access. Issue a short-lived application token from a trusted operator environment using `python -m backend.app.issue_token --workspace WORKSPACE --subject TESTER --role reviewer --ttl 3600`. Deliver it securely. Use **Access token sign in** in the frontend. For the read-only showcase issue a separate viewer token scoped to `showcase-v1`. Never log tokens or put them in URLs.
7. Verify HTTPS, secure cookies, database TLS, independent workspace isolation, read-only showcase, bounded reconciliation, timeouts, cleanup, resource usage and failure recovery. Keep public launch disabled. If protection cannot cover every URL, stop and use an authenticated server-side alternative before exposing data.

Vercel documents [All Deployments](https://vercel.com/docs/deployment-protection) on all plans and the [Hobby external-user limit](https://vercel.com/docs/deployment-protection/methods-to-protect-deployments/vercel-authentication). No hosted configuration has been verified locally.

Local Compose is a development environment with an internal-only PostgreSQL service. Set POSTGRES_PASSWORD, DATABASE_URL pointing to the postgres service, and the required secret and origin variables before running docker compose up --build. Production uses the standalone image with TLS to the managed database.

## Release gate and hosted verification

The current candidate is suitable for local verification only. LightGBM CVE-2026-92786 remains open. The previous Debian findings and the Ubuntu scan are described in [security](SECURITY.md). Obtain explicit risk acceptance for restricted synthetic staging before provisioning. Public production remains unapproved.

For manual staging, use the variable placement and migration commands above. Set `RECONGUARD_ENV=production`, `RECONGUARD_DEMO_ENABLED=0`, and `RECONGUARD_STAGING_LOCK=1` on Render. Set the same lock and a separate shared gate secret on Vercel. Keep the authentication secret and database URL on Render only. Use the exact HTTPS frontend origin and a Neon SQLAlchemy URL with `sslmode=verify-full` and a trusted CA. The production driver uses libpq 17. Verify certificate validation on the deployed image.

Vercel documents All Deployments protection with Vercel Authentication without a paid add-on. Hobby allows one external user per account. Verify the plan and access settings before exposing any URL. Do not enable bypass links. Render Free spins down after 15 minutes of inactivity, and Neon Free can also scale to zero. The 120-second reconciliation timeout may be exceeded during a cold start. Check batch status before retrying. Monitor memory, database storage and provider quotas.

After an authorized deployment, record the exact commit and image, then perform these checks before sharing access.

1. Confirm `alembic current` is at head and `alembic check` succeeds. Seed the synthetic showcase twice and confirm the same batch ID.
2. Check HTTPS on both services. Verify the Neon connection uses TLS and validates the server certificate. Confirm `/health` returns 200 and direct `/ready` and workflow routes reject requests without the gate key.
3. Check signed-out access to production, preview and generated frontend URLs. An unapproved account must be denied. Verify the authorized application session cookie is Secure, HttpOnly and SameSite=Lax.
4. With two independent reviewer identities, verify workspace isolation and read-only showcase access. Confirm anonymous demo creation is disabled. Run a bounded synthetic reconciliation, resolve a review, and inspect evidence and audit history.
5. Record cold and warm timings, memory, storage and timeout behavior. Verify a retry after a lost response returns the existing batch. Check expired-session cleanup and 429/503 handling.

If any check fails, keep access restricted and stop writes. Retain the prior compatible image and a tested database backup. Restore the backup into a separate database and verify it before switching the service to the prior image and restored URL. Follow the recovery instructions above. Do not downgrade a live schema without a tested restore plan.
