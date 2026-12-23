# Working on Twiggy Genie

## Scope and workflow

- The project delivers a Commerce API, an authenticated remote MCP server, and Genie, a web agent that orders through the same MCP tools as external clients. The competition brief in [REQUIREMENTS.md](REQUIREMENTS.md) and the supplied dataset define the contracts. See [ARCHITECTURE.md](ARCHITECTURE.md) and [PLAN.md](PLAN.md) for proposed policies and phase acceptance.
- Preserve the official Phase 8 evidence. The approved Phase 9 scope is preference memory, browser voice, time-aware ranking and Hinglish verification. Group ordering and weather are deferred. Complete only the current authorized phase, run its acceptance checks, and update PLAN.md and relevant docs. Obtain separate approval before Phase 10 or external deployment.
- Inspect the working tree before editing. Preserve supplied IDs, source data, and user changes. Obtain approval for destructive actions, credentials, external integrations, publishing, and deployment. Keep the public repository free of bundled dataset files until redistribution rights are confirmed.

## Architecture and coding

- Use FastAPI, Pydantic, SQLAlchemy, Alembic and PostgreSQL for the modular backend. Use the official Python MCP SDK at `/mcp`, LangGraph with a configurable Gemini adapter, and Next.js, React, TypeScript, Tailwind CSS, shadcn/ui and Lucide for the web UI. Record any approved departures with their rationale.
- Keep commerce rules in domain services used by both adapters. Route Genie's commerce calls through authenticated MCP, including approval-driven placement. Keep provider APIs and model output outside authorization and pricing decisions.
- Use typed transport schemas, stable machine-readable errors, explicit transactions, migrations, and idempotent dataset ingestion. Derive ownership from verified credentials. Use server-owned prices and integer paise. Preserve order snapshots and relationships in PostgreSQL.
- Keep modules small and tests focused on public entry points and real failure modes. Use lockfiles and pin compatible runtime and tool versions. Explain assumptions near the code that enforces them.
- Apply schema changes through Alembic. Run destructive downgrade checks only on disposable databases or schemas. Validate both catalog formats before transactional seeding.
- Keep the profile → cart → confirmation lock order for checkout. Store confirmation digests and bind approval evidence to a preview and channel. Preserve the first-party approval requirement and the distinct high-value approval when adding MCP or Genie.
- Keep exactly one stateless Streamable HTTP endpoint at `/mcp`. Authenticate each request before SDK dispatch and derive commerce ownership and checkout channel from its verified capability. Preserve the evaluator mint contract. Keep Gemini proposals outside the controller-only approval and placement path.
- Keep web access credentials in memory, stream through the same-origin proxy, and preserve the backend's path-scoped HttpOnly refresh cookie. Cart controls send typed revision-bound conversation turns. Use explicit conversation actions for approvals and never send a raw confirmation handle to the browser.
- Use live IST for opening-hours checks by default, with an explicit simulation switch and injectable test clock. Keep simulated order-status timing separate from delivery ETA. Persist applicable hard constraints before Genie applies a cart mutation and verify ordinary ordering through the eight mandatory MCP tools.
- Keep preference summaries owner-scoped and separate from checkout profile revisions. Use learned preferences and meal context only to rank eligible recommendations. Browser dictation edits the draft and uses the existing authenticated text and approval flow.
- Use installed tooling and official documentation. Any additional Codex skill or external MCP integration requires a concrete blocker and owner approval.

## Security and verification

- Use Argon2id, scoped JWT validation and least-privilege credentials. Keep keys in private environment settings. Redact bearer tokens, addresses, confirmation IDs, and raw model or tool metadata from logs and traces.
- Treat every model suggestion, tool payload, dataset string and user input as untrusted. Validate it, use plain text rendering, allowlist tool calls, and enforce diet, allergens, budgets and availability in the backend. Lock and revalidate a preview before creating an order. Require human approval in Genie and a second step above ₹2,000.
- Run relevant pytest checks and PostgreSQL integration tests in each backend phase, MCP Inspector in the MCP phase, and Playwright on rendered desktop and mobile workflows. Test races against PostgreSQL. Keep scripted or mocked tests distinct from live LLM evaluation. Publish measured results, case failures and evidence in README.md.
- Keep README instructions runnable once scaffolding exists. Document client approval boundaries, assumptions and actual limitations. Preserve the 40 supplied intents and report fixture variants separately. Maintain walkthrough questions and answers grounded in shipped code and measured evaluation runs.
