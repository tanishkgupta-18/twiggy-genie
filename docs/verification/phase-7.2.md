# Phase 7.2 local verification

The probes used Gemini 3.5 Flash-Lite, LangGraph, the official MCP client over Streamable HTTP, and PostgreSQL seeded from the original catalog. The service clock was set to 20:00 IST. Accounts and their credentials were generated locally. The [JSONL evidence](phase-7.2.jsonl) includes prompts, selected stable IDs, relevant filter arguments, terminal status, and usage. The 40 supplied competition intents were outside this verification.

| Sequence | Verification criterion | Observed outcome |
|---|---|---|
| A · Chatpata refinement | Keep flavor, improve spice first, then improve ETA without losing the gain. | The follow-up moved the reference to 4/5 at 50 minutes. A subsequent result retained 4/5 and moved to 38 minutes. The cheaper and different-option searches reported that the bounded eligible pool contained no further compatible result. |
| B · Simultaneous goals | Improve both spice and ETA relative to the displayed set. For milder, favor a modest step and retain the faster delivery boundary. | D1665 reached 5/5 at 34 minutes. The milder turn returned 3–4/5 options, all at or below 34 minutes, with 4/5 options first. |
| C · Side dish and restaurant | Exclude the main, stay with one restaurant, and keep the combined price within budget. | The final check paired Hakka noodles D2874 with Veg Manchurian D2851 at R115, with a combined ₹681 within the ₹1,000 test budget. The next turn confirmed the shared restaurant. The independent restaurant question returned restaurant cards. |
| D · Rating, fastest and menu | Use restaurant-level facts and resolve “that restaurant” to the named winner. | The rating result named Chaat Hub 1 at 4.7/5. The fastest result named Sweet Corner 85, with a 17-minute fastest eligible estimate. The menu turn retrieved R085 through `get_menu`. |
| E · Value and explanation | Compare price against dish rating, then explain the stored basis without fresh retrieval. | Dabeli D2718 was ₹92 and rated 4.9/5. The explanation cited the actual price-per-rating-point policy and made zero MCP tool calls. |
| F · Ambiguous explanation | Ask which dish when several cards fit “this.” | Genie asked which dish to explain and made zero MCP tool calls for the question. |
| G · Advisory | Ask for an avoidance criterion, then give a grounded choice when asked. | Genie asked whether to compare allergens, diet, spice, price, or delivery time. It later chose the displayed Fruit Custard at ₹100 and 4.9/5 using the value policy. |
| H · Independent dessert search | Keep the earlier cap during contextual spice refinement and reset the search-specific spice and budget when changing topics. | Both spicy turns used the under-₹300 request. The dessert turn used the saved ₹500 profile cap and peanut exclusion and showed three dessert families. |
| J and V · Diet and allergy profiles | Compare vegetarian accounts with and without peanut exclusion and a Jain account with peanut exclusion. Revalidate historical Add after updating the profile. | Peanut Chikki D1367 appeared for the vegetarian account without exclusions. The exclusion profiles had zero displayed diet or peanut violations in the measured probes. A scripted historical Add of a newly prohibited dish returned `ALLERGEN`, leaving the cart empty. |

The first pairing attempt in the recheck obtained eligible candidates but the optional provider ranking failed. A final run returned both catalog-backed sides. The no-exclusion run also exposed a malformed model-proposed main name. The controller now uses the name grounded in the actual request and the deterministic test covers that case.

The first exploratory Phase 7.2 pass hit provider timeouts. The completed sequential run, focused recheck, and final pairing run distinguish transient provider failures from catalog outcomes. Flavor and pair suitability are culinary judgments. Meal and price estimates use the verified catalog and the stated simulation clock. The probe counts are separate from billing and from official evaluation.

| Run | Turns | Gemini calls | MCP tool calls | Input / output tokens | Median turn |
|---|---:|---:|---:|---:|---:|
| Phase 7.1 baseline | 10 | 10 | 18 | 6,502 / 576 | 4.84 s |
| Completed sequences | 29 | 33 | 50 | 27,052 / 1,763 | 2.60 s |
| Comparative and profile recheck | 25 | 31 | 45 | 24,281 / 2,187 | 6.67 s |
| Final pairing | 4 | 5 | 8 | 3,872 / 249 | 8.50 s |
| Final vegetarian no-exclusions check | 4 | 8 | 9 | 4,833 / 976 | 16.12 s |

The final vegetarian no-exclusions profile returned Peanut Chikki on its dessert turn, and later returned the same-restaurant Manchurian and Chilli Paneer options. The completed Phase 7.2 runs recorded eight failed provider attempts recovered through retries or optional-path handling, zero terminal errors, zero displayed allergen or diet violations, and zero unintended active carts. The named explanation and ambiguous explanation both made zero MCP tool calls.
