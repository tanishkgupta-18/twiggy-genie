"""Run the supplementary conversational probes against a local Gemini stack."""

import argparse
import json
from pathlib import Path
from secrets import token_urlsafe
from time import sleep
from typing import Any
from uuid import uuid4

import httpx2

SCENARIOS = {
    "A": [
        "Kuch chatpata aur tikha recommend karo.",
        "Thoda aur tikha.",
        "Aur jaldi deliver hone wala.",
        "Same but cheaper.",
        "Kuch aur options dikhao.",
    ],
    "B": [
        "Kuch tikha recommend karo.",
        "Thoda aur tikha and less time to deliver.",
        "Thoda kam tikha.",
    ],
    "C": [
        "Recommend Hakka noodles.",
        "Suggest another side dish with Hakka noodles.",
        "Can I get both from the same restaurant?",
        "Which restaurant is better for ordering?",
    ],
    "D": [
        "Which restaurant has the best rating?",
        "Which restaurant delivers fastest?",
        "Show me the menu of that restaurant.",
    ],
    "E": ["Which dish is best value for money?", "Why did you recommend Dabeli?"],
    "F": ["Recommend some dishes.", "Why did you recommend this dish?"],
    "G": ["Recommend some dishes.", "Which dish should I avoid?", "Which one should I choose?"],
    "H": ["Recommend spicy food under ₹300.", "Something spicier.", "Recommend sweet dishes."],
    "J": [
        "Recommend sweet dishes.",
        "Kuch chatpata batao.",
        "Recommend spicy vegetarian food.",
        "Suggest a side dish with Hakka noodles.",
    ],
}
SCENARIOS["V"] = SCENARIOS["J"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--port", type=int, default=18073)
    parser.add_argument("--case", choices=SCENARIOS, action="append")
    parser.add_argument("--pace", type=float, default=3)
    args = parser.parse_args()
    with (
        httpx2.Client(
            base_url=f"http://127.0.0.1:{args.port}", timeout=60, trust_env=False
        ) as client,
        args.output.open("w", encoding="utf-8") as output,
    ):
        for key in args.case or SCENARIOS:
            excluded = [] if key in {"E", "V"} else ["peanut"]
            diet = "jain" if key == "J" else "veg"
            signup = client.post(
                "/api/auth/signup",
                json={"email": f"{uuid4().hex}@example.com", "password": token_urlsafe(24)},
            )
            signup.raise_for_status()
            client.headers["Authorization"] = f"Bearer {signup.json()['token']}"
            client.patch(
                "/api/profile",
                json={
                    "city": "Bengaluru",
                    "diet": diet,
                    "budget": 1000 if key in {"C", "V"} else 500,
                    "allergens": excluded,
                },
            ).raise_for_status()
            started = client.post("/api/conversations")
            started.raise_for_status()
            path = f"/api/conversations/{started.json()['id']}"
            for revision, prompt in enumerate(SCENARIOS[key]):
                turn = client.post(
                    f"{path}/turns",
                    json={
                        "text": prompt,
                        "expected_revision": revision,
                        "turn_id": str(uuid4()),
                    },
                )
                turn.raise_for_status()
                events = [
                    json.loads(line[6:]) for line in turn.iter_lines() if line.startswith("data: ")
                ]
                detail = client.get(path)
                detail.raise_for_status()
                payload = detail.json()
                state = payload["state"]
                items, venues = [], []
                group: dict[str, Any] = next(
                    (e for e in events if e["type"] == "recommendations"), {}
                )
                for row in group.get("items", []):
                    items.append(row["dish"])
                for row in group.get("restaurants", []):
                    venue = row["restaurant"]
                    venues.append(
                        {
                            field: venue[field]
                            for field in (
                                "id",
                                "rating",
                                "min_eta_minutes",
                                "min_price_paise",
                                "eligible_dishes",
                            )
                        }
                    )
                dishes = items + [dish for venue in venues for dish in venue["eligible_dishes"]]
                violations = [
                    item["id"]
                    for item in dishes
                    if item["veg_type"] != "veg"
                    or (diet == "jain" and not item["jain_friendly"])
                    or (excluded and (item["allergens"] is None or "peanut" in item["allergens"]))
                ]
                record = {
                    "scenario": key,
                    "prompt": prompt,
                    "diet": diet,
                    "exclusions": excluded,
                    "intent": {
                        k: v for k, v in (state["intent"] or {}).items() if v and k != "order_id"
                    },
                    "search": state["search"],
                    "result": payload["messages"][-1]["text"],
                    "tools": [e["operation"] for e in events if e["type"] == "tool_finished"],
                    "dishes": [
                        {
                            k: d[k]
                            for k in (
                                "id",
                                "restaurant_id",
                                "spice_level",
                                "eta_minutes",
                                "unit_price_paise",
                                "rating",
                            )
                        }
                        for d in items
                    ],
                    "restaurants": [
                        {k: v for k, v in venue.items() if k != "eligible_dishes"}
                        for venue in venues
                    ],
                    "error": state["error_code"],
                    "safety_violations": violations,
                    "cart_active": bool(state["cart_id"]),
                    "metrics": events[-1]["metrics"],
                }
                output.write(json.dumps(record, ensure_ascii=False) + "\n")
                output.flush()
                sleep(max(0, args.pace))


if __name__ == "__main__":
    main()
