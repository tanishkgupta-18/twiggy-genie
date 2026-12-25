# Phase 10.1 deployment runbook

Use this runbook after approval to create or deploy services. The prepared stack is Vercel for Next.js, Render for FastAPI and the public MCP endpoint, Neon for PostgreSQL, and the existing Gemini provider. Phase 9 is checkpointed at `663ef1299e9a37379fd0d97fcac2b6acd498d739`.

## 1. Name and authorize the release

Choose a release commit, one canonical HTTPS frontend hostname, and the assigned Render HTTPS hostname. Use the exact names throughout this guide, with no trailing slash on origins and no scheme or path on MCP Host entries. The examples use `https://twiggy-genie.vercel.app` and `https://twiggy-genie-api.onrender.com`. Provision and seed the database first. Review the data permission gate below and approve any billable tier separately.

**Data permission.** The project owner confirmed organizer permission to store the competition catalog in Neon and serve it to hosted evaluators. Keep the archive, JSON, CSV and intent files in private operator storage. Permission to redistribute the source files through Git, release assets, build artifacts or public buckets was not established.

## 2. Prepare Neon

Enter production settings in the Git-ignored repository-root file `.env.production.local` using a local editor. Keep the development `.env` for local PostgreSQL. Load production settings only in the operator process. Keep the direct owner connection in `MIGRATION_DATABASE_URL` and the hostname shown for the selected production branch in `NEON_PRODUCTION_DIRECT_HOST`. Verify the ignore rule with `git check-ignore -- .env.production.local`.

For the competition release, open **Neon Console → Connect**, select branch `production`, database `neondb` and role `neondb_owner`, and turn **Connection pooling** on. Paste the pooled URL into `DATABASE_URL` in the private file. Its hostname contains `-pooler`. Use the direct connection for backup, migrations and seeding, and the pooled connection for the backend with one Render worker. [Neon connection pooling](https://neon.com/docs/connect/connection-pooling)

**Known security limitation.** The competition backend will run with `neondb_owner`. Pooling changes connection management and leaves the role's elevated privileges intact. A compromise of the backend or runtime credential could allow reading or altering all application data and changing or dropping the schema or catalog. The restricted `twiggy_app` role is deferred. Keep the owner URL in private settings and in Render's backend environment only. Store the direct operator URL locally, and keep both URLs out of Vercel, logs and Git. [Neon least-privilege guidance](https://neon.com/docs/security/security-overview)

Change the SQLAlchemy scheme to `postgresql+psycopg://`, retain URL-escaped credentials, and use `sslmode=verify-full` and `channel_binding=require` in both URLs. Keep `sslrootcert=system` on Render or omit that option. The Render startup probe and production engine replace that default with the locked trusted CA bundle. Explicit custom CA paths remain available for operator use. On Windows the local bundle can be located with `backend/.venv/Scripts/python.exe -c "import certifi; print(certifi.where())"`. URL-encode an explicit path when putting it in the query string. Use only a path that exists on the machine running that connection. [Neon TLS](https://neon.com/docs/connect/connect-securely)

Use a private operator shell with `uv` 0.14.0 available and only approved URLs injected from secret storage. These commands run from the repository root. On Windows use `./.venv/Scripts/uv.exe` if `uv` is not on PATH.

```powershell
uv sync --project backend --locked --no-dev
uv run --directory backend --locked --no-dev python -m scripts.production_db --migration --probe
uv run --directory backend --locked --no-dev alembic current
uv run --directory backend --locked --no-dev alembic upgrade head
uv run --directory backend --locked --no-dev alembic current
uv run --directory backend --locked --no-dev alembic check
```

Before upgrading an existing database, capture a backup and restore-test it on an isolated branch. Expected revision for this release is `0005`. Run one migration operator at a time.

### Deferred restricted runtime login

This procedure is available for later hardening. The competition release uses the owner runtime connection above.

1. In a private SQL client connected to the direct production endpoint as `neondb_owner`, create the restricted role with `CREATE ROLE twiggy_app NOLOGIN PASSWORD '<throwaway password>'`. Use a generated one-time password that satisfies Neon's strength requirements. Enter it through the private client, with query echo disabled, and avoid the SQL Editor for this password statement. Neon needs a first password before the dashboard can reset it. [Neon restricted role procedure](https://neon.com/docs/manage/roles#create-a-restricted-role-without-exposing-its-password)
2. As the same owner, apply these table-specific grants. The runtime login can read catalog tables and write only the tables and operations the current application uses. This list omits migration metadata, schema creation, role membership and catalog writes.

```sql
BEGIN;
GRANT CONNECT ON DATABASE neondb TO twiggy_app;
GRANT USAGE ON SCHEMA public TO twiggy_app;
GRANT SELECT ON public.restaurants, public.dishes TO twiggy_app;
GRANT SELECT, INSERT, UPDATE ON
    public.users, public.profiles, public.web_sessions, public.carts,
    public.order_confirmations, public.orders, public.conversations,
    public.conversation_turns TO twiggy_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON
    public.rate_limit_windows, public.cart_items, public.cart_quantity_targets TO twiggy_app;
GRANT SELECT, INSERT ON
    public.approval_events, public.budget_approvals, public.order_items,
    public.order_status_events, public.conversation_messages TO twiggy_app;
COMMIT;
```

3. In the Neon Console, select **production → Roles → twiggy_app → Reset password**. Save the generated final password privately. As the role's creator, run `ALTER ROLE twiggy_app LOGIN;`.
4. Select **production → Connect**, database `neondb`, role `twiggy_app`, and switch connection pooling **on**. Add the pooled URL to the private `.env.production.local` as `DATABASE_URL`, using the TLS options above. Validate the runtime connection separately with `uv run --directory backend --locked --no-dev python -m scripts.production_db --probe` after loading that URL into the operator process.
5. Verify the effective role and grants through the pooled login. `current_user` should be `twiggy_app`, and both `pg_has_role(current_user, 'neon_superuser', 'MEMBER')` and `has_schema_privilege(current_user, 'public', 'CREATE')` should return false. Test catalog reads and verify that catalog write privileges are false. If inherited grants violate those checks, review their source before enabling the runtime. Review any extra privileges required by future migrations explicitly.

## 3. Seed from the private catalog

Verify the privately downloaded original files against the hashes recorded below. Use a fresh private shell with **both** `MIGRATION_DATABASE_URL` and `DATABASE_URL` set to the **same direct, TLS-verified operator URL**. The importer reads `DATABASE_URL`. Set `DATASET_DIR` to the absolute private catalog directory. Run the following locally from the repository root.

```powershell
uv run --directory backend --locked --no-dev python -m scripts.production_db --probe
uv run --directory backend --locked --no-dev python -m scripts.ingest_catalog
```

Check that the report shows 120 restaurants, 3,000 dishes and zero quarantines for the unchanged source. The importer validates typed JSON and CSV parity, then performs a transactional upsert. It does not require or import the organizer's intent file. Keep the import output and original files private. Close the operator shell before working on runtime settings.

| File | SHA-256 |
|---|---|
| `REQUIREMENTS.md` | `2ee0e5667d42cae826eb694d59cec730d09cee3b0251ea91b502200e80209605` |
| `data/README.md` | `15ee2593a9cf02bf73914b46c2cd5a4428fb03dbbb85daa2b59443a3c3c320b2` |
| `data/restaurants.json` | `4b5456c2fc5d90e8f641a93bf0ed376503597e3eab25f3b7b5b1142235eaed08` |
| `data/restaurants.csv` | `49dd90a100c5cab710b88e5e828d7276fa050f7d9f3ebf842f0caca1d6814dd8` |
| `data/dishes.json` | `c83e1dea36bc499cc46e5b01205694a7c3315d16720ab6caea08b3ed15b15c23` |
| `data/dishes.csv` | `ed8fe10bc0f576be5444e81fe093d5c9e68ee53c09640669550bb54640b92f95` |
| `data/intents.json` | `9135aee90a94cc974c912253203610d96d07e3c94f9afa4b1b42bd012df0a2bc` |

## 4. Configure the Render backend

Use **New → Blueprint** with the repository-root [render.yaml](../render.yaml), or **New → Web Service** with these values. The blueprint specifies free compute to avoid implicitly selecting a paid instance. It creates no database. Choose a separately approved always-on tier if the judging window requires it.

| Dashboard field | Value |
|---|---|
| Branch | Approved release branch or commit |
| Root Directory | Repository root, leave blank |
| Language | Python |
| Region | Ohio, to match the Neon AWS US East 2 location |
| Build Command | `python -m pip install uv==0.14.0 && uv sync --project backend --locked --no-dev` |
| Start Command | `bash deploy/render-start.sh` |
| Health Check Path | `/health/ready` |
| Auto-Deploy | Off |
| Pre-Deploy Command | Leave empty. Apply migration and seed from the private operator shell before this release. |
| Instance count | One for the initial release |

Render supplies `PORT`. The [start script](../deploy/render-start.sh) binds `0.0.0.0`, sets the private MCP loopback URL using that port and adds the matching loopback Host to the allowlist. HTTPS terminates at Render. External tools call the assigned HTTPS host directly. The app currently uses the ingress peer address for rate limits. Forwarded headers are disabled because the deployment has no verified trusted proxy address ranges. This prevents clients supplying their own IP through forwarded headers, but different users can share a limiter bucket. Confirm realistic evaluator concurrency behind the actual ingress before release. [Render web services](https://render.com/docs/web-services) · [Render Blueprint](https://render.com/docs/blueprint-spec) · [Render health checks](https://render.com/docs/health-checks)

| Render environment key | Set to |
|---|---|
| `APP_ENV`, `PYTHON_VERSION` | `production`, `3.11.14` |
| `DATABASE_URL` | Private pooled `neondb_owner` URL for this competition release, with verified TLS |
| `NEON_PRODUCTION_DIRECT_HOST` | Hostname only, copied from the verified direct production connection. Render startup uses it to check the matching pooled hostname. |
| `JWT_SECRET`, `JWT_ISSUER` | Private high-entropy value and stable deployment-specific issuer, e.g. `urn:twiggy:production` |
| `GENIE_PREVIEW_ENCRYPTION_KEY` | Private dedicated Fernet key, invariant across application rollbacks |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Private key and `gemini-3.5-flash-lite` |
| `ALLOWED_WEB_ORIGINS` | One canonical HTTPS Vercel origin |
| `ALLOWED_MCP_HOSTS` | Exact public Render host, e.g. `twiggy-genie-api.onrender.com`. The script adds loopback. |
| `ALLOWED_MCP_ORIGINS` | Approved Inspector origins if used, e.g. `http://localhost:6274,http://127.0.0.1:6274`. Native clients normally omit Origin. |
| `CATALOG_SERVICE_CLOCK`, `ORDER_SIMULATOR_ENABLED` | `live`, `true` |
| `EVAL_TOKEN_ENABLED` | `false` while verifying initial setup. Set `true` during the authorized evaluator window. |

Application defaults for optional tuning are listed below. Keep existing defaults until measured hosted evidence requires a change.

| Group | Optional environment keys and defaults |
|---|---|
| Sessions and approval | `WEB_ACCESS_TOKEN_TTL_SECONDS=900`, `WEB_REFRESH_TTL_SECONDS=604800`, `MCP_TOKEN_TTL_SECONDS=900`, `EVAL_TOKEN_TTL_SECONDS=3600`, `CONFIRMATION_TTL_SECONDS=300` |
| Mint limits | `AUTH_LIMIT_PER_IP_PER_MINUTE=20`, `AUTH_LIMIT_GLOBAL_PER_MINUTE=120`, `EVAL_TOKEN_LIMIT_PER_IP_PER_MINUTE=30`, `EVAL_TOKEN_LIMIT_GLOBAL_PER_MINUTE=180` |
| Tool and provider duration | `MCP_STATEMENT_TIMEOUT_SECONDS=15`, `GENIE_TURN_TIMEOUT_SECONDS=45`, `GEMINI_TIMEOUT_SECONDS=12`, `LLM_PROVIDER=gemini`; `GEMINI_TEMPERATURE` has no override by default |
| Delivery and lifecycle | `DELIVERY_SPEED_KMH=20`, `MIN_TRAVEL_MINUTES=1`, `ORDER_SIMULATION_MODE=standard`, `ORDER_ACCEPT_SECONDS=15`, `ORDER_PREPARE_SECONDS=30`, `ORDER_TICK_SECONDS=1`, `ORDER_ACCELERATED_STEP_SECONDS=5` (accelerated mode only). Leave `CATALOG_SIMULATED_LOCAL_TIME` unset in production. |

Keep `MIGRATION_DATABASE_URL` and `DATASET_DIR` operator-only. `POSTGRES_USER`, `POSTGRES_DB`, `POSTGRES_PORT` and `POSTGRES_PASSWORD` configure local Compose. `NEXT_PUBLIC_API_BASE_URL` is unused by this build.

## 5. Configure the Vercel frontend

Use **Add New → Project → Import Git Repository**. Set **Framework Preset** to Next.js, **Root Directory** to `frontend`, **Node.js Version** to 24.x and **Install Command** to `npm ci`. Set **Build Command** to `npm run build`, leave **Output Directory** at the framework default, and keep Fluid Compute enabled. The checked-in [vercel.json](../frontend/vercel.json) sets the install, build and framework. In **Settings → Environments → Production**, leave automatic domain assignment off during smoke testing if the dashboard offers the staged-production workflow. Use the intended canonical URL for the final browser sign-in test. Point previews at an isolated environment if explicitly approved. [Build settings](https://vercel.com/docs/builds/configure-a-build) · [Production staging](https://vercel.com/kb/guide/set-up-a-staging-environment-on-vercel)

In **Settings → Environment Variables**, set these Production values and redeploy the approved build after changes. Avoid any `NEXT_PUBLIC_` prefix on the upstream configuration.

| Vercel key | Example value |
|---|---|
| `TWIGGY_API_URL` | `https://twiggy-genie-api.onrender.com` |
| `TWIGGY_WEB_ORIGIN` | `https://twiggy-genie.vercel.app` |
| `MCP_PUBLIC_URL` | `https://twiggy-genie-api.onrender.com/mcp` |

Browser requests go to Vercel's same-origin `/api/*` proxy. The backend has no browser CORS middleware. Cross-origin browser fetches to Render are outside the supported flow. The proxy rejects cross-site writes and mismatched Origin values, and FastAPI checks its trusted origin list on auth routes. Render sets refresh cookies with `Secure`, `HttpOnly`, `SameSite=Strict` and `Path=/api/auth`; Vercel forwards them without a Domain attribute, so they belong to the frontend host. Browser access tokens stay in memory. Use HTTPS and the exact configured origin for hosted login, refresh and logout tests.

## 6. Hosted acceptance and operational limits

1. Wait for Render to return 200 from `/health/live` and `/health/ready`. Readiness checks a database query. Alembic and the seed report verify schema and data separately. Test the pinned release with a seeded catalog and choose an open service window in IST.
2. In the frontend browser, verify sign-up, refresh and logout on HTTPS, the cookie attributes above, and 403 for an invalid Origin. Send a read-only Genie turn and inspect progressive SSE frames before the final event. Disconnect and resend the exact original turn body with `Last-Event-ID`. Verify that the server replays the journal and creates no duplicate mutation. The Node proxy streams the upstream body with cache disabled, forwards `Last-Event-ID`, and allows 180 seconds per invocation. Render ingress and Vercel must both preserve streaming. [Vercel streaming docs](https://vercel.com/docs/functions/streaming-functions) · [Vercel duration limits](https://vercel.com/docs/functions/configuring-functions/duration)
3. Enable evaluator access for the authorized window. Send `POST https://<render-host>/api/eval/token` with `Content-Type: application/json` and `{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}`. Verify 200 with exactly `{"token":"…"}` and a fresh scope on each mint. Missing and bad bearer tokens must receive 401 on `/mcp`. Test `429` with `Retry-After` at the configured threshold. A disabled evaluator endpoint returns 404.
4. Point official MCP Inspector or the Python SDK at `https://<render-host>/mcp` with the evaluator token in the Authorization header. Use the exact path with no trailing slash or redirect. Initialize with Streamable HTTP, verify all 17 tools, and exercise the eight mandatory tools using a disposable account. Preserve Authorization, Accept, Content-Type and MCP protocol headers. The MCP route uses stateless JSON responses and accepts a 64 KiB request body. Genie SSE and MCP are separate transports. [MCP Streamable HTTP specification](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)
5. Simulate a Render restart during an approved test order. Verify the same owner and order ID, monotonic persisted status progression and a replay rejection on the consumed confirmation. The DB owns the schedule. A newly started worker and read-path reconciliation catch up transitions while the service was offline. During termination, live SSE clients may reconnect after the journal lease settles.
6. Test immediately after a cold idle period. Render Free can suspend after 15 minutes and take about a minute to wake. This can exceed evaluator client deadlines. Neon can also suspend, and the app's runtime DB connect and pool waits are three seconds. Confirm recovery and actual cold latency before exposing the judging URL. For an always-on judging window, obtain approval for any required tier or agree to a measured warm-up procedure. Vercel functions have duration and quota limits independently of Render. [Render Free limits](https://render.com/docs/free) · [Neon scale to zero](https://neon.com/docs/introduction/scale-to-zero) · [Neon plan limits](https://neon.com/docs/introduction/plans)
7. Verify Gemini availability and quota using a small read-only smoke batch under the production key. Genie caps provider attempts at two per request, honors short Retry-After windows and emits safe provider failure codes for quota, timeout and service failures. It does not blindly reissue a cart or order mutation after an uncertain request. Use the original turn ID for replay, inspect cart or order after a failure, and retry a new read-only prompt after quota recovery. Monitor provider 429s and the per-project request/token caps. The application currently lacks a dedicated per-user Gemini request cap across conversations, so approve operational spend and abuse controls before unrestricted public access. [Gemini rate limits](https://ai.google.dev/gemini-api/docs/rate-limits)

## 7. Rollback and recovery

- Record the release commit, preceding deployment IDs, database revision and protected backup location. For existing data, prepare a private libpq service named `twiggy-production-direct` with a direct TLS URL and a private `PGPASSFILE`. Before migrating, create a custom-format backup with `pg_dump --dbname=service=twiggy-production-direct --format=custom --file=twiggy-before-release.dump`. Check the archive with `pg_restore --list twiggy-before-release.dump` and restore-test on a disposable branch. Keep backups out of Git.
- If a build or health check fails, keep the previous release. If verification fails after traffic is admitted, stop evaluator traffic and use Render's previous compatible deployment and Vercel **Deployments → Instant Rollback**. Vercel restores the environment values captured in that deployment. Confirm its backend URL and trusted origin. Keep the same signing and preview keys. Verify health, browser sign-in and MCP again. [Render deploys](https://render.com/docs/deploys) · [Vercel rollback](https://vercel.com/docs/instant-rollback)
- Prefer rolling forward to repair an additive migration. Do not run a schema downgrade as an automatic rollback. A downgrade of `0005` discards personalization controls. If data recovery is necessary, restore into an isolated Neon branch or instance, validate the schema and sample order state, and confirm a cutover plan for writes since the backup before repointing either service. Use direct migration credentials only from the operator shell.

## Phase 10.1 verification record

| Area | Local result |
|---|---|
| PostgreSQL and TLS | The bundled psycopg driver connected to a disposable PostgreSQL instance with a trusted test CA and `sslmode=verify-full`. It rejected the same endpoint when the hostname did not match the certificate. |
| Migration and catalog | The isolated verification database reported `0005 (head)`, no pending Alembic operations, 120 restaurants and 3,000 dishes. |
| Auth, evaluator mint and health | Production-mode tests verified exact Origin rejection, host-only Secure/HttpOnly/Strict refresh cookies, refresh and the disabled evaluator gate. The existing tests verified the enabled mint contract and rate limits, and readiness behavior with and without database connectivity. |
| MCP and restarts | The targeted regression passed 63 tests, including official Inspector, lifecycle recovery from a persisted schedule on a fresh engine, idempotent transitions and confirmation replay rejection. The two new production configuration tests passed separately. |
| Next.js and SSE | The production build and `next start` passed. A localhost turn through the production proxy delivered its first event in 157 ms, was disconnected and resumed with the original turn ID and `Last-Event-ID`, then replayed seven following events and finished at revision 1. The foreign Origin received 403. |
| Data and Git | All seven assignment and data hashes matched. Reachable Git history and the change set were checked for restricted paths, known local credentials and common key signatures. |

Hosted acceptance remains pending for Neon TLS with the production role, Vercel HTTPS cookies and ingress streaming, public Render MCP and evaluator capacity, cold starts, and production Gemini quota. Organizer confirmation for hosted catalog access and separate approval for resource creation, deployment or costs are still required.

## Phase 10.2 production database verification

The direct endpoint matched the hostname copied from the Neon `production` branch in AWS US East 2. The connected database, session role, database owner and active schema were `neondb`, `neondb_owner`, `neondb_owner` and `public`. Windows' default CA lookup failed certificate trust validation, so the operator process used the installed trusted CA bundle and retained `sslmode=verify-full` and `channel_binding=require`. The private connection file and the local development settings were unchanged.

Alembic applied revisions `0001` through `0005` to the uninitialized database. A new read-only direct connection confirmed the committed `0005` revision, all 18 model tables and no pending Alembic schema changes. The catalog contained zero restaurant and dish rows. The restricted `twiggy_app` role was absent and the pooled runtime probe remains pending. The verification also confirmed that `PUBLIC` lacks `CREATE` on the `public` schema. Git continues to ignore `.env.production.local`.

## Competition database readiness

After the project owner confirmed catalog hosting permission, the private import ran on the direct production connection. The subsequent direct read-back matched the canonical source fields and IDs for all 120 restaurants and 3,000 dishes. All seven source hashes matched. The original archive, JSON, CSV and intent files remain private.

The application database engine connected to the verified production pooler with TLS hostname validation and channel binding. Its read-only query confirmed database `neondb`, role `neondb_owner`, schema `public`, revision `0005`, 120 restaurants, 3,000 dishes and zero orphans or quarantines. Every restaurant has 25 dishes. Phase 10.4 corrected the runtime hostname in the ignored private file and repeated the target and counts checks using that setting. The Render service still needs the pooled URL in its private environment.

The Render Blueprint is set to Ohio, Free and manual deploy, with `/health/ready` and evaluator minting disabled initially. Hosted readiness, public MCP, evaluator minting, the ordering smoke test and cold-start timing require an approved Render deployment. [Render regions](https://render.com/docs/regions)

## Phase 10.4 Render dashboard sequence

1. Open the Render Dashboard and choose **New → Blueprint**. Connect the approved GitHub repository, select `main`, and use the root `render.yaml`. The preview should show one Free web service, `twiggy-genie-api`, in Ohio and zero databases. You can alternatively create a single Web Service with the settings in section 4. For Blueprint use, set **Auto Sync → No** after creation. The service already has auto-deploy off. [Render Blueprints](https://render.com/docs/infrastructure-as-code)
2. Fill the fields marked `sync: false` using the table in section 4. Copy the **pooled** Neon URL to `DATABASE_URL`. On Render use `postgresql+psycopg://`, `sslmode=verify-full`, `sslrootcert=system`, and `channel_binding=require`. Enter `NEON_PRODUCTION_DIRECT_HOST` as the hostname alone. Keep the direct URL on the operator machine. Use the planned canonical HTTPS frontend origin for `ALLOWED_WEB_ORIGINS` and the assigned Render hostname for `ALLOWED_MCP_HOSTS`. If the assigned hostname differs from the planned slug, update the setting and redeploy. These settings require no frontend or additional database. [Render environment variables](https://render.com/docs/configure-environment-variables)
3. For a first deployment you can generate the JWT signing key and the Fernet preview key together into a new private file without printing them. From the repository root in PowerShell:

   ```powershell
   git check-ignore -- .env.render.local
   .\backend\.venv\Scripts\python.exe -c "from secrets import token_urlsafe; from cryptography.fernet import Fernet; from pathlib import Path; f=Path('.env.render.local').open('x', encoding='ascii'); print('JWT_SECRET='+token_urlsafe(48), file=f); print('GENIE_PREVIEW_ENCRYPTION_KEY='+Fernet.generate_key().decode(), file=f); f.close()"
   ```

   Open the ignored file in a local editor and paste the two values into the dashboard. Preserve existing production keys once a service has issued credentials.
4. Review the plan and start the deployment. Wait for the service to become **Live** and confirm the deployed commit. Warm the service with the health checks before running the evaluator workflow. From the repository's `backend` directory, substitute the exact assigned HTTPS origin:

   ```powershell
   $renderOrigin = 'https://YOUR-RENDER-SERVICE.onrender.com'
   .\.venv\Scripts\python.exe -m scripts.verify_render $renderOrigin
   ```

   The command checks liveness, database readiness and the `401 Bearer` response on unauthenticated `/mcp`.
5. When the evaluator window is authorized, open the backend service's **Environment**, change `EVAL_TOKEN_ENABLED` to `true`, and save and deploy. After the deployment is ready, run:

   ```powershell
   .\.venv\Scripts\python.exe -m scripts.verify_render $renderOrigin --evaluator
   ```

   This mints one isolated evaluator user, checks the exact token response shape, initializes Streamable HTTP MCP, verifies all 17 tools and reads the seeded catalog. It never displays the token or places an order. For full acceptance, use official MCP Inspector with a disposable evaluator token supplied privately to exercise preview, approval, placement, tracking and cancellation through the mandatory tools. Record the cold-start timing and the DB readiness result before handing the endpoint to evaluators.

**Pre-deployment verification.** Sixteen targeted backend tests passed. The smoke script passed all five checks on an isolated local backend. The production pooler passed the Render startup target guard with a trusted certificate bundle on Windows. Public HTTPS and the Render host's TLS trust remain to be verified after dashboard deployment.

### Recovering from the first Render health-check timeout

The earlier start script called the URL validator without `--probe`. Its successful log meant the URL matched the expected pooler and TLS options. SQLAlchemy opens its first connection on demand, so Uvicorn could bind the port before the order simulator or readiness check tried the database. The simulator suppressed the underlying connection details, and readiness returned 503 for SQLAlchemy errors. Render checks the configured HTTP path for a successful response within five seconds and cancels new deployments if readiness does not pass within its deployment window. [Render readiness behavior](https://render.com/docs/health-checks)

The same pooled Neon endpoint rejected certificate trust with `sslrootcert=system` in a disposable Linux Python 3.11 container using the pinned psycopg binary package and libpq 18.7. The explicit trusted bundle passed, with hostname verification and channel binding enabled, and the read-only query confirmed revision `0005` and the seeded catalog. The original hosted logs omitted the driver error. The Linux reproduction establishes the trust failure in that comparable environment.

The startup script now clears the unrelated `VIRTUAL_ENV` override, checks the production pooler, and runs a verified TLS connection and `SELECT 1` before starting Uvicorn. The startup connect timeout is eight seconds to allow Neon to wake. Runtime keeps the three-second connect and pool waits and the two-second readiness SQL timeout. The readiness path remains `/health/ready`. Startup, readiness and the order simulator log the exception type, driver type, SQLSTATE when available, and a fixed diagnostic label. SQL statements, credentials, hostnames and raw driver messages stay out of those diagnostics.

The locked production build and actual Render startup command passed in the disposable Linux container. The bundled CA probe verified TLS, and the running service returned its first observed HTTP 200 readiness after 24.8 seconds from process launch. The order simulator was disabled only for that read-only production database smoke. Forty-five targeted local regressions passed, and the opt-in official MCP Inspector test passed separately. The hosted Render deployment remains to be verified.

1. Open the existing Render web service. Keep **Health Check Path** set to `/health/ready` and **Start Command** set to `bash deploy/render-start.sh`. Keep the existing seeded Neon pooler and match it to `NEON_PRODUCTION_DIRECT_HOST`. Use `sslmode=verify-full&channel_binding=require`. Keep `sslrootcert=system` or omit that field so the app uses its bundled roots. A Windows-specific CA path cannot be used on Render.
2. Choose **Manual Deploy → Deploy a specific commit** and select the pushed fix. In the deploy logs look for `PostgreSQL startup probe: libpq=… trust=bundled CA` and `PostgreSQL TLS connection verified.` before Uvicorn startup. If the probe fails, use its sanitized `reason=` and `sqlstate=` fields for diagnosis. [Render manual deploy options](https://render.com/docs/deploys#manual-deploys)
3. After Render marks the deployment **Live**, use the actual HTTPS origin with `scripts.verify_render` as shown above. Add `--evaluator` only if evaluator access is already enabled. Schema changes and another catalog import are unnecessary.
