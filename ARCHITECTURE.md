# Twiggy Genie architecture

**Approved for phased implementation.** The exact evaluator contract comes from [REQUIREMENTS.md](REQUIREMENTS.md). Catalog facts and discrepancies are in [PLAN.md](PLAN.md). Implementation status and authorized scope are tracked there.

## System and technology

```mermaid
flowchart LR
    Web[Next.js web app] -->|HTTPS and chat SSE| API[FastAPI REST and chat]
    API --> Genie[LangGraph workflow]
    Genie -->|Structured generation| Gemini[Gemini adapter]
    Genie -->|Python SDK client, user-scoped bearer| MCP[Streamable HTTP /mcp]
    Client[External MCP client] -->|User bearer| MCP
    API --> Commerce[Commerce services]
    MCP --> Commerce
    Commerce --> DB[(PostgreSQL)]
    Genie -->|Conversation and approval records| DB
    Tick[Order simulator] --> Commerce
```

Run FastAPI REST, the MCP mount, authenticated chat and the lifecycle simulator in one deployable Python service. Give each boundary its own typed schemas and map them to shared discovery, cart, checkout and order services. Genie uses the SDK client over actual Streamable HTTP, including when both endpoints share a host. Browser cart and approval actions in the Genie surface use the same MCP dispatch path. REST exposes independently usable commerce endpoints backed by the same rules. The model gets a narrow set of typed operations and no network credentials or database access.

| Layer | Selection and trade-off |
|---|---|
| Python backend | FastAPI and Pydantic for REST and validated models, SQLAlchemy 2 with psycopg and Alembic for explicit transactions and upgrades. Use PostgreSQL in local integration tests for the same locking and constraints as hosted Neon. |
| MCP | Official Python SDK 2.4.0 serves stateless Streamable HTTP with JSON replies and typed structured results. The FastAPI lifespan runs the SDK session manager alongside the order simulator. Local interoperability was exercised with the Python SDK and MCP Inspector 2.5.0. [Python SDK ASGI guide](https://github.com/modelcontextprotocol/python-sdk/blob/main/docs/run/asgi.md) · [MCP transports](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports) |
| Agent | LangGraph for explicit ask, act and approval transitions. Use a small provider interface for typed proposals and usage, backed by Gemini and a scripted test adapter. Persist workflow state in the application schema and start with bounded operations and timeouts. A general autonomous tool loop would make placement and retry behavior harder to audit. [LangGraph overview](https://docs.langchain.com/oss/python/langgraph/overview) · [Gemini structured outputs](https://ai.google.dev/gemini-api/docs/structured-output) |
| Web | Next.js App Router, React, TypeScript, Tailwind CSS, shadcn/ui and Lucide. Use authenticated fetch for SSE and render cards from validated event payloads. Vercel hosts the web app. |
| Infrastructure | Render for the backend and Neon for the database. PostgreSQL handles durable simulator schedules and write concurrency. The v1 catalog fits indexed SQL and bounded text matching. Queues, Redis, vector search and separate services add operational overhead without a requirement. |

Proposed repository layout uses `backend/app/{api,core,models,schemas,services,mcp,agent}`, `backend/{migrations,scripts,tests}`, `frontend/{app,components,lib}`, `data/`, `evals/` and `.github/workflows/`. Put guardrails with the services that enforce them. Add a focused docs page only when it can replace repeated detail. Keep HTTP, MCP and provider adapters independently testable.

## Catalog and business rules

- Seed JSON as canonical and assert CSV parity during data validation. Preserve restaurant and dish IDs. Upsert by stable ID in one transaction and keep orders immutable. Reject duplicate IDs, orphan rows and unknown closed/open representations. Quarantine unsafe dish metadata before making it orderable. Import validates source rating bounds, positive prices and prep, spice 0–5, restaurant band 1–4, and actual overnight time format. Coordinate seeding with app startup and avoid concurrent catalog writes in v1.
- City is an exact canonical city after case-insensitive normalization. Search and cart use the profile city. City changes invalidate proposals and require removing incompatible items. Address is free text plus optional paired coordinates; estimate with user coordinates when provided, otherwise the centroid of seeded restaurants in that city and return an approximation indicator. Reject invalid coordinates and unrecognized cities. No required geocoder.
- ETA in minutes is max dish prep (parallel prep) plus ceiling of distance-based minutes at a provisional 20 km/h. Use Haversine distance and a minimum one-minute travel time. Search ETA uses a single eligible dish. Cart ETA uses all current lines and is recomputed after edits. No road traffic, fees, tax, inventory or payment data are supplied. Payable amount is the sum of quantities times catalog prices; show INR and use integer paise internally. Treat user limits with inclusive semantics unless the user explicitly requests a strict bound, which is represented as the greatest acceptable paise or minute below the boundary. The example “under 300” is evaluated against `max_total: 300` with the stricter parsed cap.
- The default availability policy uses actual Asia/Kolkata time and checks the `open_hours` interval with inclusive start and exclusive end. An overnight interval extends into the next day. A seeded `is_open: false` always blocks ordering in both modes. `CATALOG_SERVICE_CLOCK=simulation` requires an explicitly configured `CATALOG_SIMULATED_LOCAL_TIME` and still checks the interval and seeded flag. Inject the clock in tests. Recheck availability at mutation, preview and placement. Expose the active policy in readiness/configuration metadata and on catalog and checkout surfaces. For judge runs confirm the intended policy before publishing and disclose any explicit simulation and its time in the evaluation notes. Token/preview expiry uses a separate UTC clock.
- Diet compatibility is `veg → veg`, `jain → veg AND jain_friendly`, `eggetarian → veg or egg`, `nonveg → veg, egg or nonveg`. Intersect saved and turn-scoped restrictions; do not downgrade Jain or vegetarian choices through conversational requests. Account preference edits are deliberate and invalidate the preview. Exclusion terms from the request can only strengthen saved allergy restrictions. A predefined canonical alias map includes peanut/peanuts, tree nut/tree nuts and dairy/milk; maintain overlapping categories separately and ask about ambiguous terms such as “nuts” or use an explicitly selected safe union. Unknown exclusions or incomplete catalog metadata cannot be silently cleared. A valid empty source allergen list means no listed allergens, with no cross-contact guarantee. Quarantine rows with missing, unknown or internally contradictory labels and flag explicit ingredient conflicts in names conservatively. Do not infer allergen safety from cuisine or prose.
- Profile default budget guides discovery and is the initial spend ceiling. To add beyond it, explicitly accept a higher per-cart ceiling without changing the profile. A lower cap expressed in chat or supplied through MCP becomes a persisted hard ceiling before the agent mutates the cart. Narrowing takes effect immediately and can leave the current cart with a warning. Raising the cap needs an explicit, separately recorded budget-change action; Genie does this outside the model. Rejected adds and replacements are atomic. A removal or quantity decrease that reduces violations remains possible, with warnings and checkout blocked until the remainder passes. The ₹2,000 rule applies independently of any budget approvals.
- Apply item-level diet, allergen, spice, price and ETA predicates to the **same** eligible dish when listing restaurants. Search using the requested quantity to calculate candidate basket cost. Rank with stable tie-breakers and retain IDs in context. Cuisine is a restaurant attribute and dish name matching is independent. Distinguish an unavailable exact match from a proposed substitute. Resolve equally plausible references before mutation. One active cart per user and one restaurant per cart. Switching restaurants requires an explicit cart clear or replacement action that displays the impact.
- Search and menu filters are read-only and expire with the call. Genie resolves hard order-wide restrictions (diet, allergens, maximum payable, ETA and applicable spice bounds) and persists them through MCP before mutating. Relative requests such as “less spicy than that paneer” constrain the selected replacement. Explicit checkout quantity requirements can be represented as per-dish quantity targets once their IDs are resolved, including a clearly scoped change such as “make it two.” Mutations respect target bounds and may stage an incomplete order. Preview and place require fulfilled quantity targets and recheck the full cart with the current profile. Update conflicting quantity targets only on an explicit user edit. Active cart-wide restrictions and targets are included in the preview and versioned. External clients use the discoverable `set_cart_constraints` tool before mutation when the user supplies hard order constraints. The backend always enforces saved profile restrictions, catalog rules and declared cart constraints. It has no visibility into text that an external client withholds or passes solely as search filters.

## Data and concurrency

Phase 2 implements `users`, `profiles`, `web_sessions`, `rate_limit_windows`,
`restaurants` and `dishes` in Alembic revision `0001`. Phase 3 adds `carts`,
`cart_items` and `cart_quantity_targets` in revision `0002`. Phase 4 adds durable checkout
and order records in `0003`. Conversation entities describe a later phase. Relationships use UUID owners and
source-string restaurant/dish IDs. PostgreSQL stores monetary amounts as bigint
paise, profile diet as a checked string mapped to a Python enum, and auth
timestamps as timezone-aware timestamps. Source availability and parsed local
opening boundaries remain independent. The rate table uses a route, hashed client
bucket and UTC minute as its composite key, with a window index for cleanup.

```mermaid
erDiagram
    USER ||--|| PROFILE : has
    USER ||--o{ WEB_SESSION : authenticates
    USER ||--o{ CART : owns
    RESTAURANT ||--o{ DISH : lists
    RESTAURANT o|--o{ CART : serves
    CART ||--o{ CART_ITEM : contains
    DISH ||--o{ CART_ITEM : references
    CART ||--o{ CART_QUANTITY_TARGET : constrains
    DISH ||--o{ CART_QUANTITY_TARGET : references
    CART ||--o{ CONFIRMATION : previews
    CART ||--o{ BUDGET_APPROVAL : authorizes
    USER ||--o{ CUSTOMER_ORDER : owns
    RESTAURANT ||--o{ CUSTOMER_ORDER : serves
    CART ||--o| CUSTOMER_ORDER : converts
    CONFIRMATION ||--o| CUSTOMER_ORDER : authorizes
    CUSTOMER_ORDER ||--|{ ORDER_ITEM : snapshots
    CUSTOMER_ORDER ||--|{ ORDER_EVENT : records
    USER ||--o{ CONVERSATION : owns
    CONVERSATION ||--o{ MESSAGE : contains
    CONFIRMATION ||--o{ APPROVAL_EVENT : receives
    CONVERSATION o|--o{ APPROVAL_EVENT : records
```

| Table | Columns, integrity and indexes |
|---|---|
| Users, profiles, web sessions | UUID user PK, normalized unique login email, password hash, kind and timestamps. Profile PK/FK user ID, address, paired lat/lng, city, diet enum, normalized allergen array, optional default budget in paise, profile revision. Web session UUID, FK user, hashed rotating refresh credential, expiry and revoked time. Eval users get profile rows and no login credential. |
| Restaurants, dishes | Source IDs as PKs, typed columns for source fields, FK dish to restaurant, parsed local open/close times, orderable metadata status. Index restaurants by city/cuisine and dishes by restaurant and diet. Use checks for coordinate ranges, valid enums, ratings, spice, monetary and prep ranges. Names are display text. Allergen arrays have a validated seven-label domain and no duplicates. |
| Carts, cart items, cart quantity targets | Owner-scoped, versioned active carts with stored diet, allergy, ETA, spice, budget and quantity constraints. Composite restaurant keys bind both item and target rows to the cart and matching dish. Quantities are 1–99. A cart may carry a default-budget override for one profile revision. |
| `budget_approvals` | Same-owner cart foreign key, version, profile revision, original and approved ceilings, timestamp and per-owner unique action ID. One budget approval per displayed cart version. |
| `order_confirmations`, `approval_events` | UUID preview reference, unique token digest, owner and cart-version binding, profile revision, canonical JSONB snapshot, exact total, channel, expiry, invalidation and consumption. One event per preview and stage. Per-owner action IDs are unique within the approval table. The service also rejects reuse across budget and checkout actions. |
| `orders`, `order_items`, `order_status_events` | Unique cart and confirmation IDs, with a composite FK binding the order to the correct preview, cart and owner. Restaurant name, delivery and line item details are copied at placement. The schedule, status, due transition and ordered history persist. History is indexed by owner and creation time. An index over due transitions feeds the worker. |
| Conversations, messages | UUID conversation plus owner, revision, typed workflow state and bounded turn reservation with expiry. Messages have role, turn ID, sequence, bounded text/structured display payload and status. Use unique turn/action IDs with per-owner lookup, and an owner/recent index. Keep current cart and approvals authoritative in their own tables. Historical preference analysis uses past orders initially. |

Use UTC timestamps and preserve the open-hours timezone separately. Scope all reads and updates by owner and use same-owner composite references for irreversible records. Use explicit transactions and a consistent lock order: profile, cart, confirmation, order for related checkout writes. Profile edits and order/cart mutations serialize on the same owner. Workers lock order rows only. Use a database lease or idempotent mutation key for application retries where appropriate; placement relies on the unique cart and confirmation FKs. Replacement is one transaction. No transaction is held across an LLM call or a UI interaction.

Cart reads hold a shared profile lock for a consistent multi-query snapshot. A write
locks the owner's profile and active cart before validating the optional revision,
including when the first edit creates a cart. Versions advance on successful
changes and remain unique across cart resets for an owner. Clear marks the
cart abandoned. A new cart receives a higher version so a delayed request for the
old cart cannot match it. Removing the final item retains the restaurant binding
and active constraints until explicitly cleared. Add, increase and replace
validate the full resulting cart. Reductions and removals can proceed when profile
or catalog changes have invalidated the remainder. Failed mutations roll back
both line changes and versions. Quantity targets are independent validated records,
which allow a staged incomplete basket and block over-target increases.

## Authentication and security

```mermaid
sequenceDiagram
    participant W as Browser
    participant N as Next.js auth route
    participant A as FastAPI auth
    participant D as PostgreSQL
    W->>N: Register or log in
    N->>A: Submit credentials
    A->>D: Create user and session or load hash
    A-->>N: Short-lived access JWT and HttpOnly Set-Cookie
    N-->>W: HttpOnly refresh cookie and access JWT
    W->>A: Bearer-authenticated profile or chat
    A->>D: Verify subject and web session state
    W->>N: Refresh or log out
    N->>A: Rotate or revoke session
    A-->>N: New access JWT or revocation
```

Use Argon2id and generic login failure messages. Signed JWTs have validated issuer, audience, algorithm, subject, expiry and scoped purpose. Web and external MCP tokens have different audiences. Store the browser access token in memory and use a Next.js auth route with a secure HttpOnly, SameSite cookie for the rotating refresh credential. Validate browser Origin on cookie-bearing actions; direct REST and SSE use a short-lived bearer and exact CORS origins. The authenticated Genie service issues a short-lived MCP-scoped capability tied to the authenticated web session, with an internal channel claim. The public token endpoint issues an external MCP token and can never mint the internal Genie claim. App tokens and capability material never enter model or trace payloads. Validate web session state for internal calls and use least-privilege database roles. [OWASP password storage](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html) · [JWT best practices](https://www.rfc-editor.org/rfc/rfc8725)

Phase 2 returns refresh credentials only via a path-scoped HttpOnly, SameSite=Strict
cookie, with Secure enabled in staging and production. The future Next.js auth
route will proxy this flow. The server stores a digest of each high-entropy refresh
credential and uses a PostgreSQL row lock when rotating it. A consumed cookie fails
on replay. The replacement keeps the original absolute session expiry. Web bearer
checks include the stored session owner, expiry and revocation, so logout also
invalidates existing web access tokens tied to that session. Evaluator users have
no login credentials, web session or refresh path. JWTs use a pinned HS256
algorithm, strict single-audience validation, the configured issuer, and an
explicit purpose. The validator also checks the persisted user kind. The evaluator
mint is disabled unless explicitly enabled. Phase 2 verifies the future MCP
credential at the shared validator boundary.

The account handlers use PostgreSQL fixed-minute counters for per-IP and global
quotas. They use the connection's client address and do not parse forwarded
headers themselves. Configure trusted proxy addresses at the server boundary
before hosting. Limit expensive Argon2id work to two concurrent operations per
worker. Return generic credential/database/validation failures and send
`Cache-Control: no-store` on account and evaluator responses.

Preserve public `POST /api/eval/token` semantics. Allocate a fresh isolated user per successful request, deny access to web/admin functions, and use configurable TTL, IP and global quotas against a shared rate-limit store (Postgres counters initially). Use a release setting so only approved environments expose it. Return 429 and Retry-After for sustained overage. Avoid a credential gate or undocumented evaluator header. Apply per-route body, quantity, pagination and execution limits, user quotas for model calls, and trusted proxy configuration. Redact secrets, addresses, tokens, raw prompts and approval handles in logs. Keep a bounded retention policy for transient evaluator accounts and rate records, protecting recent runs and order foreign keys.

Tool descriptions and instructions are code-owned. Omit raw restaurant descriptions from Genie's model context, expose policy-checked structured catalog fields, and render catalog text as escaped plain text in clients. External MCP results can omit descriptions since the brief does not require them. Treat all remaining text as data, require policy-checked IDs and bounded schema fields, and have no model-callable placement or approval tool. Make prompt-injection regression checks assert database outcomes and tool allowlists. Audit order creation and approval transitions with correlation IDs and non-secret identifiers.

## Commerce API and MCP interfaces

```mermaid
flowchart LR
    Request --> Auth[Verify principal and scope]
    Auth --> Validate[Validate input and owner context]
    Validate --> Service[Commerce service]
    Service --> Guardrails[Catalog and policy checks]
    Guardrails --> Store[(Query or transaction)]
    Store --> Response[Typed response or domain error]
```

REST JSON endpoints use `/api` and bearer auth except signup, login, session refresh, evaluator tokens and probe routes. Proposed statuses are 200 for reads/actions, 201 for resource creation, 401 for missing or invalid JWT, 404 for absent or other-user resources, 409 for stale/conflicting state, 422 for invalid inputs or policy denials, and 429 for quotas. Return `{error:{code,message,details,request_id}}` with sanitized details.

| Verb and path | Request → response |
|---|---|
| POST /api/auth/signup, /api/auth/login | Email/password → JSON `{token}` plus the HttpOnly refresh cookie. Signup creates an empty profile. |
| POST /api/auth/refresh, /api/auth/logout | Cookie → rotate and return `{token}`, or revoke and clear with 204. |
| GET /api/auth/me | Web bearer → authenticated user's `id` and `email`. |
| POST /api/auth/mcp-token | Signed-in user explicitly requests an external client token in settings → short-lived external MCP bearer bound to the issuing web session. This route is outside the agent tool allowlist. |
| GET, PATCH /api/profile | Own profile by web bearer. Patch fields are `address, city, lat, lng, diet, allergens, budget`; budget is integer rupees. Returns those fields plus `revision`, incremented only after a persisted change; no caller-specified owner. |
| POST /api/eval/token | Required body `{diet,allergens,city,budget}` using integer rupees, accepts all four diets → exactly `{token}`. |
| GET /api/restaurants, /api/restaurants/{restaurant_id}/menu | Read-only paged search/menu → structured summaries, eligible dishes, next cursor and active availability mode. Menus are browsable when the restaurant is closed. |
| GET /api/cart, POST /api/cart/items | Current cart → cart or null; add `{dish_id,quantity,expected_version?}` → updated cart. |
| PATCH, DELETE /api/cart/items/{dish_id} | PATCH takes `{quantity,expected_version?}`. DELETE takes optional `expected_version` in the query. Both return the current cart summary. |
| POST /api/cart/replace, /api/cart/clear | Replace with `{old_dish_id,new_dish_id,quantity,expected_version?}` → cart. Explicitly clear with optional `{expected_version}` → `{cart:null}`. |
| POST /api/cart/constraints, /api/cart/budget-confirmations | Constraints persist narrowing limits and explicit quantity targets. A budget increase requires `{cart_id,expected_version,new_max_total_paise,action_id,acknowledged:true}` on the budget authorization route. |
| POST /api/orders/preview, /api/orders | Generate preview from current cart; place with `{confirmation_id}` and matching durable web approval evidence. Same checkout service as MCP. |
| POST /api/orders/approvals | First-party user action `{preview_ref,stage,action_id}` → record matching first/second approval against current preview. Genie uses its conversation action endpoint below. |
| GET /api/orders, /api/orders/{order_id} | Paged order history or order details, current status and timeline. |
| POST /api/orders/{order_id}/cancel | Optional reason → updated order or state conflict. |
| POST, GET /api/conversations; GET /api/conversations/{id} | Create, list or fetch owned conversations and recent messages. |
| POST /api/conversations/{id}/turns | `{turn_id,text}` → SSE stream. Reconcile from saved state after disconnect. |
| POST /api/conversations/{id}/actions | Authenticated UI/text action `{action_id,preview_ref,stage}` or equivalent typed cart/budget input → result or stream. Raw “yes” is recognized from the user-message channel in the exact pending state. |
| GET /health/live, /health/ready | Process liveness and bounded database connectivity. Alembic checks schema alignment separately. |

Phase 3 applies discovery predicates to the same source dish through
`discovery.search_restaurants` and `discovery.get_menu`. Search defaults to the
profile city, and an explicit city allows browsing elsewhere. Cart edits still
require that the restaurant match the profile delivery city. In search, `query`
matches restaurant or dish names, `restaurant_name` and `dish_name` narrow
independently, and cuisine is a case-insensitive exact label. City names use the
catalog normalization. `min_rating` refers to the restaurant. `max_price`
is a per-dish rupee limit. `budget` applies to `quantity × unit price`, subject
to any lower saved ceiling. Use `strict_budget=true` for a strict request cap.
Menus apply saved diet and allergy restrictions and the requested item filters.
They allow browsing above a saved budget. Ranked restaurants use descending
rating and stable source ID. Eligible dishes use price, prep time and source
ID. Each search card includes up to five matches. The cursor is a stringified
offset into results for the same query and catalog/clock conditions.

`commerce_policy.DeliveryPolicy` supplies the live or explicit simulation
clock and converts Haversine distance into minutes. Exact coordinates are used
only in the matching city, otherwise the city centroid is flagged as
approximate. Travel is rounded up and has a configurable minimum. Item ETA is
prep plus travel. Cart ETA uses maximum prep plus travel, irrespective of
quantity. Changing profile city without new coordinates clears the old
coordinates. The API returns `service_clock` and an approximation flag on
relevant estimates. Catalog text descriptions remain stored and are omitted
from commerce DTOs. Empty source allergen lists indicate no catalog labels.

The REST handlers pass the authenticated UUID, validated models and delivery
policy to these services. The MCP adapter calls the same functions
and `CartService` methods with a verified owner. Use a database session scoped
to each request and translate `CommerceError` into the transport's typed error
shape. The service owns cart mutation commit/rollback. Authentication and
the evaluator token contract remain under the Phase 2 routes.

```mermaid
sequenceDiagram
    participant C as MCP client
    participant M as SDK HTTP mount
    participant A as Auth verifier
    participant S as Commerce service
    C->>M: Initialize / tools/list / tools/call with bearer
    M->>A: Verify bearer, audience and session where applicable
    A-->>M: Authenticated principal or denial
    M->>M: Validate typed arguments and route tool
    M->>S: Execute using verified principal
    S-->>M: Typed result or domain denial
    M-->>C: Streamable HTTP JSON-RPC response
```

### MCP tools

Tool argument objects reject unknown fields and use strict JSON validation. Required fields appear without `?`. Source IDs are strings such as `R001` and `D0001`. Cart IDs, preview references and order IDs are UUIDs. A confirmation ID is an opaque, bounded string. Quantity is an integer from 1 through 99, and addition defaults to one. Edit revisions refer to the current version returned by the cart. Budget and price filters use integer rupees. Result amounts and argument names ending in `_paise` use integer paise.

Common menu filters available to both discovery tools are `query?:str`, `dish_name?:str`, `diet?:Diet`, `exclude_allergens?:list[Allergen]`, `max_price?:int`, `min_spice?:int`, `max_spice?:int`, `max_eta_minutes?:int`, `limit?:int` and `cursor?:str`. Pagination defaults to 10 and is capped at 50.

| MCP tool | Typed input fields | Success data |
|---|---|---|
| `search_restaurants` | Common menu filters plus `city?:City, cuisine?:str, restaurant_name?:str, budget?:int, strict_budget?:bool, quantity?:int, min_rating?:number, open_only?:bool` | `{restaurants:list[RestaurantMatch],next_cursor:str/null,service_clock:str}`. Open-only defaults to true and strict budget defaults to false. |
| `search_dishes` | Search filters plus `queries?:string[]` (up to 8), `cuisines?:Cuisine[]` (up to 6), `restaurant_id?:string`, `max_total_paise?:int`, `ranking?:relevance/price/rating/eta`, `distinct_names?:bool`, and `limit?:int` (1–20) | `{matches:[{dish,restaurant,match}],next_cursor,service_clock}`. Alternative dish queries and cuisine signals are ORed. Exact cuisine, city, restaurant, diet, allergen, spend, ETA and spice filters still constrain every match. The tool is read-only. |
| `get_menu` | `restaurant_id:str` and common menu filters | `{restaurant:RestaurantSummary,dishes:list[DishSummary],next_cursor:str/null,service_clock:str}`. Closed menus can be browsed and show restaurant availability. A dish without a current ETA has a null ETA. |
| `add_to_cart` | `dish_id:str, quantity?:int, expected_version?:int` | `Cart`. First successful add creates an active cart. |
| `view_cart` | `{}` | `{cart:Cart/null,restaurant:RestaurantSummary/null}`. |
| `preview_order` | `{}` | `Preview` including `confirmation_id`. Re-preview creates a fresh pending preview and invalidates older ones. |
| `place_order` | `confirmation_id:str` | `Order`. Expires and consumes atomically. |
| `track_order` | `order_id:UUID` | `Order` with status events. |
| `cancel_order` | `order_id:UUID, reason?:str` | `Order` with cancelled state or state conflict. |
| `update_cart_item`, `remove_from_cart` | `dish_id:str, expected_version:int` plus required `quantity:int` for update | `Cart` after edit. |
| `replace_cart_item` | `old_dish_id:str,new_dish_id:str,quantity:int,expected_version:int` | `Cart` after atomic swap. |
| `replace_cart_restaurant` | `dish_id:string, quantity?:int, expected_version:int, acknowledged:Literal[true], limits?:ConstraintPatch` | `Cart` after one approved, atomic restaurant switch. Optional order-level limits can only tighten existing restrictions. This operation cannot place an order. |
| `clear_cart` | `expected_version:int` | `{cart:null}` after explicit reset. |
| `set_cart_constraints` | `expected_version?:int, max_total_paise?:int, diet?:Diet, exclude_allergens?:list[Allergen], max_eta_minutes?:int, min_spice?:int, max_spice?:int, quantity_targets?:list[{dish_id:str,quantity:int}]` | `Cart`. Persist applicable hard constraints. Genie supplies the current revision when known. An empty cart may be created and initialized atomically. |
| `confirm_cart_budget_change` | `expected_version:int, new_max_total_paise:int, acknowledged:Literal[true]` | `Cart`. External attestation for this exact revision. Genie records the corresponding verified action outside the LLM. |
| `acknowledge_high_value_order` | `confirmation_id:str, acknowledged:Literal[true]` | `{acknowledged:bool,expires_at:datetime}`. Second external client attestation. Genie dispatch verifies its separate UI approval record. |

`City` accepts the six cities in PLAN.md. `Diet` accepts `veg`, `jain`, `eggetarian` and `nonveg`. `Allergen` accepts supported labels and aliases. `RestaurantSummary` contains `id,name,city,cuisine,rating,price_band,is_open,open_hours`. `RestaurantMatch` adds `eligible_dishes,matched_dish_count,min_price_paise,min_eta_minutes`. `DishSummary` contains `id,restaurant_id,name,veg_type,jain_friendly,spice_level,allergens,unit_price_paise,prep_minutes,rating,eta_minutes,eta_is_estimated`. `Cart` contains `id,version,restaurant_id,items[{dish,quantity,line_total_paise}],total_paise,currency,eta_minutes,eta_is_estimated,service_clock,constraints,warnings`. `Preview` contains `preview_ref,cart,confirmation_id,expires_at,requires_extra_confirmation`. `Order` contains `id,restaurant_id,restaurant_name,city,items[{dish_id,name,unit_price_paise,quantity,prep_minutes,line_total_paise,labels}],total_paise,currency,status,eta_minutes,eta_is_estimated,placed_at,estimated_delivery_at,simulation_mode,events[{status,effective_at,reason}]`.

`tools/list` returns the Pydantic-generated input and output schemas and annotations. Search, menu and cart view are read-only. Preview changes confirmation state. Tracking can reconcile persisted lifecycle events. Successful calls return `{ok:true,data:T}`. Failed executions return `{ok:false,error:{code,message,details,request_id}}` and set `isError:true`. Both include a JSON text mirror. Error codes include `INVALID_ARGUMENT`, `NOT_FOUND`, `CLOSED`, `DIET`, `ALLERGEN`, `UNKNOWN_ALLERGEN`, `BUDGET_LIMIT`, `BUDGET_REVIEW_REQUIRED`, `ETA_LIMIT`, `STALE_CART`, `CART_RESTAURANT_MISMATCH`, `EMPTY_CART`, `CONFIRMATION_REQUIRED`, `CONFIRMATION_INVALID`, `CONFIRMATION_EXPIRED`, `CONFIRMATION_STALE`, `CONFIRMATION_CONSUMED`, `APPROVAL_REQUIRED`, `HIGH_VALUE_APPROVAL_REQUIRED` and `CANNOT_CANCEL`. A wrong owner or wrong channel produces the same invalid-confirmation result. Invalid authentication produces HTTP 401. The SDK returns JSON-RPC errors for malformed protocol messages and unknown tools. Database failures produce generic service-unavailable responses.

### MCP request and approval boundaries

The exact-path ASGI adapter in [mcp_server.py](backend/app/mcp_server.py) validates the JWT through the shared verifier and resolves the database user. A system-owned field in the individual ASGI request carries the verified owner into the SDK callback. The callback validates the command and executes the shared commerce service in a short-lived PostgreSQL session. Neither the input schema nor the client chooses the owner. The SDK handles Host and Origin validation, version negotiation and the 64 KiB request-body limit. The server sends no MCP session ID. Evaluator tokens are `twiggy:mcp` tokens with the evaluator purpose. Signed-in accounts can mint session-bound external tokens with the same audience and a distinct purpose. The web bearer uses the web audience. REST and external MCP confirmations are scoped to their respective checkout channels.

The external client shows the exact preview and obtains approval. Ordinary placement attests that approval. High-value acknowledgement provides the separate attestation bound to the same preview. PostgreSQL locks the profile, cart and confirmation in that order, verifies current state and commits the confirmation, immutable order snapshot and first lifecycle event in one transaction. For Phase 6, [mcp_client.py](backend/app/mcp_client.py) provides an initialized SDK session to the controller. The controller will own a distinct short-lived Genie capability, durable first-party approval evidence, and the raw confirmation handle. Model-facing tools will exclude credential, approval and placement operations.

## Checkout and lifecycle

```mermaid
sequenceDiagram
    participant U as Web client
    participant A as Authenticated REST
    participant D as Checkout and PostgreSQL
    U->>A: POST /api/orders/preview
    A->>D: Lock, validate and persist expiring preview
    D-->>U: Cart, preview reference, one-time ID and expiry
    U->>A: Approve preview reference with action ID
    A->>D: Record first approval for the current revisions
    opt Payable above ₹2,000
        U->>A: Acknowledge high value with a distinct action ID
        A->>D: Record second approval on the same preview
    end
    U->>A: Place order with confirmation ID in JSON body
    A->>D: Lock, revalidate, consume, create snapshots and commit
    D-->>U: Order ID, immutable items and status
```

**Budget authorization.** Discovery limits live only in a search request. Cart constraints and the saved default apply independently. An authenticated budget action binds the amount, action UUID, cart ID, expected version and current profile revision. It records the previous effective limit and the new ceiling, advances the version and invalidates pending previews in one transaction. A new cart ceiling above the saved default carries a per-cart override valid only at the approved profile revision. The saved profile stays intact. The approved ceiling is still subject to subsequent narrowing through cart constraints. Budget action IDs are separate from checkout approval. The action supplies no consent to order or to spend above the high-value threshold.

**Preview.** The backend calls the same basket evaluator used by cart mutations and requires quantity targets to be fulfilled. It preserves the item IDs, names, quantities, unit prices, diet and allergy labels, payable, delivery and ETA in a JSONB snapshot. The confirmation also binds the cart version and profile revision. Python's `secrets.token_urlsafe(32)` creates a 256-bit random ID; only its SHA-256 digest is stored. The UUID reference is suitable for approval actions, while the raw ID is for the placement JSON body. The ID expires after `CONFIRMATION_TTL_SECONDS` (default 300). New previews mark earlier ones invalid, and changed cart or profile versions make past previews and approvals unusable. [Python secrets](https://docs.python.org/3/library/secrets.html) · [OWASP transaction authorization](https://cheatsheetseries.owasp.org/cheatsheets/Transaction_Authorization_Cheat_Sheet.html)

**Approval and placement.** First-party approval records link a verified owner, unique action ID and stage to the specific preview and amount. Web placement requires `approve`. A payable strictly above 200,000 paise also requires `high_value` with a different action ID. Exactly 200,000 paise uses the ordinary path. There are no transactions spanning the user's interactions. Placement locks the profile, active cart and confirmation in that order. It locks current restaurant and dish rows for shared reads, revalidates the full basket, compares snapshot details including unit prices and ETA, and checks expiry and availability at the recorded placement time. The transaction consumes the confirmation, inserts the order, historical line snapshots and initial status event, and marks the cart `ORDERED`. Unique constraints on cart and confirmation prevent duplicate checkout even if a caller retries. A lost response can be reconciled through order history.

**External clients.** An authenticated MCP client displays the exact preview, obtains user approval and attests that approval when calling `place_order(confirmation_id)`. Above the threshold it first obtains the separate acknowledgement for that preview. The first-party REST route always uses the web channel and requires durable approval evidence. Genie will require controller-recorded human actions and keep the raw confirmation ID in restricted transient state.

```mermaid
stateDiagram-v2
    [*] --> PLACED
    PLACED --> ACCEPTED
    ACCEPTED --> PREPARING
    PREPARING --> OUT_FOR_DELIVERY
    OUT_FOR_DELIVERY --> DELIVERED
    PLACED --> CANCELLED
    ACCEPTED --> CANCELLED
    DELIVERED --> [*]
    CANCELLED --> [*]
```

The standard mode defaults to acceptance after 15 seconds and preparation after 30. Dispatch uses the maximum prep duration, with a one-second floor after preparation, and delivery follows the modeled travel duration. Accelerated mode schedules each state at a separate configured interval. Both modes preserve the quoted delivery ETA. Placement writes all UTC due times, so configuration changes and restarts do not shift existing orders. The worker processes overdue orders with `FOR UPDATE SKIP LOCKED` and records each event at its stored effective time. History, tracking and cancellation reconcile overdue transitions while holding the order lock. Cancellation is permitted in `PLACED` and `ACCEPTED`, and records a terminal event. At or after the preparation deadline, the service commits any due transitions before returning a cancellation conflict. [PostgreSQL row locking](https://www.postgresql.org/docs/17/sql-select.html#SQL-FOR-UPDATE-SHARE)

## Genie workflow and frontend

```mermaid
flowchart TD
    Turn[Owned user turn or action] --> Parse[Load state and parse typed proposal]
    Parse --> Decide{Deterministic routing}
    Decide -->|Essential ambiguity| Ask[Ask one specific question]
    Decide -->|Discover or edit| Call[Validate and call allowlisted MCP tools]
    Call -->|No safe match or known failure| Explain[Explain or offer labeled substitute]
    Call -->|Checkout intent| Preview[Render MCP preview and wait]
    Call -->|Other success| Render[Render facts and tool statuses]
    Preview --> Action{Matching explicit user approval}
    Action -->|Changed or declined| Refresh[Invalidate or return to cart]
    Action -->|High value after first step| Second[Show second prompt and wait]
    Action -->|All required stages recorded| Place[Controller calls place_order]
    Second --> Action
    Place --> Render
```

The persisted state tracks typed intent, saved versus turn constraints, allowed restaurant/dish references, active cart ID/version, outstanding question, expected next action, pending preview and turn revision. Model parsing extracts quantity, cuisine, diet, allergens, spice, budget, ETA and entity references. Send the provider bounded task context and product facts. Keep user identifiers, addresses, credentials and raw approval handles out of the model payload. Interpret “make it two” against the last unambiguous cart target, ask one question when none is available, and use atomic replace for “swap the paneer.” Resolve source names through MCP. Use bounded retrieval and tool calls; show a recoverable error for LLM/tool timeout and reconcile cart/order state before retrying a mutation. Genie supplies the revision on edits and additions to prevent automatic replay against a changed cart. Reserve one turn per conversation with a bounded lease and deduplicate request IDs. The workflow materializes canonical tool outcomes for cards and transaction messages; free-form text cannot assert that an order succeeded.

Authenticated server events are `turn_started`, `tool_started`, `tool_finished`, `message_delta`, `recommendations`, `cart_updated`, `preview_ready`, `order_updated`, `turn_error` and `turn_finished`. Keep ordered sequence IDs, send heartbeats, use committed snapshots on reconnect, and reconcile stale versions across tabs. The trace shows readable action names, timings and safe outcome summaries. It excludes private model reasoning and request/response secrets. G3 can stream persisted order events through an authenticated per-order route, with the REST snapshot as fallback.

Plan a warm neutral palette with tomato accents, legible type and focus rings. Desktop uses navigation and conversation history, a central chat, and a persistent cart summary. Mobile uses an off-canvas history and cart sheet with a persistent cart/total affordance. Plan landing, signup, login, onboarding, profile/preferences, chat, order history, order tracking and settings. Chat includes suggested prompts, catalog cards with diet, allergy labels, spice, price and ETA, readable tool activity, quantity and remove controls, preview and explicit confirmation. Show loading skeletons, empty states, expired preview recovery, and accessible errors. Test screen-reader names, focus order and restore, reduced motion, contrast, keyboard operation, and desktop/mobile breakpoints in the rendered app.

## Genie backend implementation

The agent runs a short LangGraph state machine per accepted turn. PostgreSQL owns the conversation revision, messages, pending action, encrypted preview and SSE journal. A temporary LangGraph checkpoint is unnecessary because each turn is a bounded operation and a human decision starts a new authenticated turn. See [genie_workflow.py](backend/app/genie_workflow.py), [genie_store.py](backend/app/genie_store.py) and the [LangGraph Graph API](https://docs.langchain.com/oss/python/langgraph/use-graph-api).

### Decision flow

```mermaid
flowchart TD
    Load[Read authoritative cart through MCP] --> Route{Matched authenticated action?}
    Route -->|Yes| Approval[Validate the pending action and record approval]
    Route -->|Ordinary message| Parse[Gemini returns a typed intent]
    Parse --> Validate[Validate limits and references]
    Validate --> Execute[Discover, ask, edit, preview, or track]
    Execute --> Reply[Emit verified cards and a grounded response]
    Approval --> Reply
```

| Genie decision | Condition and result |
|---|---|
| Ask | Essential detail is missing, more than one candidate matches, or a phrase has no clear cart target. Save one clarification and ask one question. |
| Recommend | Browse or discovery request. Intersect explicit limits with the profile and cart. Return up to five verified choices in service order. |
| Act | A target is unique, selected by ordinal, or the user delegates selection. Use stable IDs and current cart version. Select the first eligible result under the service's deterministic ordering. |
| Offer alternatives | Requested item or restaurant cannot honor the constraints. Return verified alternatives and ask for a choice before substitution. |
| Refuse | An operation would violate a deterministic commerce policy or asks for unsupported authorization. Return a safe error and preserve existing cart lines. |
| Request approval | Checkout yields a validated preview or the user requests a higher cart spend limit. Record the exact pending action and wait for a separate revision-bound request. |

Genie uses the catalog's restaurant rating and ID order and each menu's price, prep and dish ID order. As a user names a dish, exact name matches take precedence over partial matches. Follow-ups resolve against saved recommendation order or the latest authoritative cart and last unambiguous dish ID. Genie uses atomic replacement for a swap. Relative spice limits filter the replacement. Applicable hard constraints are stored in conversation state and written through `set_cart_constraints` before the first or subsequent edit. Search calls themselves are read-only. Only an explicit approved budget action raises the effective cart limit. For Genie discovery, the same service recognizes an approved active cart ceiling.

### Conversation and authorization state

```mermaid
stateDiagram-v2
    [*] --> Ready
    Ready --> Running: accept a revision and request ID
    Running --> Ready: finish or ask a question
    Running --> Preview: publish current preview
    Running --> Budget: request budget approval
    Preview --> HighValue: first approval above INR 2000
    Preview --> Ready: approve ordinary order or decline
    Preview --> Running: stale or expired preview
    HighValue --> Ready: second approval or decline
    HighValue --> Running: stale or expired preview
    Budget --> Ready: approve the cart limit or decline
```

The web bearer authenticates the conversation owner. The controller mints a 120-second, session-bound `twiggy:genie-mcp` capability for each turn. This capability authorizes the existing MCP transport with checkout channel `genie`. It is unavailable from public token mint routes. Web session validity is checked at the MCP boundary on every call and before recording an approval. Gemini receives bounded structured context and a single utterance. It can propose intents, with no tool schemas, credentials, user IDs, addresses, or preview secrets in its context. Raw restaurant descriptions are omitted by the MCP server. Dish names and other remaining text fields are untrusted data. LangGraph tracing is disabled for this graph.

```mermaid
sequenceDiagram
    participant User as Authenticated browser
    participant Genie as Genie controller
    participant MCP as SDK /mcp
    participant PG as PostgreSQL
    User->>Genie: Conversation turn with web bearer
    Genie->>PG: Reserve owned conversation revision
    Genie->>MCP: Bounded tool call with session-bound Genie capability
    MCP->>PG: Validate identity and execute shared commerce service
    PG-->>MCP: Authoritative result
    MCP-->>Genie: Typed tool result
    Genie-->>User: Sanitized progress and results
```

```mermaid
sequenceDiagram
    participant User
    participant Genie
    participant MCP
    participant PG as Checkout service and PostgreSQL
    User->>Genie: Order this
    Genie->>MCP: preview_order
    MCP->>PG: Lock and price current cart
    MCP-->>Genie: Preview reference and raw handle
    Genie-->>User: Exact snapshot and sanitized reference
    User->>Genie: Separate matching action
    Genie->>PG: Record ordinary human approval
    opt Total above INR 2000
        Genie-->>User: Request distinct high-value approval
        User->>Genie: Second action with current revision
        Genie->>PG: Record high-value approval
    end
    Genie->>MCP: place_order with protected handle
    MCP->>PG: Revalidate, consume handle and commit order
    Genie-->>User: Committed order and persisted timeline
```

The controller stores the raw handle as a Fernet ciphertext separate from message and context JSON. Ciphertext includes the conversation and preview identifiers for binding. Configure a private Fernet key or use the local domain-separated HKDF key derived from the application signing secret. Rotating either key invalidates pending handles encrypted with it. Checkout uses the existing profile, cart and confirmation lock ordering and approval tables. Budget approval uses the existing budget workflow and the checkout stages remain separate. A lost placement response can reconcile by owner and preview reference before a new preview can be offered.

### Streaming lifecycle

```mermaid
sequenceDiagram
    participant Browser
    participant API as Conversation API
    participant Worker as Detached turn task
    participant DB as PostgreSQL turn journal
    Browser->>API: POST turn with stable turn_id
    API->>DB: Reserve revision and persist turn_started
    API->>Worker: Run bounded graph
    API-->>Browser: SSE event 1
    Worker->>DB: Persist progress, cards and terminal state
    Browser-xAPI: Disconnect
    Browser->>API: Replay same request and Last-Event-ID
    API->>DB: Read existing journal after cursor
    API-->>Browser: Remaining events, no duplicated worker
```

A per-conversation lease and request digest guard concurrent execution and retries. Check the goal state and cart or order before retrying after an interrupted process. Expired leases complete as interrupted turns. A newly accepted turn is required to execute work again. The model makes one logical proposal with at most two HTTP attempts. The controller limits actual MCP calls to twelve, retries eligible read-only calls once, and never retries a mutation automatically. Transactional claims derive from validated MCP outputs. SSE reports operation names, error codes, cards and terminal metrics. The final message is a grounded template rather than a stream of free-form model reasoning.

## Frontend implementation

The Next.js App Router serves the public landing page, `/login`, `/signup` and `/mcp`. The account route group protects `/onboarding`, `/preferences`, `/genie`, `/explore`, `/orders` and `/orders/{id}`. The root authentication provider retains the web access bearer in React memory across client navigation. The same-origin route handler forwards the backend's path-scoped HttpOnly refresh cookie only on authentication requests. The browser restores the session on reload, a single-flight refresh rotates the cookie, and a failed authenticated request gets one retry after refresh. The sign-in redirect accepts known local account routes. [Next.js Route Handlers](https://nextjs.org/docs/app/api-reference/file-conventions/route)

- **Proxy.** `frontend/app/api/[...segments]/route.ts` allows specific application endpoints and methods. The destination is a server environment setting. The handler rejects mismatched mutation origins and forwards the SSE response body without buffering it into JSON. Set `TWIGGY_API_URL`, `TWIGGY_WEB_ORIGIN` and `MCP_PUBLIC_URL` on the frontend server. Configure the backend to accept that web origin and use its secure-cookie environment over HTTPS. The proxy excludes evaluator, raw checkout, and internal MCP capability routes.
- **Commerce.** Explore reads the existing restaurant and menu APIs. Genie and Explore cart controls submit a typed `cart_control` variant to the existing conversation turns endpoint. It contains the operation, cart version and applicable dish ID or amount. The backend checks the conversation and current cart versions, applies hard limits, and invokes the same MCP tools. Exact UI controls require no model call. The command vocabulary excludes placement. Review and budget requests yield pending actions, and the next explicit approval is sent to the existing `actions` endpoint.
- **Streaming.** `frontend/lib/sse.ts` decodes partial UTF-8 chunks and reads incrementing event IDs. `use-ordering.ts` permits one in-flight mutation, retries an interrupted stream using the same request body and last event ID, and reads the database-backed conversation and cart at completion. Switching conversations aborts the old listener. Reload restores the selected conversation from the URL and polls any active turn for authoritative state.
- **Screens.** The desktop layout has navigation and chat history, a stream and composer, and a live cart. Smaller screens use native modal sheets. Shared primitives render catalog labels as plain text. Local Geist, Tailwind theme tokens, custom component styles and Lucide icons establish the visual system. Native forms and dialogs support keyboard focus, validation and reduced motion. The public and auth pages share a generated illustrative food photo. Catalog cards use verified fields and omit item photographs.
- **Checkout and tracking.** The UI renders the sanitized snapshot and expiry, binds actions to the current conversation revision and backend reference, and presents the high-value step when the backend emits it. Tracking uses bounded five-second polling with explicit refresh and reconnect. Cancellation has its own confirmation dialog and updates from the returned order. The simulated timeline and delivery estimate are labeled separately.
- **Verification.** Playwright uses the real Next.js, FastAPI, PostgreSQL and MCP services. `backend/scripts/browser_verify.py` is a localhost-only scripted-provider launcher for reproducible browser behavior. The separately enabled live Gemini test runs against the regular app factory. Browser tests query authoritative order counts during approvals, capture rendered screenshots and use axe for the landing audit.

## Phase 7.1 semantic discovery and cart switching

The Gemini proposal separates requested catalog names from meal, taste and texture preferences. A bounded search plan combines known catalog cuisine labels, culinary name hints and model proposals. Genie uses the authenticated MCP `search_dishes` tool for reads. The tool ranks normalized exact and whole-term matches above bounded fuzzy matches and cuisine matches, with ratings, price, ETA and IDs for stable ordering. Fuzzy matches are displayed for selection. They cannot authorize an add or a replacement. A direct stable-ID add always validates the current catalog record through MCP.

Search combines saved profile constraints with authoritative active-cart limits and narrower turn filters. Spice intensities use the catalog's 0–5 scale. Very spicy admits 4–5, extremely spicy admits 5, mild admits 0–2, and no spice admits 0. Chatpata is a flavor preference. Discovery never updates the cart. Independent discovery starts with current hard constraints, and an ordinal or matching named selection can carry the preceding search limits into a later cart mutation.

After the initial retrieval, Genie can do one more search with broader name signals and the same hard limits. It can ask Gemini to rank up to 20 eligible candidate IDs for a subjective request. The controller checks returned IDs, renders only verified catalog facts, and qualifies culinary explanations as interpretations of the dish style. Source descriptions stay out of model context. The keyword hints use the current small catalog. BM25, embeddings and catalog enrichment remain deferred until measured evaluation failures justify them.

Conversation detail joins the assistant message revision to the corresponding finished SSE journal. It returns completed tool activity, recommendation cards and historical cart and order snapshots. Preview and approval events are excluded from historical artifacts. The latest pending action and the active cart remain separate. Current limits and revisions are checked when an earlier card is added. The browser replaces transient SSE state with journal-backed messages after reconciliation.

On a cross-restaurant selection, the browser names both restaurants and asks whether to keep the cart or replace it. Conversational switches use a distinct, expiring pending action with an exact dish ID and cart version. Both paths call the same MCP operation. Within the existing profile and cart transaction, replacement removes the old lines and their item-specific quantity targets, validates the new line, preserves order-level limits and advances the cart version. Any rejection rolls back the entire change. A successful change makes the old checkout preview stale. Checkout still requires its own approval.

## Phase 7.2 contextual catalog decisions

Gemini's typed intent separates the commercial action from the catalog objective. The added fields specify dish or restaurant discovery, menu, refinement, comparison, pairing, explanation, advice or value, along with a criterion, named references, relative changes and a pairing main. The LangGraph execution node dispatches those reads before the existing mutation paths. Literal ordering and checkout approvals continue through their existing controllers.

The owned conversation state holds the current and preceding catalog groups. Each contains the applied intent, temporary limits, and at most five displayed stable dish or restaurant records. Numeric attributes and reasons are snapshots from verified tool results. The message journal stores restaurant cards in the existing recommendation event. Old events have an empty restaurant list by default. Cached explanations use the displayed records and need no catalog lookup.

Numeric refinements compare with an explicitly identified card, or the lower median of each oriented measure across the previous group. A higher oriented value means an improvement. Price and ETA are negated, and milder uses negative spice. Candidates that improve every requested measure rank ahead of partial trade-offs. A modest spice decrease comes first among otherwise comparable milder results. The controller carries achieved spice, ETA and price boundaries into subsequent refinements until the user updates the corresponding measure. An independent search resets this context for filtering. Profile and active-cart restrictions always apply.

Restaurant decisions use `search_restaurants` and the restaurant's own rating. Fastest refers to the shortest ETA among eligible dishes. Affordability uses the minimum eligible dish price. A resolved menu uses `get_menu`. Pairing uses `search_dishes` with a single restaurant ID and the remaining combined budget. The main dish and its variants are excluded. When the initial proposal lacks side names, an optional Gemini ranking selects IDs from the verified eligible same-restaurant candidates. The read path cannot add a dish.

Advisory replies identify the actual filter or ask one question when the criterion is missing. Value ranking uses paise per rating point with a denominator floor of one, followed by rating, ETA and stable ID. That heuristic applies only to the displayed comparison set. The response cannot establish portion weight or allergen cross-contact information. Bounded catalog retrieval and the available data limit each comparison.

## Phase 8 evaluation boundary

The evaluation runner drives the public web account and Genie SSE routes. Its local launcher observes the real Gemini and MCP calls with a turn-scoped context. It uses a dedicated loopback PostgreSQL database, and an independent read-only transaction cross-checks the profile, catalog facts, cart lines, approvals and persisted order. The profile and original input are the only source-case data sent into the application. Fixture policy, assertions and grades stay in the evaluator.

Each finished attempt appends one sanitized JSONL record. A resumed or explicitly retried case gets a fresh account. Older attempts remain visible and the latest outcome determines case coverage and task success. Provider attempt, response and retry counters remain separate. Public evidence omits credentials, approval handles, free-form lookup strings and raw transcripts. See the [grading contract](docs/verification/phase-8-grading.md) and [verification report](docs/verification/phase-8/report.md).

## Phase 9 personalization, meal context and voice

Migration `0005` adds an enabled flag and reset cutoff to the profile. The authenticated personalization API resolves the user from the web bearer. A bounded query loads at most 30 of the user's latest delivered orders within 180 days and after the reset cutoff, with twice the weight for orders placed in the last 30 days. The view displays up to five dishes, cuisines and restaurants, the middle spend range, and the most common spice level from checkout snapshots. The database keeps order history after reset. Disable suppresses the summary and its influence. Re-enable restores eligible signals after the latest reset. The controls leave the checkout profile revision alone.

Genie loads the preference summary from PostgreSQL through its authenticated owner context when a broad dish recommendation can use it. Only eligible public MCP candidates are reranked by known dish, restaurant and cuisine plus small spice and price matches. Memory stays out of provider input. A requested dish, restaurant, cuisine, meal, style or sort and contextual refinements retain their existing routing. Hard constraints are enforced before display by MCP and rechecked at mutation and checkout.

The existing timezone-aware delivery clock drives the meal context. All supported cities use India Standard Time. An open-ended request with a present-time cue can use breakfast from 06:00, lunch from 11:00, snacks from 16:00, dinner from 19:00 and a lighter late-night option from 23:00 until 06:00. Name-based dish style is an inference over candidates, with normal open-catalog ranking as fallback. The simulator clock can set the period for local demos and tests.

The Web Speech API lives in the browser. The composer accepts editable English (India) or Hindi (India) dictation and waits for Send. An assistant reply can be read aloud and stopped. No audio is routed through Twiggy. Browser speech services may process audio remotely. Checkout uses the same preview reference and authenticated user action after dictation. [Web Speech API](https://developer.mozilla.org/en-US/docs/Web/API/Web_Speech_API)

## Deployment and limitations

Phase 10.1 prepares the Render and Vercel configurations. The competition release uses Neon’s pooled owner connection for runtime and the direct owner connection for migrations and private seeding. Both use certificate and hostname verification. The owner has broad database privileges and the restricted runtime role is deferred. Browser access stays on the Vercel origin through the Node streaming proxy, while external MCP clients connect directly to Render. The Render start script uses loopback for Genie's internal MCP. [Production settings and acceptance gates](docs/deployment-phase-10.1.md)

```mermaid
flowchart LR
    GitHub[Public GitHub repo] --> CI[GitHub Actions]
    CI -->|Verified web build| V[Vercel frontend]
    CI -->|Approved backend release| R[Render ASGI service]
    Users[Web users] --> V
    V -->|Auth routes| R
    Users -->|Authenticated HTTPS and SSE| R
    Inspector[Evaluator and MCP Inspector] -->|TLS /mcp| R
    R -->|Runtime TLS connection| N[(Neon PostgreSQL)]
    Release[Approved migrations and seed] -->|Direct connection| N
    R --> G[Gemini API]
```

Create a public GitHub repository after the brief unlocks. Use CI on Linux with a disposable PostgreSQL service, lockfile installs, unit and contract tests, frontend build and Playwright once the app exists. Keep live LLM smoke tests opt-in or in protected jobs. Deploy the frontend on Vercel and keep long-lived chat traffic on the Render service. Use Neon near the backend, TLS connections, an app role with bounded pool, and a direct migration role. Back up first when migrating durable data; run a single approved migration/seed job, check readiness, and keep application changes compatible across release rollback. Use an always-on backend tier for the judging window if approved. Verify cold-start and timeouts if a free tier is used. Test public `/mcp`, exact auth headers, SSE delivery through ingress and order progress after a restart. [GitHub Actions PostgreSQL guide](https://docs.github.com/en/actions/tutorials/use-containerized-services/create-postgresql-service-containers) · [Vercel Next.js guide](https://vercel.com/docs/frameworks/full-stack/nextjs) · [Render deploys](https://render.com/docs/deploys) · [Render free tier](https://render.com/docs/free) · [Neon pooling](https://neon.com/docs/connect/connection-pooling)

Use the authorized dataset artifact or a verified private source in deployment until redistribution rights are established. Record source checksums and version. Keep deploy URLs and client connection steps in README after verification. Simulation, inferred location, limited ingredient metadata and client-side external consent are documented limits. MCP clients need configured bearer-header support. OAuth discovery and broad client compatibility would be separately evaluated if an organizer requires them.

Use incremental release gates. After local Phase 1 verification, request approval for a dedicated backend foundation environment and verify its public health checks. In Phase 5, request approval to deploy and run Inspector against public /mcp. After Phase 7, request approval to deploy the primary frontend and verify the main user journey. Phase 10 covers final integration and production verification after the approved feature set is complete. No external deployment is authorized by plan approval alone.
