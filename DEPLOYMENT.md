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

Render web service settings use repository root, Docker runtime, Dockerfile path `./Dockerfile`, Free instance, and health path `/ready`. The image runs one Uvicorn worker and applies migrations before startup. Set these values in the provider secret settings.

| Variable | Value |
|---|---|
| DATABASE_URL | Neon pooled PostgreSQL SQLAlchemy URL with `sslmode=require` |
| RECONGUARD_AUTH_SECRET | Random secret of at least 32 bytes |
| RECONGUARD_CORS_ORIGINS | Exact HTTPS frontend origin |
| RECONGUARD_DEMO_ENABLED | 1 after release approval |
| RECONGUARD_ENV | production |
| RECONGUARD_EMBEDDING_BACKEND | fallback_ngram_hash |
| PORT | Render supplied port |

Vercel project settings use root directory `frontend`, Node.js 22, Next.js preset, `npm ci` and `npm run build`. Set server-only `RECONGUARD_API_INTERNAL_URL` to the HTTPS Render service URL. Leave `NEXT_PUBLIC_API_BASE_URL` unset. The browser uses the same-origin proxy and host-only Secure, HttpOnly, SameSite=Lax cookies. Configure the actual Vercel origin in the API allowlist. Never put credentials in a NEXT_PUBLIC variable.

Run migrations and seed from a trusted environment with the same release image and database URL.

```sh
alembic -c backend/alembic.ini upgrade head
python -m backend.app.seed_showcase
python -m backend.app.demo_sessions
```

The seed is idempotent. If the hosting plan cannot run a one-off command, use the release image locally against the authorized database over TLS. No paid worker is required. Do not run the seed on each web startup.

## Monitoring and recovery

`/health` checks liveness and `/ready` checks database connectivity and the loaded artifact. Monitor 503/429 responses, database size and provider usage. Demo cleanup runs on session creation and logout. An operator can run the cleanup command above during idle periods.

Create a backup with `pg_dump -Fc --no-owner --no-acl -f backup.dump "$PGURL"`. Use a libpq URL without the SQLAlchemy driver suffix. Restore to a separate empty database with `pg_restore --no-owner --no-acl -d "$RESTORE_PGURL" backup.dump`. Verify migration head, showcase counts, decision and audit integrity before changing the service URL. Retain the previous image and database backup. For rollback, stop writes, restore into a separate database, verify it and switch the service to the previous compatible image and restored URL. Never downgrade a live database without a tested backup.

## Release sequence after approval

1. Resolve or explicitly accept the open LightGBM risk. Re-run scans and the container build and smoke test. Confirm the target account qualifies for free personal use.
2. Create a Neon Free project in a region near Render. Copy the pooled SQLAlchemy URL with TLS into the Render secret settings. Use a separate trusted connection for migrations if the pooler rejects DDL.
3. Create a Render Free Docker web service from the approved release commit. Set the variables above. Keep demo access disabled during migration and seeding. Confirm /ready returns 200 after startup.
4. Run the migration and seed commands above from the release image against the authorized database. Verify the shared showcase and backup procedure.
5. Import the frontend directory into a Vercel Hobby project with Node 22. Set RECONGUARD_API_INTERNAL_URL to the Render HTTPS URL. Set the exact Vercel production origin in RECONGUARD_CORS_ORIGINS on Render.
6. After risk acceptance, enable RECONGUARD_DEMO_ENABLED=1 and restart the API. Verify HTTPS cookies, two independent browser sessions, isolation, cleanup and resource usage on the actual hosts. Keep the live link pending until these checks pass.

Local Compose is a development environment with an internal-only PostgreSQL service. Set POSTGRES_PASSWORD, DATABASE_URL pointing to the postgres service, and the required secret and origin variables before running docker compose up --build. Production uses the standalone image with TLS to the managed database.
