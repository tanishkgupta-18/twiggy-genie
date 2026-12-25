# Twiggy Genie

Twiggy Genie is an AI food-ordering project for the India AI Open. The live web app and external MCP clients use the same seeded catalog, carts and simulated orders. Genie uses the authenticated MCP tools for discovery, cart revisions, checkout and tracking.

## Live submission

| Service | URL |
|---|---|
| Frontend | [Open Twiggy Genie](https://twiggy-genie-self-three.vercel.app/) |
| Backend | [Render API](https://twiggy-genie-api-7h9v.onrender.com) |
| MCP | [Streamable HTTP endpoint](https://twiggy-genie-api-7h9v.onrender.com/mcp) |
| Evaluator token | [`POST /api/eval/token`](https://twiggy-genie-api-7h9v.onrender.com/api/eval/token) |

- [Competition requirements](REQUIREMENTS.md)
- [Architecture, API and MCP contracts](ARCHITECTURE.md)
- [Dataset findings, phase gates and evaluation plan](PLAN.md)
- [Repository working instructions](AGENTS.md)

## Mandatory competition requirements

| Requirement | Implementation |
|---|---|
| M1 · Auth and profile | Signup, login, address, diet, allergens, default budget and per-user carts and orders. |
| M2 · Commerce | Filtered restaurant and dish discovery, menus, versioned carts, preparation plus travel ETA, closed-venue checks and simulated lifecycle through delivery. |
| M3 · MCP | Authenticated remote Streamable HTTP, eight mandatory typed tools and expiry-checked checkout confirmation. |
| M4 · Genie | Multi-turn ordering through the same tools, one clarifying question when essential, and explicit approval of a preview. |
| M5 · Guardrails | Backend diet, allergen, budget and availability rules, separate approval above ₹2,000, and catalog data treated as untrusted. |
| M6 · Evaluations | Reproducible runner for all 40 original intents, with task success, constraint violations, tool calls, latency and cost below. |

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
| `JWT_SECRET`, `JWT_ISSUER`, `WEB_ACCESS_TOKEN_TTL_SECONDS`, `WEB_REFRESH_TTL_SECONDS`, `EVAL_TOKEN_TTL_SECONDS`, `MCP_TOKEN_TTL_SECONDS` | Private signing key, issuer and distinct credential lifetimes. Signed-in external MCP tokens default to 900 seconds. |
| `AUTH_LIMIT_PER_IP_PER_MINUTE`, `AUTH_LIMIT_GLOBAL_PER_MINUTE` | PostgreSQL-backed signup/login/refresh/logout quotas per operation. Defaults are 20 per IP and 120 across all clients per minute. |
| `EVAL_TOKEN_ENABLED`, `EVAL_TOKEN_LIMIT_PER_IP_PER_MINUTE`, `EVAL_TOKEN_LIMIT_GLOBAL_PER_MINUTE` | Enable public test mint in the judging environment and bound tenant creation. |
| `ALLOWED_WEB_ORIGINS`, `ALLOWED_MCP_HOSTS`, `ALLOWED_MCP_ORIGINS`, `MCP_STATEMENT_TIMEOUT_SECONDS` | REST authorization origins, SDK Host and Origin allowlists, and the PostgreSQL statement deadline for MCP (default 15 seconds). |
| `MCP_INTERNAL_URL`, `MCP_PUBLIC_URL`, `NEXT_PUBLIC_API_BASE_URL` | Default Genie MCP URL is `http://127.0.0.1:8000/mcp`. Set it to the exact endpoint when changing the local port. The public and frontend URLs are reserved for release configuration. |
| `CONFIRMATION_TTL_SECONDS`, `GENIE_PREVIEW_ENCRYPTION_KEY` | Confirmation lifetime (default 300 seconds). Set a private Fernet key to manage preview encryption separately. Locally the sample placeholder selects a domain-separated key derived from the JWT secret. |
| `CATALOG_SERVICE_CLOCK`, `CATALOG_SIMULATED_LOCAL_TIME` | `live` defaults to actual Asia/Kolkata time. `simulation` requires an explicit local time. Both use the seeded open flag and opening hours, including overnight hours. |
| `DELIVERY_SPEED_KMH`, `MIN_TRAVEL_MINUTES` | Travel uses a default speed of 20 km/h and takes at least one minute. |
| `ORDER_SIMULATION_MODE`, `ORDER_ACCELERATED_STEP_SECONDS`, `ORDER_ACCEPT_SECONDS`, `ORDER_PREPARE_SECONDS` | Standard schedules default to acceptance after 15 seconds and preparation after 30 seconds. Accelerated schedules use a fixed interval per stage (default 5 seconds). Both modes keep the actual modeled ETA. |
| `ORDER_SIMULATOR_ENABLED`, `ORDER_TICK_SECONDS` | Enable the startup/periodic order worker (default true), with a one-second polling interval by default. Tracking and cancellation also reconcile overdue transitions. |
| `LLM_PROVIDER`, `GEMINI_MODEL`, `GEMINI_API_KEY`, `GEMINI_TEMPERATURE`, `GEMINI_TIMEOUT_SECONDS`, `GENIE_TURN_TIMEOUT_SECONDS` | Genie defaults to Gemini 3.5 Flash-Lite, a 12-second Gemini request timeout, and a 45-second turn deadline. Temperature is optional. Keep the provider key in private environment settings. |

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

Mint a fresh evaluator profile against the public backend in PowerShell. For local use, run the migrations and private catalog import above, set `EVAL_TOKEN_ENABLED=true` and change the base URL to `http://localhost:8000`. Hosted catalog hours use current IST. To reproduce the sample calls locally at a fixed time, set `CATALOG_SERVICE_CLOCK=simulation` and `CATALOG_SIMULATED_LOCAL_TIME=20:00` before starting Uvicorn.

```powershell
$twiggyApiBaseUrl = 'https://twiggy-genie-api-7h9v.onrender.com'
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

The response is `{"token":"<bearer>"}`. The endpoint accepts `veg`, `jain`, `eggetarian` and `nonveg` and normalizes aliases such as `peanuts`, `milk` and `soya`. Every successful request creates a separate identity and returns a bearer usable directly at `/mcp`. Evaluator tokens are scoped to MCP and expire after one hour by default. For a regular account, call `POST /api/auth/mcp-token` with the signed-in web bearer to obtain a separate 15-minute MCP token. Logout revokes it through its issuing session. Send exactly one `Authorization: Bearer <token>` header on each MCP request.

### Connect with MCP Inspector

The official Python MCP SDK 2.4.0 serves stateless Streamable HTTP with JSON responses at exactly `https://twiggy-genie-api-7h9v.onrender.com/mcp`. The server authenticates initialization, discovery and tool calls. For the GUI, run `npx.cmd --yes '@modelcontextprotocol/inspector@2.5.0'`, select **Streamable HTTP**, enter the URL, add the bearer header to the server's request headers, then connect and list tools. [Inspector connection settings](https://github.com/modelcontextprotocol/inspector/blob/main/docs/mcp-server-configuration.md) · [Inspector CLI guide](https://github.com/modelcontextprotocol/inspector/blob/main/docs/cli-smoke-testing.md)

```powershell
$twiggyInspector = @('--yes', '@modelcontextprotocol/inspector@2.5.0', '--cli',
  '--transport', 'http', '--server-url', "$twiggyApiBaseUrl/mcp",
  '--header', "Authorization: Bearer $twiggyEvalToken", '--format', 'json')
npx.cmd @twiggyInspector --method initialize
npx.cmd @twiggyInspector --method tools/list --strict

function Invoke-TwiggyMcp($Name, $ToolArg) {
  $twiggyCall = @('--method', 'tools/call', '--tool-name', $Name)
  if ($ToolArg) { $twiggyCall += @('--tool-arg', $ToolArg) }
  $twiggyWire = npx.cmd @twiggyInspector @twiggyCall | ConvertFrom-Json
  $twiggyWire.result.structuredContent
}

Invoke-TwiggyMcp 'search_restaurants' 'restaurant_name=Chaat Hub 1'
Invoke-TwiggyMcp 'get_menu' 'restaurant_id=R001'
Invoke-TwiggyMcp 'add_to_cart' 'dish_id=D0001'
Invoke-TwiggyMcp 'view_cart'
$twiggyPreview = Invoke-TwiggyMcp 'preview_order'
$twiggyPreview.data.cart
# Continue after the user approves the displayed cart and total.
$twiggyConfirmationArg = "confirmation_id=$($twiggyPreview.data.confirmation_id)"
$twiggyPlaced = Invoke-TwiggyMcp 'place_order' $twiggyConfirmationArg
$twiggyOrderArg = "order_id=$($twiggyPlaced.data.id)"
Invoke-TwiggyMcp 'track_order' $twiggyOrderArg
Invoke-TwiggyMcp 'place_order' $twiggyConfirmationArg  # Expected CONFIRMATION_CONSUMED
# Run promptly while the order is PLACED or ACCEPTED.
Invoke-TwiggyMcp 'cancel_order' $twiggyOrderArg
```

Keep the token and confirmation ID private. Use IDs from live search and menu results. With the sample profile and catalog, R001 is Bengaluru's Chaat Hub 1, and its D0001 Mysore Masala Dosa costs ₹343 with a veg label and no tagged allergens.

### Ordering contract

The eight mandatory tools are `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order` and `cancel_order`. Ordering within the saved budget and up to ₹2,000 requires only these tools. The other nine cover dish search, cart and restaurant edits, constraints and advanced approvals. Prices and budgets on search inputs use integer rupees. Cart and order money and arguments ending in `_paise` use integer paise. [All 17 tool contracts](ARCHITECTURE.md#mcp-tools)

Search and menu filters apply to the current call. Before changing the cart, persist hard limits with `set_cart_constraints`, for example `{"max_total_paise":45000,"exclude_allergens":["soya"],"max_eta_minutes":45}`. Saved profile restrictions and declared cart limits apply throughout checkout. An external client must forward any additional restrictions its user provided.

To raise the ceiling, obtain explicit approval for the amount, then call `confirm_cart_budget_change` with `expected_version`, `new_max_total_paise` and `acknowledged:true`. Preview after finishing cart edits. A preview expires in five minutes by default. A newer preview replaces the prior one. Calling `place_order` attests that the external client obtained approval for the displayed snapshot. For a total above ₹2,000, obtain a separate user acknowledgement, then call `acknowledge_high_value_order` with the same `confirmation_id` and `acknowledged:true` before placement. The server records the external client's attestation. The client owns the human interaction. A stale or expired preview requires a fresh preview and fresh approval.

Tool responses set `structuredContent` to `{"ok":true,"data":{...}}` on success or `{"ok":false,"error":{"code":"...","message":"...","details":{},"request_id":"..."}}` on rejection. A JSON text block mirrors the object. Failed tool executions set `isError:true`. For example, an expired preview returns `CONFIRMATION_EXPIRED` and a consumed one returns `CONFIRMATION_CONSUMED`. Missing or unusable bearer credentials yield HTTP 401. Protocol errors such as an unknown tool use JSON-RPC errors.

## Genie conversation API

Run Alembic, import the catalog, and start Uvicorn with the local setup above. Configure both a private `JWT_SECRET` and private `GEMINI_API_KEY` in `.env`. The sample values are placeholders. Use a signed-in web account and set a delivery city, dietary preferences, allergens and budget through `PATCH /api/profile`. Genie uses the official SDK client and the same `/mcp` endpoint as Inspector. Its internal capability is minted inside the controller for the authenticated web session. Model responses are typed intent proposals. Approvals and commerce enforcement run in code. [Gemini 3.5 Flash-Lite](https://aistudio.google.com/docs/models/gemini-3.5-flash-lite) · [Workflow architecture and diagrams](ARCHITECTURE.md#genie-backend-implementation)

| Endpoint | Successful contract |
|---|---|
| POST /api/conversations | Create an empty owned conversation and return `{id,revision,updated_at}` with HTTP 201. |
| GET /api/conversations | Most recent 50 owned conversation summaries. |
| GET /api/conversations/{id} | Summary, latest 24 messages, structured state, sanitized pending action and active turn ID. |
| POST /api/conversations/{id}/turns | Send `{turn_id,text,expected_revision?,preview_ref?}` and receive SSE. Use a new UUID for a new turn. Include the revision and pending reference when sending an explicit contextual text approval such as `Haan, order confirm kar do.` |
| POST /api/conversations/{id}/actions | Send `{action_id,expected_revision,preview_ref,stage,decision}` and receive SSE. Stages are `approve`, `high_value`, `budget`. Decisions are `approve` and `decline`. A fresh UUID is required for a distinct action. |

Missing or invalid web authentication returns 401. Another user's conversation returns 404. A stale revision, used request ID with changed content, conflicting turn or wrong pending action returns 409. An accepted turn emits numbered SSE frames. Operational failures appear as `turn_error` followed by a terminal frame. Persisted replay accepts the original POST body and `Last-Event-ID` from that stream. Follow the returned conversation revision on each new request. Use a streaming POST client such as Fetch or curl.

| SSE event | Data |
|---|---|
| `turn_started` | `turn_id` |
| `tool_started`, `tool_finished` | Readable `operation`, `status`, optional stable error `code` and `elapsed_ms` |
| `recommendations`, `cart_updated` | Typed `items` or authoritative `cart` with price in paise |
| `preview_ready`, `approval_required` | Sanitized `action` with exact cart, total, expiry, reference, stage and high-value flag, plus the conversation `revision` |
| `order_updated` | Committed or tracked `order` with current history |
| `message_delta`, `turn_error` | Grounded `text`, or safe `code` and `message` |
| `turn_finished` | Committed conversation `revision` and per-turn `metrics` |

```powershell
# $twiggyWebToken is the bearer returned by signup or login.
$twiggyApi = 'http://127.0.0.1:8000'
$twiggyAuthHeader = "Authorization: Bearer $twiggyWebToken"
$twiggyConversation = Invoke-RestMethod -Method Post -Uri "$twiggyApi/api/conversations" `
  -Headers @{Authorization = "Bearer $twiggyWebToken"}
$twiggyConversationUrl = "$twiggyApi/api/conversations/$($twiggyConversation.id)"
$twiggyTurn = @{turn_id = [guid]::NewGuid(); expected_revision = $twiggyConversation.revision
  text = 'Find spicy vegetarian food under INR 300, no peanuts'} | ConvertTo-Json -Compress
# Read JSON from stdin to preserve argument quoting in Windows PowerShell 5.1.
$twiggyTurn | curl.exe --no-buffer -H $twiggyAuthHeader -H 'Content-Type: application/json' `
  --data-binary '@-' "$twiggyConversationUrl/turns"
```

Follow with a fresh turn such as `Add the second option` using the returned revision. `Order this` emits a preview and waits. Present the exact preview and submit the separate action only after the user approves. For totals above ₹2,000, present the new `high_value` action with the current revision after ordinary approval. Approved budget changes use a different stage. For an interrupted stream, repeat the exact request with `Last-Event-ID: <last received ID>`. If the turn itself was interrupted, read conversation detail and reconcile the cart or latest order before initiating a new turn.

Metrics distinguish actual Gemini attempts from MCP calls and include input, output and thinking tokens, provider and tool time, elapsed turn time, and time to first SSE delivery observed by the server. Scripted tests report zero provider tokens. An estimated list-price cost uses uncached input and output plus thinking token counts, multiplied by the model's rates. Account quota, free-tier use and actual billed charges are separate from that estimate. [Gemini pricing](https://aistudio.google.com/docs/models/gemini-3.5-flash-lite#pricing)

## Semantic discovery and card history

Ask Genie for a light breakfast, desserts, or `kuch chatpata batao`. Genie shows catalog prices, dietary labels, spice and estimated delivery, along with qualified recommendations about dish style. Search is read-only and respects saved dietary and allergy settings and active-cart limits. Prior recommendations and completed tool activity reappear with their original conversation turns.

If you choose a dish from another restaurant, select **Keep current cart** or **Replace cart**. The switch validates the selected dish and the current cart version in one transaction. The per-order budget shows the amount remaining for the active order. A budget increase and an order placement each require their own approval.

External MCP clients can discover the additive `search_dishes` and `replace_cart_restaurant` contracts through `tools/list`. See the [architecture](ARCHITECTURE.md#phase-71-semantic-discovery-and-cart-switching) and [local verification](PLAN.md#phase-71-manual-verification-and-fixes).

## Phase 9 personalization and voice

Upgrade PostgreSQL to Alembic head `0005` before starting the API. **Preferences → Personalization from orders** shows signals from completed deliveries. Disable learning influence with **Use my order history**, or select **Reset learned preferences** to exclude earlier orders from future signals. The recorded orders stay in order history. Genie can use these signals to rank suggestions after eligibility checks. A broad request such as “Suggest something available right now” can also favor dishes suited to the city's local meal period.

The composer offers English and Hindi speech on supported browsers. Start and stop the microphone, review the editable draft, then send. Use the speaker button on an assistant message to read it aloud. Dictation and checkout use the normal authenticated flow. Availability and quality depend on the browser, OS voices, microphone permissions and installed languages. Use HTTPS or trusted localhost and allow microphone access to try it. Typing remains available. Twiggy does not store audio. The browser may send speech to its recognition service. [Speech recognition compatibility](https://developer.mozilla.org/en-US/docs/Web/API/SpeechRecognition)

The preference API uses the current signed-in user. `GET /api/profile/personalization` shows the summary, `PATCH /api/profile/personalization` accepts `{"enabled":false}` or `{"enabled":true}`, and `POST /api/profile/personalization/reset` resets influence. Group ordering and weather integration are deferred optional features.

The Phase 9 live evaluation reached **40/40** after retrying two provider errors, with zero executed violations. A separate replay on the final Hinglish routing changes had **20 completed passes** and **20 Gemini rate limits**, with zero observed executed violations. The report includes measured costs and latencies, the preserved attempts, a resume command, voice screenshots and the live Hinglish and morning recommendation evidence. [Phase 9 verification](docs/verification/phase-9/report.md)

## Tests and evaluations

Phase 7.2 adds follow-ups such as “same but cheaper,” “thoda kam tikha,” “which restaurant
delivers fastest?”, and “why did you recommend this dish?”. Choose a named or numbered result
when multiple cards make “this” ambiguous. Side-dish suggestions respect the single-restaurant
cart and the combined budget. Value explanations use listed price and dish rating.

Run the supplementary Gemini sequences against a locally configured backend. The runner creates
synthetic accounts and writes a local JSONL report with catalog IDs, tool activity and timing.
The [Phase 7.2 notes](PLAN.md#phase-72-contextual-reasoning) describe the checks and limitations.

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m scripts.verify_context_live .venv/phase72-local.jsonl --port 18073 --pace 4
```

### Frontend and browser verification

With the migrated, seeded backend running on port 8000, use these settings in a frontend PowerShell session. Keep the backend's `ALLOWED_WEB_ORIGINS` aligned with the web origin. Set all three frontend variables for a production start.

```powershell
$env:TWIGGY_API_URL = 'http://127.0.0.1:8000'
$env:TWIGGY_WEB_ORIGIN = 'http://127.0.0.1:3000'
$env:MCP_PUBLIC_URL = 'http://127.0.0.1:8000/mcp'
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run dev -- --hostname 127.0.0.1
```

Open the landing page, create an account, choose a delivery city, and open Genie. Explore, Preferences, order history and tracking, and the public MCP guide are available from the app. The frontend saves the selected conversation in its URL and keeps credentials in memory or the path-scoped refresh cookie. See the [frontend architecture](ARCHITECTURE.md#frontend-implementation).

For deterministic browser checks, point `DATABASE_URL` at a disposable migrated database with the original catalog and run the fixture backend from `backend`.

```powershell
$env:MCP_INTERNAL_URL = 'http://127.0.0.1:18007/mcp'
$env:ALLOWED_MCP_HOSTS = '127.0.0.1:18007'
$env:ALLOWED_WEB_ORIGINS = 'http://127.0.0.1:13007'
$env:CATALOG_SERVICE_CLOCK = 'simulation'
$env:CATALOG_SIMULATED_LOCAL_TIME = '20:00'
$env:ORDER_ACCEPT_SECONDS = '120'
$env:ORDER_PREPARE_SECONDS = '240'
$env:ORDER_SIMULATOR_ENABLED = 'false'
.\.venv\Scripts\python.exe -m scripts.browser_verify
```

In a separate shell at the repository root, run Playwright. Use Edge if it is already installed on Windows. To use Playwright Chromium, run `npx playwright install chromium` from `frontend` and omit the channel variable.

```powershell
$env:TWIGGY_BROWSER_CHANNEL = 'msedge'
npm.cmd --prefix frontend run test:e2e -- --grep-invert 'live Gemini'
```

To exercise Gemini through the browser, run the regular Uvicorn application using the same database, port and clock settings and a private `GEMINI_API_KEY`. Set `TWIGGY_LIVE_GEMINI=1` in the frontend test shell and run `npm.cmd --prefix frontend run test:e2e -- --grep 'live Gemini'`. Playwright writes screenshots under `frontend/test-results/phase7`. Hosted proxy, HTTPS cookies and streaming behavior require verification after deployment approval.

Run the checks from the repository root. Set `TWIGGY_TEST_DATABASE_URL` to a disposable local PostgreSQL database whose role can create schemas. Integration tests create and remove their own isolated schemas. PostgreSQL tests skip without that variable. The original-catalog tests need the organizer files. A synthetic fixture covers migration, ingestion and MCP contracts in CI. For the optional automated Inspector workflow, run the pinned Inspector CLI once and set `TWIGGY_INSPECTOR_ENTRY` to the installed package launcher.

```powershell
npx.cmd --yes '@modelcontextprotocol/inspector@2.5.0' --cli --help | Out-Null
$twiggyNpmCache = npm.cmd config get cache
$twiggyInspectorPackage = Get-ChildItem -Path (Join-Path $twiggyNpmCache '_npx/*/node_modules/@modelcontextprotocol/inspector/package.json') |
  Where-Object { (Get-Content -Raw -LiteralPath $_.FullName | ConvertFrom-Json).version -eq '2.5.0' } |
  Select-Object -First 1
$env:TWIGGY_INSPECTOR_ENTRY = Join-Path $twiggyInspectorPackage.DirectoryName 'clients/launcher/build/index.js'
.\.venv\Scripts\uv.exe run --directory backend --locked pytest -qs tests/test_mcp.py
```

Run `pytest -q tests/test_genie.py` for deterministic Genie verification against local PostgreSQL and actual MCP. Set `TWIGGY_RUN_GEMINI=1` to opt into the original-catalog Gemini smoke test. With a private key and the disposable test database configured, run `pytest -qs tests/test_genie.py -k live_gemini_catalog`. The live smoke is separate from the official evaluation suite.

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

### Final official evaluation

The final source passed **40 of 40** original cases in one fresh run, with zero failed cases, zero terminal provider errors and zero executed constraint violations. It averaged **2.95 MCP calls per case**. Mean latency was **4.09 s**, p95 was **7.45 s**, and median first SSE was **60.5 ms**. Gemini reported **38,461 input** and **7,272 output** tokens, for **$0.02972 estimated list price**. Two nonterminal provider failures and one recorded provider retry occurred within the run. The separate first run passed 38 of 40, with one task failure and one terminal rate limit. [Measured results](docs/verification/final-stabilization/final.summary.json) · [Setup and reproduction commands](docs/verification/final-stabilization.md#official-evaluation) · [Grading and fixture limits](docs/verification/phase-8-grading.md)

After configuring the disposable evaluation database and private Gemini key, start the launcher from `backend` in one PowerShell session and run the second command from `backend` in another session with the same database configuration. [Evaluation setup](docs/verification/phase-8/report.md#reproduction)

```powershell
# Server session
$env:MCP_INTERNAL_URL = 'http://127.0.0.1:18080/mcp'
.\.venv\Scripts\python.exe -m scripts.serve_evaluation --port 18080 --trace ../evals/artifacts/submission-trace.jsonl

# Runner session
.\.venv\Scripts\python.exe -m scripts.run_official_evaluation --url http://127.0.0.1:18080 --output ../evals/artifacts/submission.jsonl --trace ../evals/artifacts/submission-trace.jsonl --pace 5 --concurrency 2
```

### Phase 8 evaluation history

The runner submits the original 40 inputs to the live Gemini and LangGraph application over authenticated HTTP, with Genie using the official MCP client over Streamable HTTP. Each case gets a fresh account and conversation. A read-only PostgreSQL oracle verifies catalog eligibility, cart state, approvals and committed orders. The source file is pinned by SHA-256. Semantic judgments use documented catalog-based criteria. [Grading contract](docs/verification/phase-8-grading.md) · [Reproduction and walkthrough](docs/verification/phase-8/report.md) · [Final production stabilization results](docs/verification/final-stabilization.md)

The audited baseline attempted **40 of 40** and passed **25 (62.5%)**, with 13 task failures, two terminal provider rate limits and zero executed violations. The audit corrected three preliminary passes for unlabeled cuisine alternatives. The observed run averaged **2.175 MCP calls** and **1.475 Gemini attempts** per case. Mean, median and p95 request latency were **7.06 s**, **5.35 s** and **20.53 s**. Gemini reported **34,009 input** and **6,263 output** tokens. Its estimated standard uncached list price was **$0.02586 USD**. Actual billing was not measured. [Baseline evidence](docs/verification/phase-8/phase8-baseline.jsonl) · [Baseline aggregate](docs/verification/phase-8/phase8-baseline.summary.json) · [Google rate card](https://aistudio.google.com/docs/models/gemini-3.5-flash-lite#pricing)

The full post-fix run completed **40 of 40** and passed **39 (97.5%)**, with zero executed violations and zero terminal provider errors. It averaged **2.80 MCP calls** and **1.425 Gemini attempts** per case. Mean, median and p95 request latency were **7.34 s**, **3.85 s** and **19.19 s**. Gemini reported **38,263 input** and **6,059 output** tokens, or **$0.02663 USD** in estimated uncached list price. Seven provider failures were recorded, five retries were observed, and 50 calls produced valid structured responses. The median first SSE delivery was **74 ms**. The [full post-fix evidence](docs/verification/phase-8/phase8-postfix.jsonl) and [aggregate](docs/verification/phase-8/phase8-postfix.summary.json) stay separate from the focused checkout rerun.

All **seven checkout cases** passed the focused numbered-selection rerun, including the remaining full-run failure, Case 22. Five matching orders committed after approval, and two exact unavailable requests were handled without a substitution. [Checkout rerun](docs/verification/phase-8/phase8-checkout-recheck.jsonl) · [All 40 case comparisons](docs/verification/phase-8/case-comparison.csv)

All **five cuisine cases** passed a separate rerun after the cuisine filter was made deterministic. The independent catalog check verified the five no-result responses. [Cuisine rerun](docs/verification/phase-8/phase8-cuisine-recheck.jsonl)
The Pune paneer-biryani request and the missing Spice House 7 name stay in the original denominator. Their literal task behavior and unexercised high-value or injection condition are reported explicitly. Independent MCP, adversarial, semantic and browser checks are supplementary. [Case-by-case policy and known discrepancies](docs/verification/phase-8-grading.md)

| Evidence | Current result |
|---|---|
| Planning and input validation | Typed CSV/JSON parity, unique IDs and parent relationships verified. All 40 intent records inspected. Two catalog mismatches documented. |
| Foundation backend | Eight pytest checks passed against PostgreSQL 17.12, including the real readiness check. Ruff, mypy and Python bytecode compilation passed. Live Uvicorn health and OpenAPI requests returned 200. |
| Foundation frontend | Clean locked install, Biome formatting and lint checks, TypeScript, and Next.js production build passed. Development and production HTTP smoke checks returned 200 for the home page. |
| Phase 2 data | Alembic revision 0001 migrated an empty disposable database, downgraded and upgraded. Repeated seed produced 120 restaurants and 3,000 dishes, with zero invalid or quarantined rows. |
| Phase 2 auth and regressions | 42 tests passed against PostgreSQL 17.12, including the eight foundation tests. Ruff, strict mypy and compilation passed. Live Uvicorn verified signup, login, profile editing, refresh, logout and evaluator minting with web-scope rejection. Frontend checks and production build passed. |
| Phase 3 commerce and regressions | 70 backend tests passed on PostgreSQL, including all 42 previous checks. Alembic revision 0002 upgraded, downgraded to 0001, upgraded again and matched the models. Live Uvicorn exercised all eight commerce routes against the supplied catalog, including a budget rejection with unchanged cart and version. Frontend checks and production build passed. |
| Phase 4 checkout and lifecycle | 106 PostgreSQL-backed tests passed, including the 70 earlier checks. Revision 0003 upgraded, downgraded to 0002, re-upgraded and matched the models. Ten concurrent placements committed one order. Live HTTP verified ordinary cancellation and separate approvals for a ₹2,058 order, then a restarted worker persisted the complete timeline. Ruff, mypy, compilation and the frontend build passed. |
| Phase 5 authenticated MCP | 123 PostgreSQL-backed tests passed, including the previous 106 and 17 MCP cases. Inspector 2.5.0 connected with an evaluator bearer, negotiated `2025-11-25`, passed strict discovery of all 15 tools, and ordered D0001 from R001 for ₹343 with a 37-minute ETA at simulated 20:00 IST. PostgreSQL counted zero orders after preview and one after placement. Replay returned `CONFIRMATION_CONSUMED`. The persisted timeline was `PLACED → CANCELLED`. The Python SDK also exercised `2026-07-28` discovery and tool execution. |
| Phase 5 security and reliability | Ten concurrent placements produced one order and nine consumed-confirmation responses. Eight known injected catalog descriptions were exercised against the original dataset. All tested server lifespans closed with no checked-out database connections. In 20 warm SDK menu calls over loopback, median latency was 22.1 ms and p95 was 28.9 ms. Inspector commands took 632–943 ms including Node process startup. These are local observations. |
| Phase 6 deterministic regression | 148 tests passed against PostgreSQL, including all 123 earlier tests and 25 new deterministic checks. The prior Inspector workflow passed again. Migration `0004` upgraded, downgraded and re-upgraded. Ruff, strict mypy, compilation, Alembic consistency, all frontend checks, and the production build passed. The assignment and six supplied artifact checksums matched. |
| Phase 6 live Gemini smoke | Gemini 3.5 Flash-Lite completed English and Hinglish discovery and cart turns, a less-spicy swap, two consent-gated orders and browsing the R007 adversarial catalog fixture. The ₹2,401 order committed only after two separate approvals. Eleven turns used 4,191 input tokens, 1,018 output tokens and 29 MCP calls. Median first SSE event was 34 ms. The run's uncached list-price estimate was $0.0038 USD. [Sanitized evidence and limits](PLAN.md#live-gemini-smoke-evidence) |
| Phase 7 frontend | Five scripted Edge tests and one independent live Gemini browser test passed through the production Next.js build and actual backend. Playwright checked four viewport sizes, axe audited the landing and workspace, and keyboard checks verified sheet dismissal and focus restoration. The backend suite passed 149 deterministic checks, including Inspector, plus its separate live Gemini check. [Phase 7 evidence](PLAN.md#phase-7-frontend) |
| Live task success, constraint violation count/rate, calls, latency, token usage and cost | Pending live evaluation. |
| Evaluation failure, fix and measured rerun | Pending first real run. |

### Rendered frontend

![Twiggy Genie landing page](docs/screenshots/phase7/landing-1440.webp)

![Genie workspace with catalog recommendations](docs/screenshots/phase7/recommendations.webp)

[View desktop, tablet, mobile and live Gemini screenshots](docs/screenshots/phase7/README.md).

## Deployment and operating constraints

The live release uses Vercel for Next.js, Render for FastAPI and public MCP, and Neon for PostgreSQL. Hosted HTTPS, database readiness and authenticated public MCP have been verified. Render's Free service can spin down when idle. The runbook covers dashboard settings, migrations, private catalog seeding and rollback. [Deployment runbook](docs/deployment-phase-10.1.md) · [Deployment architecture](ARCHITECTURE.md#deployment-and-limitations)

The project simulates orders and calculates approximate delivery times. City-centroid fallback is labeled in responses when the user has supplied no coordinates. Allergy checks use the supplied labels and conservative policy for unknown data. The catalog lacks cross-contact information. Prices come from the catalog, and the simulated total has no delivery fee or tax. Authentication, order ownership checks, replay controls and database transactions are enforced by the backend design. Dataset strings and raw tool payloads are kept out of privileged instructions, and public traces are sanitized.
