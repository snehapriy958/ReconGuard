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

The Docker build uses the hash-locked Python 3.12 Linux dependency profile. Its target is x86-64. Direct pins are in `requirements-production.txt`. The lock generation command is recorded in `requirements-production.lock`.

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
