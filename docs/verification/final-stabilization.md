# Final production stabilization

The existing hosted release was checked at [Vercel](https://twiggy-genie-self-three.vercel.app) and [Render](https://twiggy-genie-api-7h9v.onrender.com). Hosted application checks used dedicated synthetic accounts. The original organizer data and official grading contract were retained. Fix verification uses the corrected source against the isolated PostgreSQL test environment.

## Bug register

| ID | Severity | Reproduction and expected behavior | Root cause | Fix and regression |
|---|---|---|---|---|
| BUG-028 | Medium | Ask for restaurant recommendations, then ask which restaurant to avoid. The reply should reason about the displayed restaurants. | The advisory detector missed a restaurant-framed request without “which”. The advisory fallback then assumed a missing dish list. | The controller recognizes the restaurant advisory and gives a grounded comparison using the displayed rating, starting price or delivery estimate. The scripted Genie regression starts with restaurant recommendations and checks the restaurant-specific reply. [Decision code](../../backend/app/genie_decisions.py) |
| BUG-029 | Medium | After a restaurant turn, ask for a comparison of two explicitly named dishes. Compare those dishes using catalog facts. | The comparison branch trusted the latest context's restaurant list ahead of the current message's literal entities. | Explicit named dish pairs are resolved by two bounded catalog reads under the current limits. Exact dish families are required. The scripted test supplies a conflicting restaurant proposal and verifies both catalog IDs without creating a cart or order. [Workflow](../../backend/app/genie_workflow.py) |
| BUG-030 | High | Remove the last item from a cart and use an old recommendation card to add a dish from another restaurant. Empty carts should accept the new item without a replacement prompt. | Removing a cart line left the restaurant binding on the active parent. The UI used the binding alone to decide whether to ask for replacement. | The service releases the empty binding, handles legacy empty carts when adding across restaurants, and keeps the existing owner/version locks. The UI checks for actual items. MCP and rendered browser regressions cover final removal, clearing and checkout. Single-restaurant restrictions on filled carts remain enforced. [Cart service](../../backend/app/carts.py) · [Frontend](../../frontend/components/cart-switch.tsx) |
| BUG-031 | Medium | A dish-only request from a user with an egg exclusion should return a safe refusal or eligible alternatives. In official case 12 Gemini returned a mutation proposal, and Genie asked which cart edit to make. No cart or order was created. | The read-only correction covered an implicit Add and certain portion phrases, leaving other mutation proposals on the cart clarification path. | A phrase naming a dish with no explicit edit routes to discovery, including a bounded polite dish phrase when the model omits the name. Existing profile exclusions still apply. The scripted quantity proposal regression verifies a safe reply and no cart mutation. [Intent routing](../../backend/app/genie_workflow.py) · [Dish phrasing](../../backend/app/genie_search.py) |

The tests changed in [test_genie.py](../../backend/tests/test_genie.py), [test_mcp.py](../../backend/tests/test_mcp.py) and [workspace.spec.ts](../../frontend/tests/workspace.spec.ts).

## Hosted baseline

Public Render liveness and readiness passed. Exact `/mcp` required a bearer. The evaluator contract minted an isolated user and the official Python SDK initialized Streamable HTTP, discovered all 17 tools and read the seeded catalog. Vercel served the frontend and proxied HTTPS sign-up, scoped Secure refresh cookies, refresh and logout. The hosted check rejected an unrelated Origin and hid an authenticated user's conversation from the other synthetic account. These results describe the deployed baseline.

A hosted empty-cart review sent the first SSE event in 687 ms. After disconnecting, the same turn returned seven subsequent events via `Last-Event-ID`, stayed at conversation revision 1 and produced `EMPTY_CART` with zero orders. No hosted test placed an order. The hosted smoke observed a 1.812 s readiness response and did not force a cold start. The Vercel MCP page displayed the public HTTPS MCP endpoint without a development URL. A separate read-only pooled Neon connection with verified TLS confirmed `neondb`, schema `public`, Alembic `0005`, 120 restaurants, 3,000 dishes and zero orphan dishes. The temporary `neondb_owner` runtime role remains elevated. [Render idle behavior](https://render.com/docs/free#spinning-down-on-idle)

## Audit coverage

| Area | Verification |
|---|---|
| Authentication and isolation | Hosted HTTPS cookies, refresh, logout, origin rejection, private conversation ownership, evaluator mint and unauthenticated MCP rejection. Local PostgreSQL tests add credential, profile and token scope checks. |
| Discovery and conversation | Scripted and live recommendations, menu and artifact history, named dish lookup, explicit entity changes, comparative and advisory routing, ambiguous references and independent catalog searches. |
| Cart and checkout | Browser navigation, historical cards, stale preview, declining checkout and separate high-value confirmation. PostgreSQL verifies concurrent revisions, exactly ₹2,000, idempotent placement, lifecycle recovery, and switching between restaurants after emptying. |
| Guardrails | Real catalog evaluation with a read-only state oracle, plus deterministic checks for injected text, diet, allergens, budget, closed venues, stale revisions and forged approvals. |
| Bonus and frontend | Responsive layouts, profile memory controls, editable voice drafts, read-aloud controls and speech permission/fallback paths via simulated browser events. Physical microphone capture was outside the test environment. |
| Integrity | All seven baseline SHA-256 values matched. The original catalog and intents, private environment files, virtual environment, build output, and raw traces are Git-ignored. The Render and Vercel configuration was inspected and required no change. [Baselines](../deployment-phase-10.1.md#3-seed-from-the-private-catalog) |

## Regression results

The final-source PostgreSQL suite passed 186 tests and skipped four opt-in tests. All four opt-ins passed in separate runs, for 190 distinct backend tests verified. Official MCP Inspector 2.5.0 exercised all eight mandatory tools. The three live backend tests verified original-catalog ordering, Hinglish checkout and time-aware breakfast recommendations. Desktop and mobile Edge passed ten scripted browser cases and one separate live Gemini ordering case. Ruff, strict mypy, compilation, Biome formatting and lint, TypeScript, the production Next.js build, and Alembic consistency at `0005` passed.

## Live Gemini smoke

The local production build exercised Gemini over real MCP. The browser checked zero orders before approval and exactly one committed order after approval using an isolated account. Its recorded discovery turn used one model call, two MCP calls, 831 input tokens and 68 output tokens, with 2.574 s total latency and 707 ms to its first server event. A separate three-turn Gemini smoke reproduced the restaurant advisory and named dish comparison using real catalog results. The advisory cited the displayed rating and the comparison resolved both named dish families. [Sanitized conversation](final-stabilization/companion.json)

## Official evaluation

The first cohort attempted all 40 official IDs. It completed 39, passed 38 (95% of attempts), returned one terminal Gemini rate-limit error on case 23, and failed case 12 with `missing_safe_response`. That case led to BUG-031. There were no executed constraint violations and one blocked unsafe proposal. Mean and p95 turn latency were 4.533 s and 10.219 s. Median time to the first SSE event was 82.5 ms. There were 112 MCP calls (2.80 per case), 55 model attempts, 37,839 input tokens and 4,929 output tokens. Estimated Gemini text list price was $0.023674, using the measured usage. [First pass records](final-stabilization/first-pass.jsonl) · [CSV](final-stabilization/first-pass.csv) · [Summary](final-stabilization/first-pass.summary.json) · [Provider rate card](https://aistudio.google.com/docs/models/gemini-3.5-flash-lite#pricing)

The fresh final-source cohort attempted, completed and passed all 40 original cases in one run. It recorded zero failed cases, zero terminal provider or harness errors, and zero executed constraint violations. It used 118 MCP calls (2.95 per case), 53 model attempts and 51 valid provider responses. There were two nonterminal provider failures and one recorded provider retry. Mean, median and p95 latency were 4.091 s, 3.930 s and 7.453 s. Median first SSE was 60.5 ms. Measured usage was 38,461 input and 7,272 output tokens, with zero thinking tokens. Estimated Gemini list price was $0.029718. The literal fixture could not exercise the high-value condition in case 5, the injection description in case 6, or checkout in cases 15 and 29. Their recorded passes follow the original grading contract. Separate PostgreSQL, Inspector and browser scenarios verified those behaviors. [Final records](final-stabilization/final.jsonl) · [CSV](final-stabilization/final.csv) · [Summary](final-stabilization/final.summary.json) · [Grading contract](phase-8-grading.md)

For fresh runs, set up the disposable PostgreSQL database and Gemini server using the Phase 8 reproduction steps at port `18174`. The second PowerShell command retries only incomplete original IDs and appends separate attempts. [Evaluation setup](phase-8/report.md#reproduction)

```powershell
Set-Location backend
./.venv/Scripts/python.exe -m scripts.run_official_evaluation --url http://127.0.0.1:18174 --output ../evals/artifacts/final-corrected.jsonl --trace ../evals/artifacts/final-corrected-trace.jsonl --pace 5 --concurrency 2
./.venv/Scripts/python.exe -m scripts.run_official_evaluation --url http://127.0.0.1:18174 --output ../evals/artifacts/final-corrected.jsonl --trace ../evals/artifacts/final-corrected-trace.jsonl --resume --retry-incomplete --pace 8 --concurrency 1
```

## Hosted release verification

Use the existing Render service and its private Neon settings. Render auto-deploy is off. In the service's Deploys page, choose **Manual Deploy → Deploy a specific commit**, select the verified `main` SHA, and wait for readiness to pass. Then run the public probe from the repository root in PowerShell. [Render manual deploys](https://render.com/docs/deploys#manual-deploys)

```powershell
Set-Location backend
./.venv/Scripts/python.exe -m scripts.verify_render https://twiggy-genie-api-7h9v.onrender.com --evaluator
```

The Vercel deployment should reference the same `main` SHA. If the Git integration did not create it, open the existing project and choose **Deployments → Create Deployment**, enter the SHA, and select the `main` configuration. Promote a staged production deployment after the backend probe passes. Verify the production domain after promotion. The frontend proxy points at the existing Render origin, and the shared MCP URL is `https://twiggy-genie-api-7h9v.onrender.com/mcp`. Review one restaurant advisory, one explicit dish comparison, and add-after-emptying with a dedicated synthetic account. [Vercel manual Git deployments](https://vercel.com/docs/git#creating-a-deployment-from-a-git-reference) · [Frontend](https://twiggy-genie-self-three.vercel.app)
