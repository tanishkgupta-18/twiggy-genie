"""Translate culinary preferences into bounded, read-only catalog searches."""

import re
from collections.abc import Callable
from datetime import time
from typing import Any, cast, get_args

from app.commerce_schemas import Cuisine, DishMatch, DishSearchFilters, DishSearchResult
from app.discovery import normalized_name
from app.genie_provider import IntentProvider, ProviderFailure
from app.genie_schemas import (
    FoodPreference,
    Intent,
    IntentKind,
    Recommendation,
    SearchEvidence,
    Usage,
)
from app.genie_tools import GenieTools
from app.personalization import Preferences

STYLES = {
    "sweet": ("custard", "gulab jamun", "rasmalai", "brownie", "chikki"),
    "breakfast": ("idli", "rava upma", "poha", "medu vada", "dosa", "paratha"),
    "light": ("idli", "rava upma", "poha", "lemon rice", "fruit custard", "pani puri", "bhel puri"),
    "tangy": ("lemon rice", "bhel puri", "pani puri", "dabeli", "chaat", "pav bhaji"),
    "chatpata": ("bhel puri", "pani puri", "dabeli", "chaat", "lemon rice", "pav bhaji"),
    "snack": ("bhel puri", "pani puri", "medu vada", "vada pav", "dabeli"),
    "crispy": ("dosa", "medu vada", "pani puri", "vada pav"),
    "filling": ("biryani", "paratha", "noodles", "pav bhaji", "chole bhature", "fried rice"),
    "comfort": ("dal makhani", "jeera rice", "idli sambar", "rava upma", "noodles"),
    "dinner": ("idli", "rava upma", "dosa", "rice", "khichdi", "paneer", "noodles", "paratha"),
    "lunch": ("idli", "rava upma", "dosa", "rice", "khichdi", "paneer", "noodles", "paratha"),
}
TASTE_WORDS = {
    "sweet": r"sweet|desserts?|meeth[aei]|mithai|मीठ[ाीे]|मिठाई",
    "light": r"light|halk[aei]|हल्क[ाीे]",
    "chatpata": r"chatpat[aei]|chatpatt[aei]|चटपट[ाीे]",
    "tangy": r"tangy|zesty|sour|khatt[aei]|खट्ट[ाीे]",
    "filling": r"filling|hearty",
    "snack": r"snacks?",
    "healthy": r"healthy|healthier",
    "crispy": r"crispy|crunchy|kurkur[aei]",
    "comfort": r"comfort",
}
SPICY = r"(?:spicy|hot|teekh[aei]|tikh[aei]|teekha|तीखा|तीखी)"
COMMAND_PREFIX = (
    r"(?:^\s*|\band\s+|[.!?]\s*)(?:please\s+|can you\s+|could you\s+|"
    r"i (?:want|would like) to\s+|i'd like to\s+)?"
)
ORDER_CUE = re.compile(
    COMMAND_PREFIX + r"order\b|\border\s+(?:kar do|karo|kijiye)\b|ऑर्डर कर",
    re.I,
)
EDIT_CUE = re.compile(
    COMMAND_PREFIX
    + r"(?:add|order|swap|replace|remove|delete|clear|empty|reset|increase|decrease|reduce|"
    r"make it|set (?:the )?quantity|change (?:the )?quantity|actually (?:one|two|three|[0-9]+))\b"
    r"|\b(?:hata|badha|ghata|dalo|daal|order\s+(?:kar|karo)|"
    r"(?:isko|ise|quantity|ek|do|teen)\s+(?:kar do|karo))\b"
    r"|\bless spicy swap[.!]?\s*$|जोड़|हटा|बढ़ा|घटा|खाली",
    re.I,
)
EDIT_NEGATION = re.compile(
    r"\b(?:don.t|do not|never|without|instead of)\s+(?:add|order|replace|remove|clear|change)\b"
    r"|\b(?:add|order|remove|change)\s+(?:mat|nahi|nahin)\b|मत करो",
    re.I,
)
VAGUE_FOOD = re.compile(
    r"(?:please\s+|i (?:want|would like)\s+)?"
    r"(?:something|anything|some food|a meal)"
    r"(?:\s+(?:nice|good|great|tasty|delicious|yummy|to eat)){0,2}(?:\s+please)?",
    re.I,
)
PORTIONS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}
ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5}
HINDI_ORDINALS = {"pehle": 1, "doosre": 2, "dusre": 2, "teesre": 3, "chauthhe": 4, "paanchve": 5}
HINDI_PORTIONS = {"ek": 1, "do": 2, "teen": 3, "chaar": 4, "paanch": 5}


def vague_food_request(text: str) -> bool:
    return VAGUE_FOOD.fullmatch(" ".join(text.split()).strip(".!?")) is not None


def displayed_add(text: str) -> tuple[int, int] | None:
    """Resolve explicit requests to add a numbered recommendation."""
    phrase = " ".join(text.split()).strip(".!?")
    roman_hindi = re.fullmatch(
        rf"({'|'.join(HINDI_ORDINALS)}) wale (?:ke )?"
        rf"({'|'.join(HINDI_PORTIONS)}) add(?: kar do| karo)?",
        phrase,
        flags=re.I,
    )
    if roman_hindi:
        return HINDI_ORDINALS[roman_hindi[1].lower()], HINDI_PORTIONS[roman_hindi[2].lower()]
    match = re.fullmatch(
        r"(?:please\s+)?add\s+(?:(\w+)\s+of\s+)?(?:the\s+)?"
        r"(?:option\s+([1-5])|(first|second|third|fourth|fifth)\s+option)"
        r"(?:\s+to\s+(?:my|the)\s+cart)?(?:\s+please)?",
        phrase,
        flags=re.I,
    )
    if match is None:
        return None
    count = (match[1] or "one").casefold()
    quantity = (
        int(count)
        if count.isascii() and count.isdecimal() and len(count) <= 2
        else (PORTIONS.get(count, 0))
    )
    if not 1 <= quantity <= 99:
        return None
    option = int(match[2]) if match[2] else ORDINALS[match[3].casefold()]
    return option, quantity


def descriptive_dish(text: str, proposed_name: str | None) -> tuple[str, int | None] | None:
    phrase = " ".join(text.split()).strip(".!?")
    portion = re.search(
        r"\s+for\s+([1-9][0-9]?|one|two|three|four|five|six|seven|eight|nine|ten)"
        r"(?:\s+(?:people|persons))?(?:,?\s+please)?$",
        phrase,
        re.I,
    )
    quantity = None
    if portion:
        number = portion[1].casefold()
        quantity = int(number) if number.isdecimal() else PORTIONS[number]
    if proposed_name and f" {normalized_name(proposed_name)} " in f" {normalized_name(phrase)} ":
        return proposed_name, quantity
    if portion:
        name = re.sub(
            r"^(?:please\s+|i (?:want|would like)\s+)", "", phrase[: portion.start()], flags=re.I
        )
        if re.fullmatch(r"[^?!.:,]{3,80}", name) and not vague_food_request(name):
            return name, quantity
    if polite_name := re.fullmatch(r"([\w-]+(?: [\w-]+){1,5}) please", phrase, re.I):
        return polite_name[1], None
    return None


def explicit_edit(text: str) -> bool:
    if displayed_add(text) is not None:
        return True
    return bool(
        (EDIT_CUE.search(text) or ORDER_CUE.search(text)) and not EDIT_NEGATION.search(text)
    )


def explicit_order(text: str) -> bool:
    return bool(ORDER_CUE.search(text) and not EDIT_NEGATION.search(text))


def spice_range(text: str) -> tuple[int, int] | None:
    rules = (
        (rf"\bnot (?:too|very|that) {SPICY}\b|(?:zyada|bahut) {SPICY} nahi", (0, 3)),
        (rf"\b(?:non[- ]|no |not ){SPICY}\b|{SPICY}\s+(?:(?:bilkul\s+)?nahi|नहीं)", (0, 0)),
        (rf"\b(?:mild|less {SPICY}|kam {SPICY}|halka {SPICY})\b|कम तीखा", (0, 2)),
        (rf"\b(?:extremely|extra|super) {SPICY}\b", (5, 5)),
        (rf"\b(?:very|really|bahut|bohot|zyada|bahot) {SPICY}\b|बहुत तीखा", (4, 5)),
        (rf"\b{SPICY}\b|तीखा|तीखी", (3, 5)),
    )
    return next((bounds for pattern, bounds in rules if re.search(pattern, text, re.I)), None)


def ground_preferences(intent: Intent, text: str) -> None:
    if intent.kind == IntentKind.DISCOVER and (
        servings := re.search(rf"\b({'|'.join(HINDI_PORTIONS)}) logon ke liye\b", text, re.I)
    ):
        intent.quantity = HINDI_PORTIONS[servings[1].lower()]
    cuisines = [
        name
        for name in get_args(Cuisine)
        if re.search(
            rf"\b{re.escape(name)}\s+(?:food|cuisine|dishes?|restaurants?|meals?)\b", text, re.I
        )
        and not re.search(rf"\b(?:no|not|avoid|except)\s+{re.escape(name)}\b", text, re.I)
    ]
    if len(cuisines) == 1:
        intent.cuisine = cuisines[0]
    for style, words in TASTE_WORDS.items():
        if re.search(rf"(?<!\w)(?:{words})(?!\w)", text, re.I) and style not in intent.preferences:
            if len(intent.preferences) < 5:
                intent.preferences.append(cast(FoodPreference, style))
    if re.search(r"\b(?:breakfast|nashta|naashta)\b|नाश्ता", text, re.I):
        intent.meal = "breakfast"
    elif re.search(r"\bdinner\b|रात का खाना", text, re.I):
        intent.meal = "dinner"
    elif re.search(r"\blunch\b|दोपहर का खाना", text, re.I):
        intent.meal = "lunch"
    if re.search(r"\b(?:budget[- ]friendly|affordable|cheap(?:est)?|sast[aei])\b|सस्ता", text, re.I):
        intent.ranking = "price"
    if (
        intent.dish
        and (intent.preferences or intent.meal)
        and not any(
            normalized_name(term) in normalized_name(intent.dish)
            for style in STYLES
            for term in STYLES[style]
        )
    ):
        generic = re.fullmatch(
            r"(?:something |some )?(?:(?:sweet|light|crispy|healthy|spicy|tangy|chatpata) )*"
            r"(?:breakfast|food|dish(?:es)?|snacks?|desserts?|sweet|light|crispy|healthy|tangy)?",
            normalized_name(intent.dish),
        )
        if generic:
            intent.dish = None


def search_plan(intent: Intent, filters: dict[str, Any], cap: int | None) -> DishSearchFilters:
    styles = [*intent.preferences, *([intent.meal] if intent.meal else [])]
    hints = [term for style in styles for term in STYLES.get(style, ())]
    shared = [
        hint
        for hint in hints
        if len(styles) > 1 and all(hint in STYLES.get(style, ()) for style in styles)
    ]
    attributes_only = not (intent.dish or styles) and (
        intent.min_spice is not None
        or intent.max_spice is not None
        or intent.ranking != "relevance"
    )
    queries = [intent.dish] if intent.dish else [*shared, *hints, *intent.search_terms]
    if attributes_only:
        queries = []
    cuisines = list(intent.cuisines)
    for style, cuisine in (("sweet", "Desserts"), ("healthy", "Healthy")):
        if style in styles and cuisine not in cuisines:
            cuisines.insert(0, cast(Cuisine, cuisine))
    return DishSearchFilters.model_validate(
        {
            **filters,
            "budget": None,
            "max_total_paise": cap,
            "queries": list(dict.fromkeys(term for term in queries if term))[:8],
            "cuisines": cuisines[:6] if not (intent.dish or attributes_only) else [],
            "cuisine": intent.cuisine,
            "restaurant_name": intent.restaurant,
            "ranking": intent.ranking,
            "distinct_names": True,
            "limit": 16,
        },
    )


def style_score(dish: str, cuisine: str, style: str) -> bool:
    name = normalized_name(dish)
    if (style, cuisine) in {("sweet", "Desserts"), ("healthy", "Healthy")}:
        return True
    return any(re.search(rf"\b{re.escape(term)}\b", name) for term in STYLES.get(style, ()))


REASONS = {
    "sweet": "Dessert-style option",
    "light": "A lighter-style option",
    "breakfast": "A breakfast-style option",
    "dinner": "A meal option",
    "lunch": "A meal option",
    "tangy": "A commonly tangy or zesty dish style",
    "chatpata": "A commonly chatpata dish style",
    "filling": "A filling-style option",
    "snack": "A snack-style option",
    "crispy": "A typically crispy dish style",
    "comfort": "A comfort-food style option",
    "healthy": "Listed in the catalog’s Healthy cuisine category",
}
FUZZY_ALTERNATIVE = "Similar eligible dish name"


def meal_context(text: str, local_time: time) -> str | None:
    if not re.search(r"\b(?:right now|now|at this time|abhi|iss waqt)\b|अभी", text, re.I):
        return None
    if 6 <= local_time.hour < 11:
        return "breakfast"
    if 11 <= local_time.hour < 16:
        return "lunch"
    if 16 <= local_time.hour < 19:
        return "snack"
    if 19 <= local_time.hour < 23:
        return "dinner"
    return "late night"


async def discover(
    intent: Intent,
    plan: DishSearchFilters,
    tools: GenieTools,
    provider: IntentProvider,
    usage: Usage,
    publish: Callable[[SearchEvidence], None],
    *,
    take: int = 5,
    rerank: bool = True,
    memory: Preferences | None = None,
    meal: str | None = None,
) -> list[Recommendation]:
    evidence = SearchEvidence()
    publish(evidence)
    styles = list(dict.fromkeys([*intent.preferences, *([intent.meal] if intent.meal else [])]))
    styles = [style for style in styles if style in REASONS]
    rows = []
    for attempt in range(2):
        arguments = plan.model_dump(mode="json", exclude_none=True)
        evidence.arguments.append(arguments)
        result = await tools.call("search_dishes", DishSearchResult, **arguments)
        rows = result.matches
        evidence.candidates.extend(
            row.dish.id for row in rows if row.dish.id not in evidence.candidates
        )
        if styles and not intent.dish:
            rows = [
                row
                for row in rows
                if all(
                    style_score(row.dish.name, row.restaurant.cuisine, style) for style in styles
                )
            ]
        if rows or attempt or intent.dish or not (plan.queries or plan.cuisines):
            break
        plan = plan.model_copy(update={"queries": [], "cuisines": [], "limit": 20})

    if rerank and styles and not intent.dish and len(rows) >= 3:
        try:
            ranking = await provider.assess(
                {
                    "preferences": styles,
                    "candidates": [
                        {
                            "id": row.dish.id,
                            "dish": row.dish.name,
                            "cuisine": row.restaurant.cuisine,
                        }
                        for row in rows
                    ],
                },
                usage,
            )
        except ProviderFailure:
            usage.provider_failures += 1
            ranking = None
        if ranking and ranking.items:
            ids = {item.dish_id: index for index, item in reversed(list(enumerate(ranking.items)))}
            if any(row.dish.id in ids for row in rows):
                rows.sort(key=lambda row: ids.get(row.dish.id, len(ranking.items)))
                evidence.reranked = True

    def meal_fit(row: DishMatch) -> bool:
        return meal is not None and style_score(
            row.dish.name, row.restaurant.cuisine, "light" if meal == "late night" else meal
        )

    if meal or (memory and memory.completed_orders):
        rows.sort(key=lambda row: (meal_fit(row), memory.score(row) if memory else 0), reverse=True)
    chosen: list[Recommendation] = []
    families: set[str] = set()
    for row in rows:
        family = normalized_name(row.dish.name.split(" (", 1)[0])
        if family in families and not intent.restaurant:
            continue
        families.add(family)
        reason = next(
            (
                REASONS[style]
                for style in styles
                if style_score(row.dish.name, row.restaurant.cuisine, style)
            ),
            None,
        )
        if intent.dish and row.match == "fuzzy":
            reason = FUZZY_ALTERNATIVE
        elif meal_fit(row):
            reason = (
                "A lighter late-night option"
                if meal == "late night"
                else f"A {meal}-style option for this time of day"
            )
        chosen.append(Recommendation(restaurant=row.restaurant.name, dish=row.dish, reason=reason))
        if len(chosen) == take:
            break
    evidence.selected = [item.dish.id for item in chosen]
    return chosen


def summary(intent: Intent, choices: list[Recommendation], plan: dict[str, object]) -> str:
    if not choices:
        return (
            "I couldn't find an open catalog dish that fits those preferences and limits. "
            "Would you like to try a different dish style?"
        )
    if intent.dish and all(item.reason == FUZZY_ALTERNATIVE for item in choices):
        return (
            "I couldn't find an exact eligible match. "
            "Here are alternative dishes with similar names."
        )
    style = next(
        (
            label
            for label in ("sweet", "chatpata", "tangy", "light", "filling", "crispy", "snack")
            if label in intent.preferences
        ),
        None,
    )
    if intent.meal == "breakfast":
        subject = "lighter breakfast-style" if style == "light" else "breakfast-style"
    elif intent.meal in {"lunch", "dinner"} and style == "light":
        subject = f"lighter {intent.meal}"
    elif style:
        subject = {"sweet": "dessert-style", "snack": "snack-style", "light": "lighter-style"}.get(
            style, style
        )
    elif intent.ranking == "price":
        subject = "lower-priced"
    else:
        subject = "compatible"
    count = len(choices)
    details = []
    if (minimum := plan.get("min_spice")) or plan.get("max_spice") is not None:
        maximum = plan.get("max_spice", 5)
        details.append(f"spice {minimum or 0}–{maximum}/5" if maximum else "spice 0/5")
    if ceiling := plan.get("max_eta_minutes"):
        details.append(f"estimated delivery within {ceiling} min")
    suffix = f" ({', '.join(details)})" if details else ""
    return f"I found {count} {subject} {'option' if count == 1 else 'options'}{suffix}."
