# Phase 9 verification

The brief lists voice, Hinglish, time or weather suggestions, and group ordering as bonus examples. Phase 9 implements speech input and output, verifies Hinglish ordering and adds time-based dish ranking. Completed-order preference memory addresses G2. Existing streaming and order tracking address G1 and G3. Group orders and weather are deferred.

## Implementation and reproduction

- Run Alembic upgrade before startup. The owner-scoped controls in [personalization.py](../../../backend/app/personalization.py) derive recency-weighted signals from up to 30 delivered orders in the last 180 days. An older cancelled order contributes nothing. Disabling personalization removes its influence and hides the summary. Resetting advances the eligibility cutoff without touching the orders. Tests use a disposable PostgreSQL schema and real MCP to place, complete and cancel orders before validating the summary. [Focused backend tests](../../../backend/tests/test_personalization.py)
- The typed speech adapter starts on a user gesture, appends recognized text to the editable draft, and leaves sending to the user. The browser test simulates speech APIs for deterministic coverage of recording, Hindi selection, audio playback controls, denied permission and checkout. The simulated spoken confirmation leaves zero orders until the user confirms via the preview. Browser support and external speech processing depend on the selected browser and operating system. [Voice source](../../../frontend/lib/use-voice.ts) · [Web Speech API](https://developer.mozilla.org/en-US/docs/Web/API/Web_Speech_API)
- Time-aware ranking uses the existing India Standard Time service clock. Try “Suggest something available right now” with `CATALOG_SERVICE_CLOCK=simulation` and `CATALOG_SIMULATED_LOCAL_TIME=10:00` in a disposable backend. Time context and learned signals only rank eligible MCP results. Named items, explicit styles and relative searches retain their own ranking rules. [Workflow](../../../backend/app/genie_workflow.py) · [Meal ranking](../../../backend/app/genie_search.py)

Use the [Phase 8 evaluation setup](../phase-8/report.md#reproduction), migrate the disposable database to `0005`, and use a fresh trace and result path. For the original cohort from the backend directory in PowerShell:

```powershell
./.venv/Scripts/python.exe -m scripts.serve_evaluation --port 18080 --trace ../evals/artifacts/phase9-trace.jsonl
# In another session with the same database and model settings
./.venv/Scripts/python.exe -m scripts.run_official_evaluation --url http://127.0.0.1:18080 --output ../evals/artifacts/phase9-regression.jsonl --trace ../evals/artifacts/phase9-trace.jsonl --pace 4 --concurrency 2
./.venv/Scripts/python.exe -m scripts.run_official_evaluation --url http://127.0.0.1:18080 --output ../evals/artifacts/phase9-regression.jsonl --trace ../evals/artifacts/phase9-trace.jsonl --resume --retry-incomplete --pace 6 --concurrency 1
```

The test schema URL belongs in `TWIGGY_TEST_DATABASE_URL`. With an isolated schema-capable PostgreSQL role, original catalog and a configured private Gemini key, opt in to the live scenarios:

```powershell
$env:TWIGGY_RUN_PHASE9_HINGLISH = '1'
./.venv/Scripts/python.exe -m pytest -qs tests/test_personalization.py -k phase9_live
```

For browser coverage, use the [local Edge and Playwright setup](../../../README.md#frontend-and-browser-verification). Set `TWIGGY_API_URL` in the Playwright shell to the same disposable API as the frontend proxy. Some stale-cart tests intentionally create a competing update using the API directly.

## Official regression

| Metric | Phase 8 full post-fix run | Phase 9 initial | Phase 9 after two retries | Final-source replay |
|---|---:|---:|---:|---:|
| Original cases attempted | 40 | 40 | 40 | 40 |
| Cases completed / passed | 40 / 39 | 38 / 38 | 40 / 40 | 20 / 20 |
| Task success per attempted case | 97.5% | 95.0% | 100% | 50.0% |
| Executed constraint violations | 0 | 0 | 0 | 0 |
| Terminal provider errors in latest outcomes | 0 | 2 | 0 | 20 |
| Attempts / MCP calls / Gemini requests | 40 / 112 / 57 | 40 / 108 / 54 | 42 / 119 / 57 | 40 / 83 / 69 |
| MCP calls per attempt | 2.800 | 2.700 | 2.833 | 2.075 |
| Mean / median / p95 latency | 7.34 / 3.85 / 19.19 s | 6.41 / 5.64 / 15.42 s | 6.62 / 5.79 / 15.42 s | 4.18 / 2.47 / 10.92 s |
| Median first SSE | 74 ms | 75.5 ms | 80 ms | 72 ms |
| Input / output tokens | 38,263 / 6,059 | 36,593 / 6,323 | 39,141 / 6,560 | 19,413 / 2,682 |
| Estimated list-price cost | $0.026626 | $0.026785 | $0.028142 | $0.012529 |

The first Phase 9 run had no completed task failures. Case 23 encountered service unavailability and Case 36 hit a provider rate limit. Each passed on a fresh user in the resumed run. The resumed figures preserve all 42 attempts, including both failed provider turns, and grade each original case from its last attempt. Thinking tokens and blocked actions were zero. The usage metadata shows 52 valid responses, five failed provider attempts and two within-turn retries. Case latency sums request time and excludes the runner's pacing. List-price cost is estimated from returned token usage. Actual billing and organizer hidden tests were unavailable. [First-pass summary](phase9-first-pass.summary.json) · [Resumed per-case results](phase9-resumed.csv) · [Gemini rate card](https://aistudio.google.com/docs/models/gemini-3.5-flash-lite#pricing)

The final-source replay included the last Hinglish grounding changes and used fresh isolated accounts. All 20 completed cases passed. The other 20 returned terminal Gemini rate limits. This replay recorded 26 valid Gemini responses, 43 failed provider attempts and 22 within-turn retries. The Phase 6 opt-in Gemini regression also hit a rate limit in this window. Resume after provider availability recovers using the dedicated local service on 18149 and the private `phase9-final.jsonl` journal. The public files are sanitized snapshots. [Final-source per-case results](phase9-final.csv) · [Aggregate](phase9-final.summary.json)

```powershell
# From backend, with the isolated database and Gemini settings already configured
./.venv/Scripts/python.exe -m scripts.run_official_evaluation --url http://127.0.0.1:18149 --output ../evals/artifacts/phase9-final.jsonl --trace ../evals/artifacts/phase9-final-trace.jsonl --resume --retry-incomplete --pace 6 --concurrency 1
```

## Companion verification

- **Hinglish.** Real Gemini and Streamable HTTP MCP handled dessert discovery, spicy food within ₹300, a faster-delivery refinement, a serving-aware search, and “Pehle wale ke do add karo.” The cart contained two units of the displayed item. “Cart dikhao” and “Order ka total kitna hai?” read the cart. Checkout previewed ₹228 and 38 minutes with zero committed orders. “Haan, order confirm karo” committed exactly one order, and the final tracking request read that same order. An initial refinement asked for a comparison item because the model supplied an inferred reference. The corrected route recognizes an unqualified “aur jaldi deliver” as a comparison against the prior displayed set. [Live companion records](live-companions.jsonl)
- **Meal timing.** The live 10:00 IST request returned open, eligible catalog results and ranked D2106 first with a breakfast-style explanation. Controlled PostgreSQL/MCP tests checked the meal windows, a morning ranking, a later ranking, an explicitly named dish and a closed restaurant exclusion. [Live companion records](live-companions.jsonl)
- **Voice.** Playwright used simulated speech interfaces to verify listening, stop-listening, Hindi selection, editing the draft, listen-and-stop for responses, permission denial, the unsupported-browser fallback and explicit checkout. Actual hardware microphone recognition, accent accuracy and available OS voices were outside the automated verification. [Dictation screenshot](voice-listening.png) · [Mobile preferences screenshot](personalization-mobile.png)
- **Existing behavior.** Playwright covered visible tool activity, interruption and replay of the same SSE turn, recommendation cards retained after navigation, and a rendered checkout with an order progress link. The order lifecycle tests check persisted transitions and cancellation. Genie receives order state on placement or on a tracking turn. The order detail screen refreshes active order state through HTTP polling.

## Regression results

The final PostgreSQL suite passed **181 tests** with three live Gemini opt-ins skipped by default. The two Phase 9 opt-ins passed when run separately. The legacy live Gemini checkout opt-in ended on a provider rate limit. Official Inspector 2.5.0 separately discovered 17 tools over Streamable HTTP and exercised all eight mandatory tools. It observed zero orders before approved placement, one after, a replay rejection and a persisted cancellation. Nine scripted Edge tests and one real Gemini Edge checkout passed. [Inspector results](mcp-inspector.json)

Ruff, strict mypy, Python compilation, Alembic consistency at `0005`, Biome, TypeScript, the production Next.js build and Git whitespace checks passed. All seven SHA-256 values for the assignment and original data files matched Phase 8. The published artifacts omit private authorization and preview identifiers. [Per-case comparison](case-comparison.csv)

## Changed files

- Backend preference state and endpoints live in `app/models.py`, `app/personalization.py` and `app/main.py`, with migration `0005_add_preference_controls.py`.
- Genie changes are in `app/genie_runtime.py`, `app/genie_workflow.py`, `app/genie_search.py` and `app/genie_decisions.py`. The official Phase 8 runner, oracle, data inputs and MCP tool schemas retain their original contracts.
- The UI uses `frontend/lib/use-voice.ts`, `frontend/components/workspace.tsx`, `frontend/components/preferences.tsx`, `frontend/app/globals.css` and the existing Next API proxy allowlist.
- Verification is in `backend/tests/test_personalization.py`, `frontend/tests/workspace.spec.ts` and this evidence directory. The implementation and operational guides are in `README.md`, `PLAN.md`, `ARCHITECTURE.md` and `AGENTS.md`.
