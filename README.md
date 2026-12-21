# Twiggy Genie

Twiggy Genie is an AI food-ordering project for the India AI Open. A commerce backend serves a seeded restaurant catalog, carts and simulated orders. An authenticated remote MCP server exposes those operations to external assistants. Genie, the first-party web assistant, uses the same tools for natural-language discovery, cart revisions, checkout and order tracking.

**Current status:** Phase 4 adds explicit budget approval, secure checkout and durable order tracking and cancellation. The web UI remains a foundation page. MCP and Genie are later phases.

- [Competition requirements](REQUIREMENTS.md)
- [Architecture, API and MCP contracts](ARCHITECTURE.md)
- [Dataset findings, phase gates and evaluation plan](PLAN.md)
- [Repository working instructions](AGENTS.md)

## Planned experience

The web app supports signup and onboarding, dietary and allergen preferences, chat with live tool activity, a synchronized cart and order timeline. Genie shows actual menu items and explains conflicts with location, diet, allergies, budget and delivery constraints. It previews the payable total and waits for explicit approval, with a separate prompt above ₹2,000.

Next.js, React, TypeScript, Tailwind CSS, shadcn/ui and Lucide make up the frontend. FastAPI hosts REST, chat and the official Python MCP SDK. SQLAlchemy, Alembic and PostgreSQL handle data and transactional checkout. LangGraph controls dialogue and uses Gemini through a configurable provider adapter. Pytest, MCP Inspector and Playwright cover services, remote tools and rendered workflows.

## Local setup and data

Use Python 3.11, Node 24.19.0, npm 11.x and Docker Compose v2. From the repository root in PowerShell, create a local config and install the locked dependencies. Skip `Copy-Item` if you already have a `.env`.

```powershell
Copy-Item .env.example .env
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install uv==0.14.0
.\.venv\Scripts\uv.exe sync --project backend --locked
npm.cmd --prefix frontend ci
```

The root `.venv` holds the pinned uv tool, and uv creates `backend/.venv` for the application and test tools. Set `POSTGRES_PASSWORD` in `.env` to a private local value and update `DATABASE_URL` and `MIGRATION_DATABASE_URL` accordingly. The connection URL uses `postgresql+psycopg://USER:PASSWORD@127.0.0.1:5432/DATABASE`. URL-encode password characters reserved in URIs. Alembic falls back to `DATABASE_URL` if the migration URL is omitted. Generate a private `JWT_SECRET` with at least 32 random bytes using `python -c "import secrets; print(secrets.token_urlsafe(48))"` and keep it in `.env`. Reuse the existing database password when restarting an initialized Compose volume.

If another project uses port 5432, set `POSTGRES_PORT=55432` and use that port in your database URL. If port 8000 or 3000 is in use, pass a free `--port` to Uvicorn or Next.js and open the corresponding address.

```powershell
docker compose up -d --wait
.\.venv\Scripts\uv.exe run --directory backend --locked alembic upgrade head
.\.venv\Scripts\uv.exe run --directory backend --locked alembic check
.\.venv\Scripts\uv.exe run --directory backend --locked python -m scripts.ingest_catalog
.\.venv\Scripts\uv.exe run --directory backend --locked uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000 --reload
```

In another PowerShell window, from the repository root, start the frontend.

```powershell
npm.cmd --prefix frontend run dev -- --hostname 127.0.0.1
```

Open [the frontend](http://127.0.0.1:3000). [Liveness](http://127.0.0.1:8000/health/live) returns 200 whenever FastAPI serves requests. [Readiness](http://127.0.0.1:8000/health/ready) checks PostgreSQL connectivity. Use Alembic to verify schema state separately. [OpenAPI](http://127.0.0.1:8000/docs) lists the implemented routes. Stop dev servers with Ctrl+C and run `docker compose stop` to retain local database data.

On Linux, use `python3.11 -m venv .venv`, substitute `./.venv/bin/python` and `./.venv/bin/uv` for the Windows paths, and use `npm` instead of `npm.cmd`.

Obtain the files from the organizer's [assignment](REQUIREMENTS.md) and extract them into `data/` before running the importer. You can pass `--data-dir` for a different directory. The importer compares all 120 restaurants and 3,000 dishes to the typed CSV copies, validates IDs and relationships, and upserts both tables in one transaction. An inconsistent or malformed source aborts before writing. Unsafe dish labels that can be preserved are recorded as non-orderable with a reason. The report includes input checksums, source and database counts, and quarantines. The original intent file remains separate from the database seed. The local data directory is Git-ignored pending redistribution permission.

Auth, data management and commerce use the settings below. Browser integration, order simulation and the model provider use the settings in their later phases.

| Settings | Purpose |
|---|---|
| `POSTGRES_USER`, `POSTGRES_DB`, `POSTGRES_PORT`, `POSTGRES_PASSWORD` | Local Compose database credentials and loopback port. |
| `APP_ENV`, `DATABASE_URL`, `MIGRATION_DATABASE_URL`, `DATASET_DIR` | Environment, runtime and migration connections, and data path. The configured relative path is relative to the repository root. A CLI `--data-dir` path uses the current directory. |
| `JWT_SECRET`, `JWT_ISSUER`, `WEB_ACCESS_TOKEN_TTL_SECONDS`, `WEB_REFRESH_TTL_SECONDS`, `EVAL_TOKEN_TTL_SECONDS` | Private signing key, issuer and separate credential lifetimes. |
| `AUTH_LIMIT_PER_IP_PER_MINUTE`, `AUTH_LIMIT_GLOBAL_PER_MINUTE` | PostgreSQL-backed signup/login/refresh/logout quotas per operation. Defaults are 20 per IP and 120 across all clients per minute. |
| `EVAL_TOKEN_ENABLED`, `EVAL_TOKEN_LIMIT_PER_IP_PER_MINUTE`, `EVAL_TOKEN_LIMIT_GLOBAL_PER_MINUTE` | Enable public test mint in the judging environment and bound tenant creation. |
| `ALLOWED_WEB_ORIGINS`, `ALLOWED_MCP_HOSTS`, `ALLOWED_MCP_ORIGINS`, `MCP_INTERNAL_URL`, `MCP_PUBLIC_URL`, `NEXT_PUBLIC_API_BASE_URL` | Allowed auth request Origin values and future browser/MCP settings. Use exact origins and approved proxy settings when hosted. |
| `CONFIRMATION_TTL_SECONDS`, `GENIE_PREVIEW_ENCRYPTION_KEY` | Confirmation lifetime (default 300 seconds) and the future Genie preview encryption setting. |
| `CATALOG_SERVICE_CLOCK`, `CATALOG_SIMULATED_LOCAL_TIME` | `live` defaults to actual Asia/Kolkata time. `simulation` requires an explicit local time. Both use the seeded open flag and opening hours, including overnight hours. |
| `DELIVERY_SPEED_KMH`, `MIN_TRAVEL_MINUTES` | Travel uses a default speed of 20 km/h and takes at least one minute. |
| `ORDER_SIMULATION_MODE`, `ORDER_ACCELERATED_STEP_SECONDS`, `ORDER_ACCEPT_SECONDS`, `ORDER_PREPARE_SECONDS` | Standard schedules default to acceptance after 15 seconds and preparation after 30 seconds. Accelerated schedules use a fixed interval per stage (default 5 seconds). Both modes keep the actual modeled ETA. |
| `ORDER_SIMULATOR_ENABLED`, `ORDER_TICK_SECONDS` | Enable the startup/periodic order worker (default true), with a one-second polling interval by default. Tracking and cancellation also reconcile overdue transitions. |
| `LLM_PROVIDER`, `GEMINI_MODEL`, `GEMINI_API_KEY` | Server-side provider configuration. Live runs use an authorized key and pin the model. |

## Accounts and profiles

| Method and path | Contract |
|---|---|
| POST /api/auth/signup | `{email,password}` → 201 with `{token}` and a refresh cookie. Passwords must have 12–128 characters. A duplicate normalized address returns 409. |
| POST /api/auth/login | `{email,password}` → 200 with `{token}` and a refresh cookie. Invalid credentials return 401. |
| POST /api/auth/refresh | Refresh cookie → 200 with a new web token and rotated cookie. Replayed or expired cookies return 401. |
| POST /api/auth/logout | Refresh cookie → 204, clears the cookie and revokes its session, including existing web access tokens for that session. |
| GET /api/auth/me | Web bearer → `{id,email}`. |
| GET /api/profile | Web bearer → own address, city, lat, lng, diet, allergens, budget and revision. |
| PATCH /api/profile | Web bearer and the writable profile fields → updated profile; budget is integer INR and coordinates require a pair and city. Supported allergy aliases normalize to the catalog labels; unknown terms return 422. |

The cookie is HttpOnly and SameSite=Strict. Staging and production set Secure and require HTTPS. Keep the short-lived access token in memory and send it as `Authorization: Bearer <token>`. The database stores Argon2id password hashes and refresh digests. The JWT verifier checks issuer, signature, expiry, exact audience and explicit purpose. For web requests it also checks the bound session. Only the authenticated owner's profile is read or updated. A successful edit increments the profile revision if stored fields changed.

For a local example, put your development email and a private throwaway password in `$twiggyEmail` and `$twiggyPassword`. Use the web session to retain the refresh cookie.

```powershell
$twiggyApiBaseUrl = 'http://127.0.0.1:8000'
$twiggySignup = @{ email = $twiggyEmail; password = $twiggyPassword } | ConvertTo-Json
$twiggyAccess = (Invoke-RestMethod -Method Post -Uri "$twiggyApiBaseUrl/api/auth/signup" `
  -ContentType 'application/json' -Body $twiggySignup -SessionVariable twiggyWebSession).token
$twiggyHeaders = @{ Authorization = "Bearer $twiggyAccess" }
Invoke-RestMethod -Uri "$twiggyApiBaseUrl/api/profile" -Headers $twiggyHeaders
Invoke-RestMethod -Method Post -Uri "$twiggyApiBaseUrl/api/auth/logout" -WebSession $twiggyWebSession
```

## Commerce API

Every commerce endpoint requires a web access bearer. Successful cart writes
return the current cart with its version, line totals, ETA, constraints and
warnings. Errors include `error.code`, `error.message`, `error.details`
and `error.request_id`. The evaluator bearer remains scoped for future MCP use.

| Method and path | Request and result |
|---|---|
| GET /api/restaurants | `city`, `restaurant_name`, `dish_name`, `query` (matches either name), `cuisine`, `diet`, repeatable `exclude_allergens`, `max_price`, `budget`, `strict_budget`, `quantity`, `min_rating`, `min_spice`, `max_spice`, `max_eta_minutes`, `open_only`, `limit` and `cursor`. Returns ranked restaurants and eligible dishes. |
| GET /api/restaurants/{restaurant_id}/menu | Accepts `query`, `dish_name`, `diet`, repeatable `exclude_allergens`, `max_price`, `min_spice`, `max_spice`, `max_eta_minutes`, `limit` and `cursor`. Returns the catalog menu matches and the restaurant's current open flag. |
| GET /api/cart | Returns `{cart:null}` until a cart is initialized, otherwise returns `{cart:{...}}`. |
| POST /api/cart/items | `{dish_id,quantity,expected_version?}` adds units to a line. Quantity defaults to one. |
| PATCH /api/cart/items/{dish_id} | `{quantity,expected_version?}` sets the line quantity. |
| DELETE /api/cart/items/{dish_id} | Removes the line. Send optional `expected_version` as a query parameter. |
| POST /api/cart/replace | `{old_dish_id,new_dish_id,quantity,expected_version?}` replaces the old line atomically. If the replacement already exists, adds to its quantity. |
| POST /api/cart/clear | Optional `{expected_version}` abandons the active cart and returns `{cart:null}`. Use this before switching restaurants. |
| POST /api/cart/constraints | Persists supplied `max_total_paise`, `diet`, `exclude_allergens`, `max_eta_minutes`, spice bounds or `quantity_targets:[{dish_id,quantity}]`. Optional `expected_version`. Limits can be tightened here. Raising the ceiling requires budget authorization. |

The search uses saved diet, allergies and budget by default. Request filters can
strengthen them. Every predicate must match the same eligible dish. A search
budget covers `unit price × quantity`; `max_price` is a per-item rupee
limit. Caps are inclusive unless `strict_budget=true`. For a strictly
under-₹300 cart cap, persist `max_total_paise: 29999`. Search is read-only.
Results rank by restaurant rating, then ID. Dishes sort by price, prep time and
ID. Pass the returned `next_cursor` with the same filters for the next page.

Diet compatibility is veg for `veg`, veg plus the Jain-friendly tag for
`jain`, veg or egg for `eggetarian`, and all supported types for `nonveg`.
Allergy aliases such as peanuts and tree nuts normalize to the stored labels.
Unknown exclusions return 422. Empty lists indicate no catalog labels, and
quarantined dishes cannot be added. The catalog provides no cross-contact
guarantee. Descriptions remain in the source data outside the API summaries.

Availability uses the seeded flag and local opening hours with inclusive open
and exclusive close in Asia/Kolkata. An overnight restaurant can still be open
after midnight. Closed menus are browsable. Additions, increases and
replacements require a currently open restaurant. To reproduce the verification
without waiting for opening hours, explicitly set `CATALOG_SERVICE_CLOCK=simulation`
and `CATALOG_SIMULATED_LOCAL_TIME=20:00` before starting the API. Live mode uses
actual IST time.

ETA is max prep time plus Haversine travel time. Travel is rounded up at 20 km/h,
with a minimum of one minute by default. Dish D0001 at R001 took 11 minutes in
the HTTP check with coordinates equal to the restaurant's, and 37 minutes
using the Bengaluru centroid. The two-item cart with D0005 and D0006 took
31 minutes at that exact location because their prep times were 30 and 18
minutes. The estimate uses straight-line distance and has no road, traffic
or geocoding data. The API flags city-centroid estimates explicitly.

After signing in with the earlier example's local credentials, set a Bengaluru
delivery profile. This example uses explicit simulation for reproducibility.

```powershell
$twiggyAccess = (Invoke-RestMethod -Method Post -Uri "$twiggyApiBaseUrl/api/auth/login" `
  -ContentType 'application/json' -Body $twiggySignup).token
$twiggyHeaders = @{ Authorization = "Bearer $twiggyAccess" }
$twiggyProfile = @{ city = 'Bengaluru'; diet = 'veg'; budget = 700; lat = 13.04221; lng = 77.61355 } | ConvertTo-Json
Invoke-RestMethod -Method Patch -Uri "$twiggyApiBaseUrl/api/profile" -Headers $twiggyHeaders `
  -ContentType 'application/json' -Body $twiggyProfile
Invoke-RestMethod -Uri "$twiggyApiBaseUrl/api/restaurants?city=Bengaluru&diet=veg&quantity=2&budget=700" -Headers $twiggyHeaders
Invoke-RestMethod -Uri "$twiggyApiBaseUrl/api/restaurants/R001/menu?query=Mysore%20Masala%20Dosa" -Headers $twiggyHeaders
$twiggyCart = Invoke-RestMethod -Method Post -Uri "$twiggyApiBaseUrl/api/cart/items" -Headers $twiggyHeaders `
  -ContentType 'application/json' -Body '{"dish_id":"D0001","quantity":1}'
$twiggyCart | Select-Object version,total_paise,eta_minutes,eta_is_estimated
```

In a fresh cart that example returned these fields.

```json
{"version":1,"total_paise":34300,"eta_minutes":11,"eta_is_estimated":false}
```

Use the returned version for follow-up mutations. A stale revision or
different restaurant returns a 409 with an action-oriented error. Failed
mutations leave items and the version intact. A quantity decrease or removal
is allowed when a profile change makes an existing basket incompatible.

## Budget approvals, checkout and orders

Use a web bearer for all of these routes. OpenAPI provides the typed schemas.

| Method and path | Request and result |
|---|---|
| POST /api/cart/budget-confirmations | `{cart_id,expected_version,new_max_total_paise,action_id,acknowledged:true}` approves an increase for that cart revision and returns the versioned cart. Refresh the cart before retrying a stale approval. |
| POST /api/orders/preview | Validates the active cart, returns a priced `cart`, `preview_ref`, `confirmation_id`, `expires_at` and `requires_extra_confirmation`. Replaces previous pending previews. |
| POST /api/orders/approvals | `{preview_ref,stage,action_id}` records an explicit approval. `stage` is `approve` or `high_value`. Generate a fresh UUID for each user action. |
| POST /api/orders | `{confirmation_id}` places the approved order and returns the historical order snapshot with HTTP 201. Outcomes include `APPROVAL_REQUIRED`, `HIGH_VALUE_APPROVAL_REQUIRED`, `CONFIRMATION_EXPIRED`, `CONFIRMATION_CONSUMED` and stale or changed preview errors. |
| GET /api/orders | Own order history sorted by placement time and ID descending. Use `limit` and `offset`; `next_offset` is null at the end. |
| GET /api/orders/{order_id} | Own order with immutable line names, prices and quantities, ETA, simulation mode, current status and effective status timestamps. |
| POST /api/orders/{order_id}/cancel | Optional `{reason}`. Cancels during `PLACED` or `ACCEPTED`. Other states return `CANCELLATION_NOT_ALLOWED` after overdue events are applied. |

The saved default is the starting ceiling, and an active cart can carry stricter
limits. Search filters remain temporary. Budget approval advances the cart
version, records the approved amount and invalidates old previews. It leaves
the saved profile intact. Reapproval is required to exceed a saved default
after the profile changes. Budget approval cannot authorize placement.

Once the user has reviewed the returned preview, send the explicit approval.
A payable of exactly ₹2,000 needs one approval. Above ₹2,000, get a distinct
second confirmation for the same payable and send `high_value` with a different
action ID. Place orders against the same unexpired preview. Any cart or
profile edit, a replaced preview, or a changed catalog snapshot can require a
new preview and new approval. Send the one-time ID in the JSON body and keep it
out of URLs and logs. The database stores its digest. If the placement response
is lost, use order history to reconcile the outcome.

From the commerce example, inspect the active cart and preview before
performing these explicit actions. The high-value step is a separate command
for use only after the second user approval.

```powershell
$twiggyPreview = Invoke-RestMethod -Method Post -Uri "$twiggyApiBaseUrl/api/orders/preview" -Headers $twiggyHeaders
$twiggyPreview.cart | Select-Object items,total_paise,eta_minutes
# After the user approves the exact preview:
$twiggyApproval = @{ preview_ref = $twiggyPreview.preview_ref; stage = 'approve'; action_id = [string][guid]::NewGuid() }
Invoke-RestMethod -Method Post -Uri "$twiggyApiBaseUrl/api/orders/approvals" -Headers $twiggyHeaders `
  -ContentType 'application/json' -Body ($twiggyApproval | ConvertTo-Json)
# If requires_extra_confirmation is true, obtain a separate approval and submit
# the same preview_ref with stage = 'high_value' and a new action_id.
$twiggyOrder = Invoke-RestMethod -Method Post -Uri "$twiggyApiBaseUrl/api/orders" -Headers $twiggyHeaders `
  -ContentType 'application/json' -Body (@{ confirmation_id = $twiggyPreview.confirmation_id } | ConvertTo-Json)
Invoke-RestMethod -Uri "$twiggyApiBaseUrl/api/orders/$($twiggyOrder.id)" -Headers $twiggyHeaders
```

Use `ORDER_SIMULATION_MODE=accelerated` for a short demonstration. The status
progresses from PLACED through ACCEPTED, PREPARING and OUT_FOR_DELIVERY to
DELIVERED. Transition times are stored at placement. Restarts and multiple
workers can catch up persisted orders, and cancelled orders stay cancelled. The
simulated progression can finish before the separately returned estimated ETA.

## Evaluator token and MCP

Set `EVAL_TOKEN_ENABLED=true` and start the local backend. In PowerShell, mint a fresh test user using the evaluator endpoint.

```powershell
$twiggyApiBaseUrl = 'http://localhost:8000'
$twiggyEvalProfile = @{
  diet = 'veg'
  allergens = @('peanuts')
  city = 'Bengaluru'
  budget = 500
} | ConvertTo-Json
$twiggyEvalToken = (Invoke-RestMethod -Method Post `
  -Uri "$twiggyApiBaseUrl/api/eval/token" `
  -ContentType 'application/json' -Body $twiggyEvalProfile).token
```

The response is `{"token":"<bearer>"}`. The endpoint accepts `veg`, `jain`, `eggetarian` and `nonveg`. Each success creates a fresh evaluator profile and issues a `twiggy:mcp` audience token for future MCP use. Web APIs reject it. Remote MCP interoperability is a Phase 5 gate. Service-level tests of the future external checkout path require separate high-value attestation before placement. The external client remains responsible for displaying the preview and obtaining user consent.

In MCP Inspector select **Streamable HTTP** and use `http://localhost:8000/mcp`, or the corresponding public HTTPS URL. In the server settings set the `Authorization` header to `Bearer <token>` using the test token above. Connect, then list tools. For a CLI discovery smoke check, replace `<pinned-version>` with the version verified in Phase 5. [Inspector connection settings](https://github.com/modelcontextprotocol/inspector/blob/main/docs/mcp-server-configuration.md) · [Inspector CLI guide](https://github.com/modelcontextprotocol/inspector/blob/main/clients/cli/README.md)

```powershell
npx.cmd '@modelcontextprotocol/inspector@<pinned-version>' --cli "$twiggyApiBaseUrl/mcp" `
  --transport http --method tools/list --header "Authorization: Bearer $twiggyEvalToken"
```

Example tool calls use the following arguments. Read the restaurant and dish IDs from live tool results. With the sample profile above, D0001 belongs to Bengaluru's R001, costs ₹343 and is labeled veg with an empty allergen array. Availability and current cart rules still apply.

| Tool | Example arguments |
|---|---|
| `search_restaurants` | `{"city":"Bengaluru","max_price":500,"open_only":true}` |
| `get_menu` | `{"restaurant_id":"R001"}` |
| `add_to_cart` | `{"dish_id":"D0001","quantity":1}` |
| `view_cart` | `{}` |
| `preview_order` | `{}` |
| `place_order` | `{"confirmation_id":"<id from preview>"}` |
| `track_order` | `{"order_id":"<id from placement>"}` |
| `cancel_order` | `{"order_id":"<id from placement>"}` while still cancellable |

Preview before placement. A routine order at or below ₹2,000 and within the saved budget will work with only the eight mandatory tools. Discovery filters affect individual searches. To save hard order constraints for mutation and checkout, call the discoverable `set_cart_constraints` tool with the user's explicit limits before adding items. Genie performs this step automatically. The server enforces saved profile rules and constraints that clients declare.

External clients are responsible for showing the user the snapshot and obtaining consent before presenting its single-use confirmation ID. For more than ₹2,000, show a separate high-value approval and call `acknowledge_high_value_order` before placement. Genie enforces both interactions through its authenticated conversation controller. A stale or expired preview requires a fresh one and new approval.

The commerce and order endpoints above work over REST. The tool names and Inspector steps describe the Phase 5 integration.

## Tests and evaluations

Run the checks from the repository root. Set `TWIGGY_TEST_DATABASE_URL` to a disposable local PostgreSQL database whose role can create schemas. Integration tests create and remove their own isolated schemas. The PostgreSQL tests skip without that variable. The original-catalog integration test also needs the organizer files. A synthetic fixture covers migration and ingestion in CI.

```powershell
.\.venv\Scripts\uv.exe run --directory backend --locked ruff format --check app tests scripts migrations
.\.venv\Scripts\uv.exe run --directory backend --locked ruff check app tests scripts migrations
.\.venv\Scripts\uv.exe run --directory backend --locked mypy app tests scripts migrations
.\.venv\Scripts\uv.exe run --directory backend --locked python -m compileall -q app tests scripts migrations
.\.venv\Scripts\uv.exe run --directory backend --locked pytest
npm.cmd --prefix frontend run format:check
npm.cmd --prefix frontend run lint
npm.cmd --prefix frontend run typecheck
npm.cmd --prefix frontend run build
```

The implementation plan includes pytest for deterministic rules and integration against PostgreSQL, Inspector for real MCP discovery and ordering, and Playwright for desktop/mobile signup, streaming, cart, confirmation and tracking. Once implemented, the evaluation runner will exercise at least 25 original sample intents with Gemini and target all 40. It will save sanitized per-case evidence and score outcomes from cart/order state and approved interactions. See the evaluation methodology in [PLAN.md](PLAN.md).

| Evidence | Current result |
|---|---|
| Planning and input validation | Typed CSV/JSON parity, unique IDs and parent relationships verified. All 40 intent records inspected. Two catalog mismatches documented. |
| Foundation backend | Eight pytest checks passed against PostgreSQL 17.12, including the real readiness check. Ruff, mypy and Python bytecode compilation passed. Live Uvicorn health and OpenAPI requests returned 200. |
| Foundation frontend | Clean locked install, Biome formatting and lint checks, TypeScript, and Next.js production build passed. Development and production HTTP smoke checks returned 200 for the home page. |
| Phase 2 data | Alembic revision 0001 migrated an empty disposable database, downgraded and upgraded. Repeated seed produced 120 restaurants and 3,000 dishes, with zero invalid or quarantined rows. |
| Phase 2 auth and regressions | 42 tests passed against PostgreSQL 17.12, including the eight foundation tests. Ruff, strict mypy and compilation passed. Live Uvicorn verified signup, login, profile editing, refresh, logout and evaluator minting with web-scope rejection. Frontend checks and production build passed. |
| Phase 3 commerce and regressions | 70 backend tests passed on PostgreSQL, including all 42 previous checks. Alembic revision 0002 upgraded, downgraded to 0001, upgraded again and matched the models. Live Uvicorn exercised all eight commerce routes against the supplied catalog, including a budget rejection with unchanged cart and version. Frontend checks and production build passed. |
| Phase 4 checkout and lifecycle | 106 PostgreSQL-backed tests passed, including the 70 earlier checks. Revision 0003 upgraded, downgraded to 0002, re-upgraded and matched the models. Ten concurrent placements committed one order. Live HTTP verified ordinary cancellation and separate approvals for a ₹2,058 order, then a restarted worker persisted the complete timeline. Ruff, mypy, compilation and the frontend build passed. |
| Real MCP client tests | Planned for Phase 5. |
| Live task success, constraint violation count/rate, calls, latency, token usage and cost | Pending live evaluation. |
| Evaluation failure, fix and measured rerun | Pending first real run. |

## Deployment and operating constraints

The planned release uses Vercel for Next.js, Render for the backend and Neon for PostgreSQL. Each deployment requires separate approval. Verify the backend foundation first, public /mcp after Phase 5, the primary frontend experience after Phase 7, and the final integrated release in Phase 10. Render can use the repository root, a build command of `python -m pip install uv==0.14.0 && uv sync --project backend --locked --no-dev`, and a start command of `uv run --directory backend --locked --no-dev uvicorn app.main:create_app --factory --host 0.0.0.0 --port "$PORT"`. Set Python 3.11 and the private Neon `DATABASE_URL` with TLS metadata, and set readiness to `/health/ready`. This is a proposed host configuration. Local startup uses the same application factory. See [deployment architecture](ARCHITECTURE.md#deployment-and-limitations).

The project simulates orders and calculates approximate delivery times. City-centroid fallback is labeled in responses when the user has supplied no coordinates. Allergy checks use the supplied labels and conservative policy for unknown data. The catalog lacks cross-contact information. Prices come from the catalog, and the simulated total has no delivery fee or tax. Authentication, order ownership checks, replay controls and database transactions are enforced by the backend design. Dataset strings and raw tool payloads are kept out of privileged instructions, and public traces are sanitized.
