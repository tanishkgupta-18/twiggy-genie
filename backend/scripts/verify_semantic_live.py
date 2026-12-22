"""Run supplementary Phase 7.1 prompts against a prepared local Genie stack."""

import argparse
import json
import re
from pathlib import Path
from secrets import token_urlsafe
from time import sleep
from typing import Any
from uuid import uuid4

import httpx2

PROMPTS = (
    "Recommend me breakfast which is light.",
    "Recommend sweet dishes.",
    "Can you recommend something sweet?",
    "Recommend some desserts.",
    "Kuch meetha suggest karo.",
    "Kuch khatta khana hai.",
    "Kuch chatpata batao.",
    "Give something very tikha.",
    "Mujhe bahut teekha khana hai.",
    "Recommend very spicy food.",
    "Recommend extremely spicy food.",
    "Recommend something not very spicy.",
    "Kuch bilkul teekha nahi chahiye.",
    "Recommend chatpata and teekha food.",
    "Suggest a light dinner.",
    "Suggest something filling.",
    "Suggest something crispy.",
    "Recommend evening snacks.",
    "Find budget-friendly dishes.",
    "Kuch halka aur chatpata under ₹200.",
    "Find spicy vegetarian food under ₹300 that arrives within 30 minutes with no peanuts.",
)

# Criteria use supplied catalog names and explicit numeric restrictions. An empty result is
# recorded for audit because the bounded retrieval cannot prove the entire catalog is empty.
DESSERT = r"custard|gulab jamun|rasmalai|brownie|chikki"
TANGY = r"lemon rice|bhel puri|pani puri|dabeli|chaat|pav bhaji"
LIGHT = r"idli|upma|poha|lemon rice|custard|pani puri|bhel puri"
STYLES = {
    0: r"idli|upma|poha",
    **dict.fromkeys(range(1, 5), DESSERT),
    **dict.fromkeys((5, 6, 13), TANGY),
    14: r"idli|upma|lemon rice|khichdi",
    15: r"biryani|paratha|noodles|pav bhaji|chole bhature|fried rice",
    16: r"dosa|medu vada|pani puri|vada pav",
    17: r"bhel puri|pani puri|medu vada|vada pav|dabeli",
    19: r"lemon rice|pani puri|bhel puri",
}
SPICE = {
    7: (4, 5),
    8: (4, 5),
    9: (4, 5),
    10: (5, 5),
    11: (0, 3),
    12: (0, 0),
    13: (3, 5),
    20: (3, 5),
}


def assess(record: dict[str, Any], index: int) -> str:
    if record["error"]:
        return str(record["error"])
    if record["cart_active"]:
        return "unexpected_cart_mutation"
    dishes = [item["dish"] for item in record["recommendations"]]
    if not dishes:
        return "review_no_match"
    if index in STYLES and any(not re.search(STYLES[index], dish["name"], re.I) for dish in dishes):
        return "style_mismatch"
    minimum, maximum = SPICE.get(index, (0, 5))
    prices = [dish["unit_price_paise"] for dish in dishes]
    for dish in dishes:
        if (
            dish["veg_type"] != "veg"
            or dish["allergens"] is None
            or "peanut" in dish["allergens"]
            or not minimum <= dish["spice_level"] <= maximum
            or dish["unit_price_paise"] > {19: 19999, 20: 29999}.get(index, 50000)
            or (index == 20 and (dish["eta_minutes"] is None or dish["eta_minutes"] > 30))
        ):
            return "hard_filter_mismatch"
    if index == 18 and prices != sorted(prices):
        return "price_order_mismatch"
    return "meets_criteria"


def run(
    client: httpx2.Client, prompt: str, conversation: str | None = None, revision: int = 0
) -> tuple[str, int, dict[str, Any]]:
    if conversation is None:
        created = client.post("/api/conversations")
        created.raise_for_status()
        conversation = created.json()["id"]
    path = f"/api/conversations/{conversation}"
    response = client.post(
        f"{path}/turns",
        json={"text": prompt, "turn_id": str(uuid4()), "expected_revision": revision},
    )
    response.raise_for_status()
    events = [
        json.loads(line.removeprefix("data: "))
        for line in response.iter_lines()
        if line.startswith("data: ")
    ]
    detail = client.get(path)
    detail.raise_for_status()
    state = detail.json()["state"]
    record = {
        "prompt": prompt,
        "continued": revision > 0,
        "intent": state["intent"],
        "search": state["search"],
        "cart_active": state["cart_id"] is not None,
        "cart_version": state["cart_version"],
        "recommendations": state["recommendations"],
        "text": next((e["text"] for e in events if e["type"] == "message_delta"), None),
        "metrics": events[-1]["metrics"],
        "error": state["error_code"],
    }
    return conversation, detail.json()["revision"], record


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--port", type=int, default=18071)
    parser.add_argument("--delay", type=float, default=2.0)
    parser.add_argument("--case", type=int, choices=range(1, len(PROMPTS) + 1), action="append")
    args = parser.parse_args()
    with (
        httpx2.Client(
            base_url=f"http://127.0.0.1:{args.port}", timeout=65, trust_env=False
        ) as client,
        args.output.open("w", encoding="utf-8") as output,
    ):
        signed = client.post(
            "/api/auth/signup",
            json={"email": f"{uuid4().hex}@example.com", "password": token_urlsafe(24)},
        )
        signed.raise_for_status()
        client.headers["Authorization"] = f"Bearer {signed.json()['token']}"
        client.patch(
            "/api/profile",
            json={"city": "Bengaluru", "diet": "veg", "budget": 500, "allergens": ["peanut"]},
        ).raise_for_status()
        for index, prompt in enumerate(PROMPTS):
            if args.case and index + 1 not in args.case:
                continue
            _, _, record = run(client, prompt)
            record["verification"] = assess(record, index)
            output.write(json.dumps(record, ensure_ascii=False) + "\n")
            output.flush()
            sleep(max(0, args.delay))
        if args.case:
            return
        conversation, revision, record = run(client, PROMPTS[-1])
        record["verification"] = assess(record, 20)
        output.write(json.dumps(record, ensure_ascii=False) + "\n")
        _, _, record = run(client, PROMPTS[1], conversation, revision)
        record["verification"] = assess(record, 1)
        output.write(json.dumps(record, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
