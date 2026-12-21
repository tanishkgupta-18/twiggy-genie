# Twiggy Genie

Twiggy Genie is an AI food-ordering project for the India AI Open. A commerce backend serves a seeded restaurant catalog, carts and simulated orders. An authenticated remote MCP server exposes those operations to external assistants. Genie, the first-party web assistant, uses the same tools for natural-language discovery, cart revisions, checkout and order tracking.

**Current status:** Phase 1 is complete and verified locally. FastAPI serves process and PostgreSQL health probes. Next.js serves a foundation page. The commerce, authentication and MCP examples below describe later phases.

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

The root `.venv` holds the pinned uv tool, and uv creates `backend/.venv` for the application and test tools. Set `POSTGRES_PASSWORD` in `.env` to a private local value and update `DATABASE_URL` accordingly. The connection URL uses `postgresql+psycopg://USER:PASSWORD@127.0.0.1:5432/DATABASE`; URL-encode password characters that are reserved in URIs. Use a local PostgreSQL instance or start the loopback-only Compose database from the root.

If another project uses port 5432, set `POSTGRES_PORT=55432` and use that port in your database URL. If port 8000 or 3000 is in use, pass a free `--port` to Uvicorn or Next.js and open the corresponding address.

```powershell
docker compose up -d --wait
.\.venv\Scripts\uv.exe run --directory backend --locked uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000 --reload
```

In another PowerShell window, from the repository root, start the frontend.

```powershell
npm.cmd --prefix frontend run dev -- --hostname 127.0.0.1
```

Open [the frontend](http://127.0.0.1:3000). [Liveness](http://127.0.0.1:8000/health/live) returns 200 whenever the FastAPI process serves requests. [Readiness](http://127.0.0.1:8000/health/ready) returns 200 after a PostgreSQL query succeeds and 503 if the URL is absent or the database cannot be reached. [OpenAPI](http://127.0.0.1:8000/docs) lists the implemented probes. Stop dev servers with Ctrl+C and run `docker compose stop` to retain local database data.

On Linux, use `python3.11 -m venv .venv`, substitute `./.venv/bin/python` and `./.venv/bin/uv` for the Windows paths, and use `npm` instead of `npm.cmd`.

Database migrations and dataset ingestion start in Phase 2. Obtain the files from the organizer's [assignment](REQUIREMENTS.md) and extract them into `data/`. The seed includes 120 restaurants and 3,000 dishes across Bengaluru, Chennai, Delhi, Hyderabad, Mumbai and Pune. Import the JSON canonically and verify the CSV copies after normalization. The evaluator uses the original `data/intents.json`. Preserve the assigned IDs. The local data directory is Git-ignored pending redistribution permission.

Phase 1 uses `APP_ENV`, `DATABASE_URL` and the local Compose settings. The remaining entries document future phases. Next.js loads its own environment from `frontend/.env.local` when browser-to-backend calls are introduced; only public URLs belong in `NEXT_PUBLIC_*` variables.

| Settings | Purpose |
|---|---|
| `POSTGRES_USER`, `POSTGRES_DB`, `POSTGRES_PORT`, `POSTGRES_PASSWORD` | Local Compose database credentials and loopback port. |
| `APP_ENV`, `DATABASE_URL`, `MIGRATION_DATABASE_URL`, `DATASET_DIR` | Environment, runtime and migration connections, and local source path. Resolve the dataset path from the process working directory. |
| `JWT_SECRET`, `JWT_ISSUER`, `GENIE_PREVIEW_ENCRYPTION_KEY`, `WEB_ACCESS_TOKEN_TTL_SECONDS`, `EVAL_TOKEN_TTL_SECONDS`, `CONFIRMATION_TTL_SECONDS` | Token signing, encryption of transient Genie preview handles, and separate access/checkout lifetimes. |
| `EVAL_TOKEN_ENABLED`, `EVAL_TOKEN_LIMIT_PER_IP_PER_MINUTE`, `EVAL_TOKEN_LIMIT_GLOBAL_PER_MINUTE` | Enable public test mint in the judging environment and bound tenant creation. |
| `ALLOWED_WEB_ORIGINS`, `ALLOWED_MCP_HOSTS`, `ALLOWED_MCP_ORIGINS`, `MCP_INTERNAL_URL`, `MCP_PUBLIC_URL`, `NEXT_PUBLIC_API_BASE_URL` | Browser and MCP endpoint configuration. Set exact production origins and accepted MCP hosts. |
| `CATALOG_SERVICE_CLOCK`, `CATALOG_SIMULATED_LOCAL_TIME` | `live` defaults to actual Asia/Kolkata time. `simulation` requires an explicit local time. Both use the seeded open flag and opening hours, including overnight hours. |
| `ORDER_SIMULATION_MODE`, `ORDER_ACCELERATED_STEP_SECONDS` | Separate settings for order-status progression. Accelerated mode shortens state transitions while delivery estimates still use prep and distance. |
| `LLM_PROVIDER`, `GEMINI_MODEL`, `GEMINI_API_KEY` | Server-side provider configuration. Live runs use an authorized key and pin the model. |

## Evaluator token and MCP

Once deployed, use the service base URL in place of the loopback address. In PowerShell, mint a fresh test user using the evaluator endpoint.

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

The response is `{"token":"<bearer>"}`. The endpoint accepts `veg`, `jain`, `eggetarian` and `nonveg`. Treat the token as a credential. Each successful mint creates a fresh profile and gives access to its MCP tenant. Signed-in users will be able to issue an external client token for their own account in settings.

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

Other REST routes include `GET /api/profile`, `GET /api/restaurants`, `GET /api/cart` and `GET /api/orders/{order_id}` using the web access bearer. For example, use `GET /api/restaurants?city=Bengaluru&max_price=500` with that bearer. The evaluation bearer is scoped to MCP.

## Tests and evaluations

Run the foundation checks from the repository root. For the real database test, set `TWIGGY_TEST_DATABASE_URL` to your local `DATABASE_URL` in the PowerShell session. The real database test skips when that variable is absent.

```powershell
.\.venv\Scripts\uv.exe run --directory backend --locked ruff format --check app tests
.\.venv\Scripts\uv.exe run --directory backend --locked ruff check app tests
.\.venv\Scripts\uv.exe run --directory backend --locked mypy app tests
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
| Commerce, auth and real MCP client tests | Planned for later phases. |
| Live task success, constraint violation count/rate, calls, latency, token usage and cost | Pending live evaluation. |
| Evaluation failure, fix and measured rerun | Pending first real run. |

## Deployment and operating constraints

The planned release uses Vercel for Next.js, Render for the backend and Neon for PostgreSQL. Each deployment requires separate approval. Verify the backend foundation first, public /mcp after Phase 5, the primary frontend experience after Phase 7, and the final integrated release in Phase 10. Render can use the repository root, a build command of `python -m pip install uv==0.14.0 && uv sync --project backend --locked --no-dev`, and a start command of `uv run --directory backend --locked --no-dev uvicorn app.main:create_app --factory --host 0.0.0.0 --port "$PORT"`. Set Python 3.11 and the private Neon `DATABASE_URL` with TLS metadata, and set readiness to `/health/ready`. This is a proposed host configuration. Local startup uses the same application factory. See [deployment architecture](ARCHITECTURE.md#deployment-and-limitations).

The project simulates orders and calculates approximate delivery times. City-centroid fallback is labeled in responses when the user has supplied no coordinates. Allergy checks use the supplied labels and conservative policy for unknown data. The catalog lacks cross-contact information. Prices come from the catalog, and the simulated total has no delivery fee or tax. Authentication, order ownership checks, replay controls and database transactions are enforced by the backend design. Dataset strings and raw tool payloads are kept out of privileged instructions, and public traces are sanitized.
