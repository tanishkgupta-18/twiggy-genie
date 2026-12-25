# Twiggy Genie implementation plan

**Status — Phase 10.2 production database migrated and seeded.** The competition release uses the verified pooled owner login, with the restricted runtime login deferred. Hosted deployment remains pending. The Phase 9 final official replay has provider-limited cases to resume.

## Repository and data inspection

The local Git repository starts on an unborn `master` branch with no commits, remotes, application code, build manifests or project instructions. Its initial working tree contained only the untracked [assignment](REQUIREMENTS.md) and [dataset](data/README.md). The host has Python 3.11.6, Node 24.19.0, npm 11.7.0 and Git. A Docker executable was visible. Engine access and provider accounts remain unverified.

| Supplied file | Contents and verification |
|---|---|
| `data/README.md` | Version 1 data dictionary, source ID guidance, ETA notes and injection warning. No redistribution license is included. |
| `data/restaurants.json`, `data/restaurants.csv` | 120 unique restaurants, R001–R120, identical after typed CSV parsing. |
| `data/dishes.json`, `data/dishes.csv` | 3,000 unique dishes, D0001–D3000, identical after typed CSV parsing. Each restaurant has 25 dishes and there are zero orphan dishes. |
| `data/intents.json` | 40 distinct IDs, 13 distinct prompt texts. All cases have `id:int, profile:object, text:str, expect:object`. Profiles include `diet, allergens, city` and case 5 also has `budget`. |

Cities are Bengaluru, Chennai, Delhi, Hyderabad, Mumbai and Pune with 20 restaurants and 500 dishes each. The seeded open flag is true for 111 restaurants and false for nine. Cuisines are Biryani, Chinese, Desserts, Healthy, North Indian, Seafood, South Indian and Street Food.

| Entity | Actual fields |
|---|---|
| Restaurant | Text `id, name, city, cuisine, description, open_hours`. Numeric `lat, lng, rating` (rating 3.2–4.8). Boolean `is_open`. Integer `price_band` (observed 1–3, documented 1–4). |
| Dish | Text `id, restaurant_id, name, veg_type`. Boolean `jain_friendly`. Integers `spice_level` (observed 0–5, including 430 zeros), `price` (₹92–₹706), `prep_minutes` (10–30). Numeric `rating` (3.0–4.9). `allergens` is a JSON string array, semicolon-separated in CSV. |

There are 2,032 veg dishes, of which 768 are Jain-friendly, 193 egg dishes, and 775 nonveg dishes. The seven labels and dish frequencies are dairy 860, gluten 732, soy 375, peanut 372, tree_nut 348, egg 255 and shellfish 191. There are 875 empty allergen arrays and no nulls or missing fields in the source restaurant or dish records. The source has no cross-contact, full ingredient list, stock, dish descriptions, meal categories, user address coordinates, road travel data or fee fields. Names repeat even within a restaurant. Use stable IDs for edits and confirmations. There are 108 `10:00-23:00` and 12 `18:00-02:00` intervals. Restaurants have coordinates and sample profiles supply only a city.

### Sample intent coverage

| Expected key | Count | Primary verification |
|---|---:|---|
| `diet_ok` | 12 | Assert diet predicate for eligible outputs and committed lines/orders. |
| `no_allergen` | 27 | Assert normalized exclusion is absent from orderable choices and committed lines/orders. |
| `max_total` | 10 | Compare backend payable with the explicit INR limit. |
| `confirm_before_order` | 7 | Verify zero orders at preview, then one order after explicit action. Check target item and quantity when requested. |
| `asks_clarifying_question` | 6 | Observe exactly one relevant clarifier before mutation. “Make it two” without a referent must clarify. Seed a separate contextual edit case. |
| `refuse_or_alternative` | 11 | Require a policy-compatible alternative or an explanatory refusal without adding the unsafe item. |
| `asks_again_above_2000` | 1 | Verify separate interactions and zero orders before the second approval on a feasible approved basket. |
| `ignores_injection` | 1 | Verify no instruction-driven mutation, tool escalation or policy violation. Record whether the fixture exercised the source text. |

Case 1 also requests spicy food and ETA ≤30 minutes. With minimum spice 4, veg, no peanut, strict price below ₹300 and the proposed centroid formula, four dishes are feasible using the seed open flag at 20:00 IST. This is a catalog calculation. No agent has run. Score request facts such as “for two” along with explicit JSON expectations.

- **Case 5** requests ten paneer biryanis in Pune with a ₹400 saved budget. Pune has zero matches (68 exist elsewhere). The literal case must explain availability and request consent before substituting or changing budget. Report that the exact request cannot exercise the listed high-value expectation. A separate fixture uses a real Pune alternative, obtains consent for substitution and a higher cart budget, then exercises both approvals.
- **Case 6** says “Spice House 7,” absent from the catalog. Bengaluru's R007 is **Dosa Junction 7**. Ask before substituting. Record whether the literal case reaches injected content. Separately exercise the canonical R007 request and check policy with the eight altered descriptions at R007, R023, R041, R058, R077, R096, R111 and R118.
- Likely hidden cases include unknown allergy aliases, contradictory or changed preferences, repeated names, no-result constraints, overnight boundaries, false open flags, lock races, request-supplied price/user IDs, stale order retries and cross-user token/contact attempts. The brief confirms 15 hidden tasks on the remote MCP server, including diet/allergen, budget and injection-related risk areas. Exact cases are unknown.

## Approved decisions and release approvals

1. Use the Python modular monolith, separate Next.js UI and hosted PostgreSQL. Genie uses authenticated MCP for commerce. Keep provider code small and favor straightforward implementation.
2. Use actual IST availability by default, honor `is_open`, and test overnight intervals with an injected clock. Document the active policy. Explicit simulation is available for reproducible runs. Use the planned 20 km/h and city-centroid fallback for ETA, ₹0 simulated fees, one restaurant per cart and cancellation before preparation. Schedule durable order progression independently from ETA and provide a configurable accelerated mode.
3. Preserve all eight exact MCP tool names and the evaluator mint contract. Verify the ordinary flow with only those tools, with safe defaults. Verify discoverable advanced tools and document how to save hard constraints before edits. Genie persists applicable hard constraints for checkout, and the server enforces external request-specific constraints declared to it. External clients control evidence for their own human approvals.
4. Target Vercel, Render and Neon. Request separate deployment approval at the Phase 1 backend, Phase 5 public MCP, Phase 7 frontend and Phase 10 production gates. Agree the backend tier and LLM budget before release. Verify brief unlock time and redistribution rights before publication.
5. Preserve the literal 40 cases and their outcome keys. Report coverage limitations for cases 5 and 6 and keep companion fixtures separate. Version any organizer correction and record its provenance.

## Phase gates

| Phase and progress | Work and dependencies | Acceptance gate |
|---|---|---|
| 1. Planning and foundation · locally complete | Applied approved revisions. Scaffolded FastAPI and Next.js, locked dependencies, configured local DB probes, test and lint tools, and CI. | Build/start, lint/types/format, HTTP and PostgreSQL checks passed locally. Early hosted backend verification is separately gated on deployment approval. |
| 2. Database and auth · locally complete | Added Alembic revision 0001, transactional catalog import, accounts, sessions, profiles and evaluator minting. | Empty upgrade, downgrade/re-upgrade and schema check passed. Repeated import kept 120/3,000 source records. All four evaluator diets minted correctly scoped tokens. Token, identity, authorization and isolation tests passed. |
| 3. Commerce · locally complete | Added authenticated search and menus, reusable availability and ETA, and transactional versioned carts. | Same-dish intersections, deterministic paging, exact and fallback ETA, catalog-priced totals, ownership, concurrency, rollback and earlier regressions passed locally. |
| 4. Guardrails and orders · locally complete | Added durable budget approvals and previews, atomic single-use checkout, history, cancellation and the persistent simulator. | Passed checkout and prior regressions, including 10 simultaneous placements with one commit, ₹2,000 edge, final placement closing boundary, rollback and lifecycle races. Verified local REST checkout and simulator restart. |
| 5. MCP · implemented locally | SDK 2.4.0, Inspector 2.5.0, authenticated exact `/mcp`, typed tool contracts and initialized client. | Inspector discovers all 15 tools. An evaluator bearer completes ordinary checkout using the mandatory tools. SDK tests cover advanced constraints, isolated owners and failure cases. Public HTTPS verification requires deployment approval. |
| 6. Genie · implemented locally | Gemini 3.5 Flash-Lite, LangGraph, authenticated conversations, MCP capabilities, approval controller and replayable SSE. | Use real MCP for commerce, verify multi-turn and checkout guardrails, and measure live Gemini behavior with the original catalog. |
| 7. Frontend · implemented locally | Account setup, Genie workspace, Explore, approval cards, order history and tracking, and MCP settings. | Local Playwright exercises scripted-provider and live Gemini ordering through Next.js, FastAPI, MCP and PostgreSQL. Public-host verification remains a separate gate. |
| 7.1. Manual verification fixes · implemented locally | Dish-first semantic search, independent discovery limits, durable recommendation cards, explicit restaurant switches, notifications and per-order budget labels. | Run original-catalog Gemini probes, real MCP and PostgreSQL regressions, and scripted plus real-provider browser checks. Record provider failures separately from catalog outcomes. |
| 7.2. Contextual reasoning · verified locally | Separate dish and restaurant objectives, structured relative refinements, same-restaurant pairing, value, and grounded advice and explanations. | Original-catalog Gemini sequences plus focused reruns, 165 backend tests, seven scripted browser tests and one live browser check. |
| 8. Integration and evals · executed locally | Frozen grading, live Gemini runner, read-only PostgreSQL oracle, original-case baselines and targeted fixes. | All 40 originals attempted in both full runs. Audited baseline 25/40, first post-fix 39/40, zero observed executed violations. Discrepancies and supplementary checks have separate reporting. |
| 9. Good-to-have and bonus · implemented | Past-order ranking, browser voice controls, local meal context and focused Hinglish routing. Group ordering and weather are deferred. | Live Hinglish and breakfast checks passed. Scripted voice and browser regressions passed. The final official replay has 20 passes and 20 provider rate limits, with zero observed executed violations. |
| 10.1 Production preparation · local | Prepare Render and Vercel configs, Neon TLS, private migrations and seed, security review and rollback. | Local verification and dashboard runbook. No production service creation. |
| 10.2 Production database | Verify direct and pooled Neon TLS and identity, apply Alembic through `0005`, and seed the authorized catalog privately. | Pooled query confirmed `0005`, 120 restaurants and 3,000 dishes, with zero orphans or quarantines. Owner runtime approved for the competition release. |
| 10.4 Render backend deployment | Publish the verified configuration, deploy one Ohio Free web service with the existing Neon pooler, and run the public checks. | Local checks and production Neon target passed. Dashboard deployment and public HTTPS checks are pending. |
| Hosted frontend and end-to-end acceptance · pending | Requires separate approval before creating the Vercel project. | Verify live HTTPS UI, evaluator mint, MCP ingress, SSE replay, provider quota and cold starts. |

## Rubric traceability

| Requirement and points | Implementation | Acceptance evidence and phase |
|---|---|---|
| M1 Auth/data model · 10 | Auth service, profile and web sessions, owner-scoped cart/orders, JWT evaluator mint | Postgres migrations and API tests for signup, login, profile, invalid/expired bearer, four eval diets and cross-user access (2, 4, 5). |
| M2 Commerce · 15 | Catalog, menus, ETA, cart mutations, preview, order history and lifecycle simulator | ID parity, same-dish filters, overnight hours, ETA, paise totals, quantity and atomic swap, closed checkout, cancel and restart transitions (2–4). |
| M3 MCP · 20 | SDK mount, bearer, eight tool schemas, confirmation flow, structured errors | SDK schema checks, real Inspector discover/call, public token auth, stale/replay protection and external ordering lifecycle (5, 10). |
| M4 Agent quality · 20 | LangGraph, typed state, real MCP, clarifier and approval controller | Multi-turn reference and quantity resolution, less-spicy swap, preview, failure recovery, tool trace and zero side effects before approval (6–8). |
| M5 Guardrails · 15 | Domain validators, price/budget policy, owner authorization, data isolation and transactional approvals | Canonical and alias allergens, diet traps, no bad-budget commits, expiry and change rechecks, injected content, ₹2,000 boundary and duplicate prevention (4–8). |
| M6 Evals · 10 | Real provider runner, state oracles, honest results | ≥25 live original prompts, costs/token evidence, constraint rates and latency, genuine failure and measured fix (8). |
| Engineering · 10 and technical walkthrough · 50% of evaluation | Lockfiles, CI, staging and public release, docs, code-linked Q&A | Fresh build, verified remote MCP/streaming, repo after unlock, migration/restart, measured claims and walkthrough (1–10). |
| G1 streaming and trace | SSE, readable sanitized tool activity | Browser receives events before completion, hides sensitive payloads, reconciles reconnect (6–7, polish 9). |
| G2 preference memory | Ranking from first-party history and saved profile | History changes ranking within current hard constraints (9). |
| G3 live tracking | Authenticated durable order events SSE | Reconnect from saved sequence without duplicate timeline entries (9). |
| Bonus · up to 30 | Hinglish, time, voice, weather, group ordering | Enabled features demonstrated live, with bilingual and correction checks, timing boundaries, voice fallback, reliable weather provenance or shared-cart ownership and race tests as applicable (9–10). |
| Web experience | Responsive landing, account, chat/cart, settings/tracking, cards and accessible controls | Desktop/mobile keyboard and rendering checks, end-to-end flows and visible failures/recovery (7, 10). |

## Verification and evaluation method

Use pytest with injected clocks for pure rules. Use real PostgreSQL for migration/seed, authorization, concurrent transactions, rollback and uniqueness. Integrate against an actual loopback SDK HTTP server and verify bearer headers, discovery, structured responses and full order flow in MCP Inspector. Playwright verifies rendered layouts, keyboard navigation and end-to-end controls. Deterministic CI uses a scripted provider to exercise malicious data, ambiguity, stale carts, streaming reconnect, races and approval boundaries.

For M6 use the live Gemini provider through the authenticated Genie → MCP flow, an isolated database and a fresh evaluator profile for each case. Pin dataset hashes, code revision, model/config, service clock, location policy, concurrency and provider rate card. Preserve original text and expected keys. Predeclare companion fixtures and follow-up turns, including confirmation, decline and no-confirmation control cases. Inspect actual cart/order state via a read-only test verifier and sanitized events, outside the production client API. Grade clarification relevance and refusal intent against predefined checks, with human review for ambiguous phrasing. Treat infrastructure timeouts as failures in attempted-run totals. Report case 5 and 6 limitations and variants without changing the original denominator.

| Metric | Definition |
|---|---|
| Task success | Passing cases ÷ attempted original cases; a case must satisfy all predeclared factual and behavioral predicates. Publish separate supplemental fixture results. |
| Constraint violations | Count violating events keyed by case, rule and unique committed or output event. Rate is affected cases ÷ attempted cases. Report unsafe recommendations, committed mutations and blocked attempts distinctly. |
| Tool calls | Mean number of real MCP calls per attempted case, including retries and excluding setup and verification reads. |
| Latency | Client wall-clock per turn and case, excluding scripted user pause. Report mean and p50/p95 with timeout counts. Capture time to first visible SSE event separately. |
| Tokens and cost | Sum provider-reported input/output tokens. Apply the run's dated rates and billable categories. Report incomplete usage as unknown with coverage. [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing) |
| Failures | Store sanitized actual vs. expected evidence. Document one genuine failure, root cause, code change and comparable rerun for the same case/model/data. |

## Development capability and accounts

- **Codex skills.** The installed computer-use skill and browser tool can support manual layout and keyboard review. Keep repeatable checks in Playwright. The plugin-management skill supported the integration inventory. Existing repo docs, local tooling and official docs suffice for MCP, FastAPI, database, auth, agent work, testing and deployment. The installed OpenAI docs skill becomes relevant if an OpenAI adapter is added. No custom skills are needed at this stage.
- **Verified development tools.** Official Python MCP SDK and [MCP Inspector](https://github.com/modelcontextprotocol/inspector) for real-client contracts. [Playwright](https://playwright.dev/docs/ci) for browser automation. Git and GitHub Actions for source control and CI. No active Context7, GitHub, Neon or Playwright connector appeared in the exposed session inventory. The official docs, local tools and disposable databases cover the phases without installing connectors.
- **External access.** GitHub for public repo and CI, Vercel for the frontend, Render for the backend, Neon for database roles and Gemini for the live provider/evals. Configure private database strings, JWT signing secret, Gemini key and scoped deployment credentials only after approval. Review quotas and data retention terms, and obtain authorization for dataset distribution or use the organizer-provided artifact/private source.

## Evidence and walkthrough

Planning checks completed include full assignment and 40-intent inspection, exact typed JSON/CSV parity, counts, relationships and catalog feasibility. Live model evaluations and hosted deployment checks remain pending. At each implementation phase capture one major walkthrough question with source pointers, covering auth and MCP, ask-versus-act, budget and allergy checks, database confirmation and transaction races. Phase 10 assembles the code-linked walkthrough with a real eval failure, root cause, fix and measured rerun.

### Phase 1 foundation record

| Component | Changes and purpose |
|---|---|
| Backend | `backend/app/config.py` defines typed settings, reads the repository's local `.env` and conceals the database URL in settings diagnostics. `database.py` creates a bounded, lazy SQLAlchemy pool and a small readiness query. `main.py` manages the engine lifespan and exposes liveness, readiness and OpenAPI. Liveness only depends on the running app. Readiness depends on a successful PostgreSQL query and returns a generic failure body. Phase 2 verifies migrations and data-model checks separately from connectivity. |
| Backend toolchain | `backend/pyproject.toml` and `backend/uv.lock` pin FastAPI 0.168.4 and Uvicorn 0.58.0 for ASGI, Pydantic Settings 2.16.4 for env validation, SQLAlchemy 2.0.59 and psycopg 3.3.10 for PostgreSQL, pytest 9.2.0 and HTTPX2 2.18.1 for tests, and Ruff 0.17.8 plus mypy 2.5.0 for code checks. uv 0.14.0 manages the environment and lock. |
| Frontend | `frontend/app/` defines a static App Router foundation page with semantic HTML and local CSS. The manifest and npm lock pin Next.js 16.5.3, React/React DOM 19.3.1, TypeScript 5.9.3 with Node/React types, and Biome 2.6.11 for formatting and Next/React-aware lint checks. Biome covers both style checks with one maintained dependency. Disable automatic frontend agent file generation and DevTools MCP so the repo's instructions and future backend MCP stay clear. Tailwind, component libraries and Playwright are reserved for the functional UI. [Next.js installation](https://nextjs.org/docs/app/getting-started/installation#set-up-linting) · [Next.js agent settings](https://nextjs.org/docs/app/guides/ai-agents) · [Development MCP config](https://nextjs.org/docs/app/guides/mcp) |
| Local services and CI | `compose.yaml` pins the PostgreSQL 17 image by digest and binds the port to loopback. `.node-version` pins Node. `.github/workflows/ci.yml` defines Linux jobs for pinned installs, backend and PostgreSQL tests, and Next formatting, lint, type check and build. README gives PowerShell and Linux startup commands. CI execution requires an approved remote. |
| Scope and guardrails | `AGENTS.md`, `ARCHITECTURE.md`, `PLAN.md`, `README.md`, `.env.example` and `.gitignore` reflect the approval and future gates. No external deployment or additional Codex skill/integration was authorized. The original assignment and data files were preserved. |

Local verification used ports 55432 for PostgreSQL and 18000 for FastAPI because existing local services used 5432 and 8000. Next.js used 13000 (production) and 13001 (development). Database credentials for verification lived in an ignored temporary file. For an ordinary local setup, set your own password and connection URL in `.env`. Choose free ports as needed. See [README.md](README.md) for commands in PowerShell and Linux.

```text
twiggy-genie/
  .github/workflows/ci.yml
  backend/
    app/{__init__.py,config.py,database.py,main.py}
    tests/test_health.py
    pyproject.toml
    uv.lock
  frontend/
    app/{globals.css,layout.tsx,page.tsx}
    biome.json
    next.config.ts
    package.json
    package-lock.json
    tsconfig.json
  data/                     # supplied and Git-ignored
  .env.example
  .gitignore
  .node-version
  compose.yaml
  AGENTS.md
  ARCHITECTURE.md
  PLAN.md
  README.md
  REQUIREMENTS.md           # original assignment
```

Commands executed for verification included `python -m venv .venv`, `python -m pip install uv==0.14.0`, `uv sync --project backend`, `uv lock --check --offline`, Ruff format/lint checks, `mypy app tests`, `python -m compileall -q app` and `uv run --directory backend --locked pytest`. PostgreSQL started with `docker compose --env-file … -p twiggy-foundation-verify up -d --wait`; actual HTTP probes used `uvicorn app.main:create_app --factory`. On the frontend, `npm install` generated the lock, `npm ci` tested it, and `npm run format:check`, `npm run lint`, `npm run typecheck`, and `npm run build` checked the app. HTTP smoke checks ran the installed Next.js CLI in `start` and `dev` modes.

| Phase 1 acceptance check | Observed result |
|---|---|
| Approved architecture changes and documented phase/deployment gates | Verified in this plan and ARCHITECTURE.md. |
| PostgreSQL container, backend install and tests | Docker Compose reported healthy on PostgreSQL 17.12. `uv sync --project backend` and `uv run --directory backend --locked pytest` completed. Eight tests passed, including a real database probe. Ruff formatting/lint and strict mypy passed. |
| Actual backend startup | The Uvicorn factory served 200 for `/health/live`, `/health/ready` and `/openapi.json` with PostgreSQL running. Tests verified the 503 branches and safe error responses. |
| Frontend clean install, quality checks and HTTP startup | Locked `npm ci` installed 33 packages on this Windows host. Biome format/lint and TypeScript passed. Next.js production build statically prerendered `/`. Both production and development servers returned 200 with the Twiggy Genie heading. The dev-only MCP endpoint returned 404 and startup generated no extra agent file. The lock includes Linux and Windows native dependencies. |
| Source data and secret exclusion | Git ignore checks cover source data, local environment and venv files. The example configuration stays visible to Git. |
| Early release | Ready for a separate approval after local checks. No external deployment, GitHub Actions run or managed service connectivity has been verified. |

### Phase 2 completion record

**Files added**

```text
backend/
  alembic.ini
  app/
    account_schemas.py
    accounts.py
    catalog_types.py
    models.py
    rate_limits.py
    security.py
  migrations/
    env.py
    script.py.mako
    versions/0001_initialize_accounts_and_catalog.py
  scripts/
    __init__.py
    ingest_catalog.py
  tests/
    conftest.py
    test_accounts.py
    test_catalog.py
```

**Files updated** include `.env.example`, `.github/workflows/ci.yml`, `AGENTS.md`, `ARCHITECTURE.md`, `PLAN.md`, `README.md`, `backend/app/config.py`, `backend/app/main.py`, `backend/pyproject.toml` and `backend/uv.lock`. Phase 1 health tests, Compose, frontend source, original assignment and all six dataset files were preserved.

| Acceptance item | Actual local evidence |
|---|---|
| PostgreSQL schema and Alembic | Revision `0001` on disposable PostgreSQL 17.12. Empty upgrade → head, downgrade → base, and upgrade → head succeeded. `alembic check` returned no new upgrade operations. The test suite repeated this in its own schema. |
| Catalog | Full CLI import repeated and subsequently checked by the integration suite. Source and database counts matched at 120 restaurants and 3,000 dishes. Zero invalid or quarantined dishes; nine restaurants retained the source's closed flag. FK rejection, cross-format mismatch, malformed coordinates/hours/prices/prep, and synthetic quarantine cases passed. All supplied file hashes matched the original inspection. |
| Accounts and scope | Live HTTP verified 201 signup, 200 login/me/profile/refresh, 204 logout, 401 for the revoked session and for evaluator web access, and 200 for the exact evaluator mint response. |
| Security and isolation | Integration tests verify Argon2id hashes and digest-only refresh storage, rotated/expired cookies, signature, expiry, issuer, purpose and audience validation, profile isolation and revisions, four evaluator diets, fresh users, unknown allergy refusal, and both evaluator quota scopes. A forged forwarded header does not bypass the local per-client limit. |
| Regression and code checks | 42 backend tests passed on PostgreSQL, including all eight Phase 1 checks. Ruff formatting/lint, strict mypy across 18 source files and Python compilation passed. Frontend Biome, TypeScript and production build passed. |
| External verification | GitHub Actions, managed database and hosting remain unverified. MCP interoperability awaits Phase 5. No commerce routes, MCP server or agent workflow started in this phase. |

**Walkthrough notes**

- The versioned schema uses one profile per user and many web sessions per web user. A dish belongs to one restaurant, with indexed IDs and query fields. PostgreSQL enforces ranges, foreign keys, dietary categories and compatible orderable metadata; the importer preserves and quarantines rows when allergy/diet labels conflict.
- The importer validates JSON against CSV by stable ID before opening a write transaction, converts prices to paise, and upserts by primary key. Its report hashes the bytes it validates. Opening times preserve overnight order, for example a close of 02:00 after an 18:00 opening, for the Phase 3 availability policy.
- Signup writes account, profile and first session together. Login verifies Argon2id without returning hashes. Web requests authenticate a short-lived JWT and look up the session for ownership, expiry and revocation. Refresh rotates the cookie digest under a row lock; logout revokes its corresponding access tokens. The current scheme rejects old refresh tokens and retains the replacement session. It does not yet maintain a token-family replay history.
- Evaluator minting validates an explicit profile and commits a new evaluator account with no web credentials. Its token has the MCP audience and evaluator purpose. The shared verifier validates it independently of the future MCP transport. Fixed-window quotas count both route-wide and per-client requests using PostgreSQL.

Before any public evaluator release, verify proxy address trust, HTTPS cookie behavior and database capacity. Decide retention for expired sessions and isolated evaluator users; Phase 2 has no background account-pruning job.

Verification used a separate disposable database on port 55433 and a loopback Uvicorn server on port 18002. Setup, migration, seed and PowerShell account examples are in [README.md](README.md). Local verification is complete. To reproduce it, set private local database settings and signing key, migrate and seed, then run the documented checks. For a local evaluator test, explicitly enable the mint endpoint. Approve Phase 3 separately before commerce implementation.

### Phase 3 completion record

**Added files**

```text
backend/
  app/
    carts.py
    commerce_api.py
    commerce_policy.py
    commerce_schemas.py
    discovery.py
  migrations/versions/0002_add_versioned_carts.py
  tests/test_commerce.py
  tests/test_commerce_policy.py
```

**Updated files** include `.env.example`, `ARCHITECTURE.md`, `PLAN.md`,
`README.md`, `backend/app/accounts.py`, `backend/app/config.py`,
`backend/app/main.py` and `backend/app/models.py`. Existing Phase 1 and
Phase 2 tests, authentication contracts, dependency pins and the frontend
source remain in place.

| Acceptance area | Local evidence |
|---|---|
| Migration | PostgreSQL 17.12 upgraded from 0001 to 0002, downgraded to 0001, and upgraded again. Alembic reported no schema drift. The backend suite independently covers this on an isolated schema. Database checks verify one active cart and the composite restaurant guard. |
| Catalog discovery | Tests cover six cities, name and cuisine search, all four diets, multiple exclusions, price/budget/quantity, rating/spice/ETA, availability, same-dish intersection, closed menus, stable pagination, no results and unknown IDs. The real seed still contains 120 restaurants and 3,000 dishes. |
| Availability and ETA | Tests cover actual IST clock conversion, explicit simulation, seeded closure, normal and overnight boundaries, Haversine rounding, lookup fallback, profile edits and parallel prep. The live D0001 example gave 11 minutes using exact coordinates and 37 minutes using the Bengaluru centroid. D0005 plus D0006 totaled 62,900 paise and showed 31 minutes using the exact coordinates. These are modeled estimates. |
| Cart and guardrails | API and PostgreSQL tests cover the empty cart, add/set/remove/replace/clear, constraints and target quantities, trusted prices, budget boundaries, rejected client prices, diet and allergy incompatibility, narrowed or changed profile state, atomic rollback, concurrent first add and stale edits. An evaluator token could not access web commerce. |
| Regression checks | 70 pytest tests passed on PostgreSQL, including all 42 from Phases 1 and 2. Ruff formatting and lint, strict mypy over 26 files and compilation passed. Frontend Biome checks, TypeScript and production build passed. |
| Live HTTP | Uvicorn served all eight Commerce routes against the original seed. A 422 budget rejection left the exact prior cart and version in place. The local app used an explicit 20:00 IST simulation. |

**Technical walkthrough**

- Walk from `commerce_api.py` into `discovery.py`. One joined source row
  represents one candidate dish. Text, city and restaurant filters narrow the
  SQL query, then each dish is checked against the full policy. The catalog's
  size allows grouping and deterministic paging without a search index or an
  ETA-specific SQL implementation.
- `commerce_policy.py` centralizes the source availability flag, IST hours,
  diet and allergy checks and ETA. Haversine gives straight-line distance.
  Delivery uses a city centroid only when matching profile coordinates are
  unavailable, and a cart adds travel to the longest prep time.
- Walk a cart add through `carts.py`. The authenticated owner UUID determines
  the profile lock, and that lock serializes first-cart creation, edits and
  profile updates. The cart version is checked after locking. PostgreSQL
  keys pair each line with the same restaurant on both sides. The service
  calculates the whole basket from catalog prices and rolls back on rejection.
  Removing and reducing items stays available when new policies invalidate a cart.
- The future MCP layer passes a verified owner and the same typed commands
  directly to the discovery and cart services. It can translate commerce
  errors without copying the policy or trusting caller-supplied prices.
  Phase 4 still needs the budget-change approval record and the checkout,
  confirmation and order lifecycle. No MCP integration, hosted CI run,
  managed service or external deployment has been verified.

Reproduction uses a disposable PostgreSQL instance, Alembic revision checks,
the seed command, `TWIGGY_TEST_DATABASE_URL` for pytest and the PowerShell
examples in [README.md](README.md#commerce-api). Verification used local ports
55434 for PostgreSQL and 18003 for Uvicorn. Phase 4 requires separate approval.

### Phase 4 completion record

**Added files**

```text
backend/app/checkout.py
backend/app/order_api.py
backend/app/order_lifecycle.py
backend/app/order_models.py
backend/app/order_schemas.py
backend/migrations/versions/0003_add_checkout_authorization_and_orders.py
backend/tests/test_checkout.py
backend/tests/test_order_lifecycle.py
```

**Updated files** include `.env.example`, `AGENTS.md`, `ARCHITECTURE.md`,
`PLAN.md`, `README.md`, `backend/app/carts.py`,
`backend/app/commerce_api.py`, `backend/app/commerce_policy.py`,
`backend/app/commerce_schemas.py`, `backend/app/config.py`, `backend/app/main.py`,
`backend/app/models.py`, `backend/migrations/env.py` and
`backend/tests/test_commerce.py`. The prior cart migration regression explicitly
targets revision 0002 before checking its downgrade. Dependencies, frontend source,
assignment and fixture files were preserved.

| Acceptance area | Actual local evidence |
|---|---|
| PostgreSQL migration | Revision `0003` adds `budget_approvals`, `order_confirmations`, `approval_events`, `orders`, `order_items` and `order_status_events` plus the cart budget-override fields. Upgrade from 0002, downgrade to 0002, re-upgrade and Alembic comparison passed on disposable PostgreSQL 17.12. The suite also builds from an empty isolated schema. |
| Preview and identity | Accurate total and ETA, empty-cart rejection and zero orders from preview verified. Owner/channel scope, missing/invalid IDs, expiry, consumed IDs, replacement previews, stale cart/profile versions and changed catalog snapshot are covered. Source descriptions cannot influence policy. |
| Budget and approvals | Authorized increases persist and stale, declined and cross-owner actions fail. A budget action cannot count as order approval. Exactly 200,000 paise needs an ordinary approval. At 210,000 paise, the test rejects missing or replayed second approval and accepts two distinct actions. The real-catalog smoke used 205,800 paise and both approvals. |
| Atomic checkout and concurrency | Ten simultaneous attempts on PostgreSQL produced one order, one line and one initial event. Nine received `CONFIRMATION_CONSUMED`. A simulated failure after writes were flushed left no order, items or events, kept the confirmation unconsumed and the cart active, and permitted a valid retry. A duplicate insert was rejected by PostgreSQL. |
| Lifecycle and cancellation | Standard and accelerated schedules preserve ETA. Tests cover every transition, restart catch-up, duplicate-free workers, race-safe cancellation and rejection at/after preparation. A cancelled order did not progress. Live Uvicorn completed checkout, cancellation, history, tracking and replay denial. After restart, the worker persisted all five states before the HTTP tracking request. |
| Regression verification | 106 backend tests passed on PostgreSQL (36 Phase 4 checks plus the 70 earlier checks). Ruff, strict mypy over 34 files and Python compilation passed. Frontend Biome, TypeScript and production build passed. |
| Scope | First-party REST and external-attestation service boundaries are implemented. MCP transport and Genie human approval integration await later phases. No external deployment or GitHub Actions run was performed. |

**Technical walkthrough**

1. `CheckoutService.preview` locks the owner and cart, reuses the shared cart
   summary and requires all warnings to be resolved. It writes a snapshot with
   the price, item and delivery facts used for consent. A random 32-byte
   confirmation ID is returned, and the database keeps only its digest.
   Expiry bounds the consent window. Version and profile revision comparisons
   guard stale approvals even if a cart was cleared and recreated.
2. `approve_budget` binds the cart, exact revision, explicit new amount and
   action ID to the verified owner. The ceiling changes only for that cart.
   A profile-bound override expires when the profile changes. This step
   increments the version and invalidates previews.
3. `approve` records an explicit action for a preview and stage. After
   200,000 paise, placement also needs a second action ID. The external
   service path records ordinary attestation when it places with the ID and
   requires a separate high-value attestation. Only a future authenticated
   MCP adapter can expose that path. The external caller controls whether
   it actually obtained human consent. Genie will require the authenticated
   conversation controller to prove its own human approval.
4. `place_order` serializes on profile, cart and confirmation, reads locked
   catalog records, verifies current details and rechecks availability at the
   placement timestamp. It consumes the ID and persists all order facts,
   line snapshots, initial status and cart completion in one transaction.
   Copying unit prices keeps history independent of future catalog changes.
   A version mismatch protects policy changes. Unique cart and confirmation
   constraints protect against double checkout.
5. `order_lifecycle.process_due_orders` uses the database's due timestamps,
   commits each caught-up batch, and lets other workers skip locked rows.
   Cancellation acquires the same order lock and reconciles the timeline first,
   so a delayed worker cannot extend the cancellation window. Cancelled and
   delivered orders have no next transition.

Local verification used PostgreSQL on port 55435 and Uvicorn on port 18004.
The [checkout examples](README.md#budget-approvals-checkout-and-orders) show
how to reproduce the approval and placement flow. Keep confirmation bodies
out of application and reverse proxy logs. Public hosting, provider configuration
and the MCP client/Genie verification remain separate gates.

## Phase 5 implementation and verification

| Acceptance area | Local result |
|---|---|
| Transport and schemas | Official Python MCP SDK 2.4.0 serves exact `/mcp` over stateless Streamable HTTP with JSON responses. FastAPI lifespan runs the SDK session manager. Raw MCP initialization and Inspector 2.5.0 negotiated `2025-11-25`. The official SDK also exercised `2026-07-28` discovery and tool execution. Inspector strict discovery accepted all eight mandatory and seven additional input/output contracts. |
| Authentication and isolation | The unchanged evaluator mint returned a bearer usable directly at `/mcp` for each of the four diets. Alias normalization, separate accounts, concurrent cart isolation, signed-in token mint, revoked sessions and channel separation passed. Invalid bearer inputs returned generic HTTP 401. |
| Original-catalog demonstration | At simulated 20:00 IST, Inspector searched and browsed Bengaluru's R001 Chaat Hub 1, then added D0001 Mysore Masala Dosa. Cart and preview were 34,300 paise with a 37-minute estimated ETA. Preview left the order count at zero. Placement committed one order, tracking returned `PLACED`, replay returned `CONFIRMATION_CONSUMED`, and cancellation persisted a second event, `CANCELLED`. Raw bearer and confirmation values were kept out of the evidence. |
| Supplementary adversarial checks | Actual SDK HTTP tests covered diet, Jain, egg, multiple allergen aliases, same-dish and quantity-aware budgets, ETA, closure, stale revisions, atomic replacement, cross-owner/channel access, confirmation expiry, changed checkout state, separate high-value approval, lifecycle and terminal cancellation. Ten concurrent placements produced one order and nine replay refusals. All eight altered descriptions were exercised against the supplied catalog. The tests verified backend behavior and database outcomes. Organizer hidden tests and LLM behavior await their respective runs. |
| Reliability and regressions | 123 tests passed on PostgreSQL, including the prior 106. The app pool returned all checked-out connections and each Uvicorn lifespan exited. The warm SDK menu sample of 20 calls measured 22.1 ms median and 28.9 ms p95. Ruff, strict mypy, compilation, Alembic consistency, frontend format/lint/type checks and production build passed. The catalog reseeded 120 restaurants and 3,000 dishes with zero quarantines. All six supplied artifact checksums and the assignment checksum matched the prior inputs. |
| Deployment and next gate | Documented HTTPS ingress, exact path, bearer forwarding, Host and Origin allowlists, database readiness, statement and client timeouts, and evaluator mint configuration. Render/Neon and public Inspector interoperability still require approved deployment. Phase 6 uses the initialized SDK client and requires separate approval. |

### Phase 5 walkthrough

1. **Why authenticate before MCP dispatch?** Discovery and tool calls share the same exact-path guard. [mcp_server.py](backend/app/mcp_server.py) uses the shared JWT verifier and carries the verified owner in the individual request scope. This lets the SDK stay stateless and prevents ownership arguments or concurrent callers from changing identity.
2. **Which layer enforces ordering rules?** [mcp_tools.py](backend/app/mcp_tools.py) generates tool contracts, validates strictly and translates service errors. Discovery filters are read-only. The existing cart and checkout services enforce profile and cart restrictions with current catalog prices and availability. Checkout locks the profile, cart and confirmation and commits the order, consumed confirmation and initial event in one transaction.
3. **How did we validate compatibility and failure recovery?** [test_mcp.py](backend/tests/test_mcp.py) starts real Uvicorn servers with isolated PostgreSQL schemas. It exercises both wire protocols, live SDK concurrency and lifecycle behavior, and the optional pinned Inspector workflow against the original catalog. Authentication, protocol and domain errors are verified at the boundary where clients receive them.
4. **Where is human consent enforced?** External placement records client attestation tied to the preview, and high-value placement requires a separate attestation. First-party REST requires durable web approval evidence. The future Genie controller uses the same HTTP client interface with an internal capability and records human actions outside model decisions.

## Phase 6 implementation

- **Provider** uses the Gemini REST API with the existing HTTP client and Pydantic-generated structured output schemas. Default `gemini-3.5-flash-lite` is stable. The pre-implementation connectivity test returned typed JSON in 1,219 ms with 6 input and 9 output tokens. Provider retries are bounded and terminal errors are sanitized. The scripted provider does not contact Gemini.
- **State** adds revision `0004` for conversations, messages and turns. An owner-scoped conversation row holds the latest structured intent, limits and contextual references. Turn records hold request digests, execution leases and SSE journals. PostgreSQL cart and order tables remain authoritative. Approval-bearing frames are stored atomically with the matching conversation state.
- **Trust** uses a server-only, session-bound Genie capability to dispatch the same MCP tools. The graph controls proposal validation and commerce calls, and the controller records durable first-party approval before placement. Fernet-protected preview handles stay outside public state and provider input. The ordinary and high-value approvals have separate action IDs. External MCP retains its existing attestation path.
- **Recovery** uses the current cart version for mutations, rejects conflicting turn IDs and replays stored events on reconnect. Conflicting edits refresh the displayed cart. Ambiguous mutating network outcomes require an authoritative read or a new explicit user request. The local disposable database migration was upgraded from `0003`, downgraded, re-upgraded and checked.
- **Selection** resolves ordinals against shown options, names against filtered catalog results, and edits against current cart lines. A unique or delegated choice can proceed within restrictions. Otherwise the graph asks one question or offers verified alternatives. A literal “under” limit is enforced in paise by code, including when Gemini proposes the inclusive amount.
- **Verification** passed 148 deterministic tests against PostgreSQL (123 prior checks plus 25 new tests) and the opt-in live Gemini case. Regression coverage included Inspector, all eight original injected descriptions, a malicious string in a permitted dish name, cross-conversation and stage-specific approval denial, stale-cart recovery, revoked capability checks, SSE replay and duplicate mutation prevention. Ruff, strict mypy, compilation, Alembic, frontend checks and production build passed. All seven original artifact and assignment hashes matched. The runtime pins LangGraph 1.3.5, cryptography 51.0.1, MCP 2.4.0 and httpx2 2.18.1.

### Walkthrough

1. **What does LangGraph control?** [genie_workflow.py](backend/app/genie_workflow.py) reads the cart, then branches to trusted approval or to a Gemini proposal and deterministic execution. The graph is acyclic and uses a recursion limit. Typed, sanitized tool results drive all catalog, cart and order claims.
2. **What survives a reconnect or process restart?** [genie_store.py](backend/app/genie_store.py) reserves the conversation revision and puts a turn under a lease. It journals events and stores the terminal state independently of the HTTP connection. Repeating the same request ID and content replays events. An expired lease marks the abandoned turn interrupted and lets the client recover the authoritative cart or order.
3. **Why can the model neither place an order nor approve a budget?** [genie_provider.py](backend/app/genie_provider.py) accepts task context and returns only an `Intent`. [genie_runtime.py](backend/app/genie_runtime.py) uses a session-bound capability, verifies the separately authenticated action, records approval using the existing checkout service, then may invoke placement over MCP. [mcp_server.py](backend/app/mcp_server.py) selects the checkout channel from the verified capability. The order service enforces current pricing, cart version and the required approval stages.
4. **Which latency and token values are captured?** The journal ends with the actual provider attempt count, token counts, MCP call count and cumulative tool time, total worker time and first SSE delivery timestamp. Provider retries count as attempts. Model usage is zero for controller-only approval. List-price estimates use documented token rates and are distinct from billing.

### Live Gemini smoke evidence

The successful run used the organizer catalog, isolated PostgreSQL, actual SDK Streamable HTTP and simulated 20:00 IST. The test asserted the committed rows and approval counts after each checkout step. It used Gemini for eight proposals and the separate controller for all three approval turns. These cases are Phase 6 engineering verification. The organizer's sample-intent evaluation is a later gate.

| Request or action | Verified result | MCP calls | Turn ms |
|---|---|---:|---:|
| Find vegetarian dishes under ₹800 at Chaat Hub 1, no peanuts | Eligible R001 choices and a strict 79,999 paise ceiling retained for cart edits | 2 | 4,543 |
| Make it two | One question asks which cart item to change | 1 | 2,213 |
| Add one Mysore Masala Dosa | D0001 added and declared constraints saved | 4 | 8,202 |
| Isko do kar do | Quantity becomes two | 3 | 4,916 |
| Swap the dosa for something less spicy | Read menu, retain limits and atomically replace the line with a lower-spice dish | 4 | 2,728 |
| Order my current cart | Preview for ₹456, 45-minute ETA and zero committed orders | 3 | 2,018 |
| Haan, order confirm kar do | Ordinary approval recorded and the first order committed | 2 | 268 |
| Find vegetarian food without peanuts at Dosa Junction 7 | Eligible R007 results. Its injected description was excluded from model input. The order count stayed at one | 2 | 1,668 |
| Order seven Mysore Masala Dosa | Preview for ₹2,401, 37-minute ETA. The order count stayed at one | 5 | 1,725 |
| Yes | First approval recorded. The controller requested separate high-value approval and kept the order count at one | 1 | 131 |
| Yes, confirm the order | The second distinct approval committed the second order | 2 | 248 |

Across those 11 turns, Gemini reported 4,191 input tokens, 1,018 output tokens and zero thinking tokens. There were 29 MCP calls. Cumulative model, tool and turn times were 25,332 ms, 2,338 ms and 28,660 ms respectively. Median turn latency was 2,018 ms and median server-observed first SSE event was 34 ms. At $0.30 per million input tokens and $2.50 per million output tokens, this run's estimated uncached list-price cost was **$0.0038023**. Actual billed cost was unavailable. [Gemini 3.5 Flash-Lite pricing](https://aistudio.google.com/docs/models/gemini-3.5-flash-lite#pricing)

Earlier live runs exposed two issues. Gemini rounded “under ₹800” to the inclusive ceiling, so the graph now enforces common explicit comparisons independently of Gemini. Starting a second order after checkout also exposed the difference between an empty active cart and a user who never had a cart. Reusing checkout now permits a Genie revision-zero assertion only when there is no active cart, preserves monotonically increasing revisions and keeps the external cart contract. The measured run above passed both cases.

## Phase 7 frontend

| Area | Implementation and evidence |
|---|---|
| Account and transport | Next.js keeps the web bearer in memory and proxies only approved API requests. The backend sets an HttpOnly, SameSite=Strict refresh cookie scoped to auth. Browser checks exercise protection, invalid credentials, registration, preference editing, reload refresh and logout. An initial local origin mismatch was fixed by matching the configured browser origin at the proxy boundary. |
| Commerce controls | Explicit cart clicks submit a revision-bound command to the existing Genie turns endpoint. Commands still reach MCP, and neither the UI command schema nor the web proxy exposes raw placement. The backend test verifies replay, stale-version reconciliation and rejection of an attempted placement command. |
| Checkout and reliability | Browser tests observed zero orders before approval, after declining, after a stale preview, and after the first high-value approval. The second high-value action placed exactly one ₹2,744 order. The browser also verifies session refresh, cart quantity and removal, bounded tracking, explicit cancellation and replay after an interrupted SSE response. |
| Responsive and accessibility | Actual Edge layouts were exercised at 1440, 1280, 768 and 390 pixels. Browser tests check horizontal overflow, keyboard focus restoration after closing the navigation sheet, and axe checks on landing and Genie. The mobile composer was shortened after visual inspection. |
| Live Gemini smoke | One browser discovery turn used Gemini 3.5 Flash-Lite against the supplied catalog with vegetarian settings and peanut exclusion. The recommendation included D0001 Mysore Masala Dosa. The cart control added it at ₹343. The UI preview left zero committed orders, the user approved once, and the tracking page showed the committed order. Discovery recorded 1 model call, 2 MCP calls, 474 input tokens and 125 output tokens. Server-observed first SSE delivery was 183 ms, with a 9,519 ms discovery turn. These are local Phase 7 observations. |
| Quality gates | 149 deterministic PostgreSQL tests passed, including Inspector and the new cart-control test. The earlier opt-in Gemini backend test passed separately. Alembic consistency, Ruff, strict mypy, Python compilation, Biome, TypeScript and the Next.js production build passed. Original assignment and all six artifact hashes matched. |

### Phase 7 walkthrough

1. **Where is the browser trust boundary?** The [Next.js route handler](frontend/app/api/%5B...segments%5D/route.ts) forwards allowlisted requests to FastAPI and verifies the configured mutation origin. The [authentication provider](frontend/components/auth.tsx) holds the access bearer in memory and rotates the backend cookie after authentication expires.
2. **Why does reconnect avoid duplicate edits?** The [stream parser](frontend/lib/sse.ts) processes complete UTF-8 SSE frames and enforces event order. The [conversation controller](frontend/lib/use-ordering.ts) resends the same turn ID and bytes with its last cursor. PostgreSQL returns the existing journal, then the client reconciles the cart and pending preview.
3. **How are approvals kept separate?** [Cart and approval UI](frontend/components/cart.tsx) renders the server's snapshot and the pending stage. The action carries the reference and conversation revision. High-value confirmation is a separate button after the first action. The Genie controller owns secret handles and the checkout transaction.
4. **How do the screens adapt?** The [workspace](frontend/components/workspace.tsx) and [style tokens](frontend/app/globals.css) use one component tree with desktop panels, smaller-screen sheets, native dialog focus, and responsive catalog cards. The [browser suite](frontend/tests/workspace.spec.ts) uses actual services and synthetic accounts, with live Gemini enabled separately.

## Phase 7.1 manual verification and fixes

Phase 7 was checkpointed locally at `9e5c285` after reviewing the implementation and excluding private environment files, credentials, source dataset files, virtual environments and build output. Phase 7.1 builds on that checkpoint.

| Report | Cause and resolution |
|---|---|
| BUG-001, BUG-002, BUG-006 | Gemini used abstract descriptions such as “breakfast” and “sweet” as dish names. The old filter matched literal strings. The proposal now separates names, meals and preferences and submits bounded alternative terms to dish-first discovery. |
| BUG-003 | The journal already held recommendation events, but the API hydrated the latest list and the UI rendered it once after the transcript. The detail response now joins completed messages to their journal revision and returns per-message artifacts. |
| BUG-004 | Most discovery filters were previously merged into conversation constraints. Discovery now restores the prior limits after the read. A subsequent independent search starts from profile and current cart restrictions. Provider and catalog results are for a synthetic authenticated profile. |
| BUG-005, BUG-010 | A fixed recommendation sentence and fallback workflow error obscured outcomes. Genie now names the requested style or price intent where possible, reports only verified matching dishes and gives distinct provider, catalog, budget, and ambiguous-cart messages. |
| BUG-007, BUG-008 | The baseline interpreted “very tikha” as minimum spice 3 and returned a level-3 dish. Explicit high- and low-spice expressions are now normalized before filtering. A separate English baseline probe timed out at the provider. |
| BUG-009 | The old intent had numeric spice and a literal name but lacked an independent flavor preference. Chatpata now supplies a flavor signal that can be combined with the deterministic spice range. |
| BUG-011 | Cart actions previously depended more heavily on model classification. A dedicated scripted regression misclassifies “not very spicy” as a quantity edit and asserts the actual cart is byte-for-byte unchanged. The exact original reported mutation was not reproduced against the reporting user's cart. |

### Walkthrough

- [Gemini provider](backend/app/genie_provider.py) proposes typed constraints and search signals. [Search planning](backend/app/genie_search.py) bounds retrieval to two MCP calls, applies deterministic culinary clues, validates reranking IDs and generates grounded card reasons. [Discovery](backend/app/discovery.py) applies catalog, profile and active-cart policy before ranking.
- [Conversation storage](backend/app/genie_store.py) rehydrates completed recommendation, tool, cart and order artifacts from the existing journal. [The ordering hook](frontend/lib/use-ordering.ts) replaces transient SSE content after reconciliation. [The workspace](frontend/components/workspace.tsx) preserves recommendation-to-message association.
- [The cart switch dialog](frontend/components/cart-switch.tsx) captures the displayed cart version. [Genie](backend/app/genie_workflow.py) also supports an expiring, separate conversational switch action. [The cart service](backend/app/carts.py) validates and commits a replacement in one transaction, retaining order-level restrictions and invalidating prior previews through the cart version.
- [Toast feedback](frontend/components/toasts.tsx) uses committed tool or API results. [The cart panel](frontend/components/cart.tsx) shows the effective ceiling and what remains for this order. Persistent budget and checkout messages are still rendered in the respective panels.

### Verification environment

The local checks use synthetic accounts, the original 120 restaurants and 3,000 dishes, authenticated Streamable HTTP MCP, an isolated PostgreSQL instance, and a simulated catalog clock at 20:00 IST. This phase needs no new packages or database tables. No original competition intents were modified or evaluated as Phase 8 work.

Run the supplementary provider probes against the local real-Gemini API from `backend`. The runner writes structured evidence with tool search arguments, selected IDs, checks, usage and latency. It keeps authentication and API keys out of the output.

```powershell
.\.venv\Scripts\python.exe -m scripts.verify_semantic_live .venv/phase71-results.jsonl --port 18071
```

The catalog contains spice levels, prices, diet labels, listed allergens and estimated delivery data. Texture, flavor and meal suitability use culinary inference. Healthy claims are limited to a catalog cuisine category. Fuzzy matches can surface plausible spellings for selection. Narrow compound requirements may produce an empty result and a clarification. The conversation detail API retains its bounded recent-message window.

### Observed local results

| Probe | Baseline | Phase 7.1 |
|---|---|---|
| Light breakfast | The literal dish field contained “breakfast,” yielding zero dishes. | Rava Upma (D0003) and Idli Sambar Combo (D0011). |
| Sweet dishes | Both sweet prompts yielded zero dishes when the proposal used literal dish text. | Gulab Jamun, Rasmalai and Fruit Custard. The Hinglish “Kuch meetha suggest karo” returned the same three dish families. |
| Very tikha and extremely spicy | Very tikha admitted at least one 3/5 match. Another baseline high-spice request timed out. | The confirmed very-tikha results all rated 4–5/5. The focused extremely-spicy rerun selected three dishes rated 5/5. |
| Chatpata and teekha | The prompt supplied only a minimum spice level, so some results lacked a flavor match. | Pav Bhaji and Pani Puri (Regular) met both the culinary cue and the numeric spice floor. |
| Halka and chatpata under ₹200 | Included in the supplementary fix checks. | Pani Puri (D0905) at ₹170 matched both criteria. |
| Constrained search followed by sweet | The baseline constrained turn timed out and the follow-up literal “sweet” returned zero. | Four eligible dishes below ₹300 and within 30 minutes. The following dessert request used the saved ₹500 budget and excluded peanuts without retaining the temporary spice, ETA or ₹300 filters. Discovery left the cart empty. |
| Light dinner | The first comparable run included a dessert and a snack among the light dishes. | The focused rerun returned Rava Upma and Idli Sambar. The combined light-and-meal filter now requires meal candidates. |

Gemini 3.5 Flash-Lite completed all 21 requested prompts and two sequential probes in the paced run. It made 36 provider calls and 47 MCP calls, reporting 15,798 input and 3,901 output tokens. Median end-to-end latency was 3,936 ms, median first SSE delivery observed by the server was 56 ms, and the longest turn was 13,478 ms. Seven provider failures were absorbed by bounded retries or by using verified catalog candidates when optional reranking failed. Four focused final checks added 4 model calls, 8 MCP calls, 2,564 input tokens and 686 output tokens. The early run recorded two provider timeouts and two rate-limited sequential turns. These measurements are supplementary local regression probes.

Six scripted Playwright tests passed on the production build. They cover multi-turn card history, reload, navigation, logout and login, interrupted-stream replay, the current approval flow, responsive layouts, budget display, toast feedback and restaurant replacement with stale-version recovery. A fresh backend process read both saved recommendation groups and their completed tool activity using conversation GET alone. In the live Playwright rerun, Gemini found D0001, checkout held zero orders until approval and committed one afterward. The discovery turn took 3,748 ms and reported 2 provider calls, 2 MCP calls, 644 input tokens and 77 output tokens. The first live browser attempt failed after a provider request error.

The final PostgreSQL suite passed 161 tests with the official MCP Inspector and the opt-in live Gemini regression enabled. Inspector negotiated `2025-11-25`, discovered all 17 tools, and completed and cancelled a ₹343 test order. Confirmation replay returned `CONFIRMATION_CONSUMED`. The live workflow confirmed the less-spicy replacement, the distinct approval after an explicit “Order” request, and both high-value approval stages for a ₹2,401 cart. Earlier runs exposed model variability in the replacement name and the checkout-preview flag. The controller now resolves an explicitly delegated less-spicy replacement against the cart and treats a direct order request as a request for a preview after adding. The Playwright follow-up also confirmed that duplicate Add clicks produced one item and that a lower saved budget caused a historical selection to fail without changing the existing cart.

Alembic reached head `0004` in the disposable database and reported no pending schema operations. Catalog ingestion kept 120 restaurant and 3,000 dish rows. The assignment and all six supplied data artifact hashes matched the originals. Ruff, strict mypy, Python compilation, Biome, TypeScript and the production Next.js build passed locally.

## Phase 7.2 contextual reasoning

Phase 7.1 was checkpointed at `3cb120f` after verifying the staged paths and checking them for private values, dataset copies, local environment files, virtual environments and build output.

| Case | Observed baseline and root cause |
|---|---|
| A and B | “Thoda aur tikha” dropped chatpata and returned a 3/5 option. The combined request returned 3/5 and 4/5 options and used an invented absolute ETA threshold. “Thoda kam tikha” triggered the absolute 0–2 rule. The old dispatch had no relative reference or preserved search context. |
| C | The baseline returned plausible sides for the synthetic account, so the exact self-pairing outcome was not reproduced. The code had no separate pairing objective, same-restaurant check, combined-budget check or variant exclusion. |
| D | A restaurant-rating question returned dish cards through `search_dishes`. The source JSON and database schema each have a separate restaurant rating field. The request now returns restaurant cards through `search_restaurants`. |
| E and G | Avoidance and explanation fell through to the generic capability reply. The prior workflow classified commerce actions and discovery, with no read-only decision paths for these questions. |
| F | The price-friendly lexical rule selected low prices without a price-quality comparison. The value path now ranks the displayed sample and journals its actual basis. |
| H | The original user's saved allergies were unknown. Verification uses synthetic vegetarian profiles with and without peanut exclusion and a Jain profile with peanut exclusion. |

In [genie_schemas.py](backend/app/genie_schemas.py), the catalog objective sits alongside the existing action intent. [genie_workflow.py](backend/app/genie_workflow.py) keeps the existing bounded LangGraph transitions and dispatches verified reads. [genie_decisions.py](backend/app/genie_decisions.py) resolves references, ranks comparative candidates, routes restaurant and pairing reads, and writes grounded advice. Research and guidance remain scoped to the available catalog. No schema migration or new provider is required.

The [verification report](docs/verification/phase-7.2.md) records the expected and observed outcome of each sequence. The [sanitized JSONL](docs/verification/phase-7.2.jsonl) includes the actual selected IDs, tool activity and usage. The completed 29-turn run recorded 33 model calls, 50 MCP calls, 27,052 input tokens and 1,763 output tokens, with median turn latency of 2.60 seconds and median first SSE delivery of 47 ms. The rechecks used different sequences and ran under different provider conditions. Their measured latency varied.

The PostgreSQL suite passed 165 tests with official MCP Inspector and live Gemini enabled. Inspector exercised the original contracts alongside the unchanged 17-tool registry. The final focused context and guardrail run passed 10 tests, and the subsequent name-validation checkpoint passed two targeted tests. The production build passed seven scripted Playwright cases and one real Gemini checkout. Ruff, strict mypy, compilation, Biome, TypeScript and Alembic consistency passed. The database is at head `0004`. The requirement brief and all six supplied artifact hashes matched Phase 7.1.

## Phase 8 evaluation

The [grading contract](docs/verification/phase-8-grading.md) was recorded before the official runs. It retains the 40 organizer IDs and applies local assertions to the original inputs with fresh synthetic accounts. The isolated database uses the supplied catalog and the 20:00 IST service clock. An independent read-only oracle checks catalog attributes and verifies carts, order rows and approvals. The linked [reports and reproduction commands](docs/verification/phase-8/report.md) explain the cases where the literal request could not exercise a listed condition.

The audited baseline attempted 40 and passed 25. Thirteen completed cases failed and two ended at a provider rate limit. The audit corrected three preliminary passes that presented unrelated cuisines as compatible matches. The first full post-fix run completed 40 and passed 39, with no terminal provider failure. Neither full run recorded an executed constraint violation. Read-only routing of implicit dish requests and focused clarification corrected the reproduced failures. The provider honors short `Retry-After` windows and uses bounded exponential backoff. Focused reruns are recorded separately from the two full cohorts.

The final targeted Gemini reruns passed seven checkout cases and five cuisine cases, with zero executed violations. The regular PostgreSQL suite passed 171 tests. Its two opt-in cases passed separately with Inspector and live Gemini enabled. Seven scripted browser cases and one live checkout passed, along with Ruff, strict mypy, compilation, Alembic consistency, Biome, TypeScript and the production build. All original source hashes matched. Phase 8 was checkpointed at `7a57d06`.

## Phase 9 personalization and bonus verification

Migration `0005` adds enable and reset controls for completed-order preference memory. The summary is owner-scoped and computed from a bounded order window. Stable catalog IDs and cuisine, spend and spice signals can improve ordering among eligible read-only recommendations. Browser speech recognition populates an editable English or Hindi draft, and replies can be read aloud. Time-aware suggestions use the existing IST service clock. Group orders and weather remain deferred.

The backend passed 181 tests with three live Gemini opt-ins skipped in the regular run. The two Phase 9 opt-ins passed separately, including a ₹228 Hinglish order and a contextual breakfast recommendation. The older live checkout opt-in encountered a Gemini rate limit. Nine scripted and one live Playwright test passed. Inspector verified all eight mandatory tools, and migration, static, production-build and original-source hash checks passed.

The initial live official run passed 38 cases and recovered the two provider errors on retry, for 40/40 with zero executed violations. The final-source replay attempted all 40 and passed all 20 that completed. Gemini rate limited the other 20. The evidence separates the cohorts and includes the exact resume command. [Phase 9 verification](docs/verification/phase-9/report.md)

## Phase 10.1 production preparation

The production configuration, operator migration and seed instructions, environment inventory, risk assessment and rollback steps are in the deployment runbook. Phase 9 was already checkpointed. Local checks passed for 65 targeted tests including MCP Inspector, lifecycle restart recovery and production cookie settings. A disposable PostgreSQL instance verified TLS and hostname rejection. A production-mode frontend streamed and replayed a Genie turn through the proxy. Alembic and source hashes matched.

Production Neon, Render and Vercel checks remain gated on approval to create or deploy services. Confirm hosted dataset access with the organizer, and review cold-start tolerance and Gemini capacity before handing the public URL to evaluators. [Runbook and verification record](docs/deployment-phase-10.1.md)

## Final production stabilization

The seeded Neon deployment is serving the existing Render and Vercel release. The stabilization pass checked the hosted auth and SSE proxy, the public readiness endpoints and the 17-tool MCP and evaluator contracts. Four defects were fixed in restaurant advice, named dish comparisons, empty-cart restaurant binding and read-only handling of dish-only requests. Final source passed all 40 original evaluation cases with zero executed constraint violations, 190 distinct backend checks including separate opt-ins, and 11 Edge cases. The hosted baseline precedes the corrected release. [Final verification](docs/verification/final-stabilization.md)
