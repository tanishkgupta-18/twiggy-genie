"""Read-only catalog decisions grounded in the displayed conversation context."""

import re
from statistics import median_low
from typing import TYPE_CHECKING

from app.commerce_policy import allows_diet, strongest_diet, within_spice
from app.commerce_schemas import DishSearchResult, DishSummary, MenuResult, SearchResult
from app.discovery import normalized_name
from app.genie_provider import ProviderFailure
from app.genie_schemas import (
    Intent,
    Recommendation,
    Recommendations,
    RestaurantRecommendation,
    SearchContext,
    SearchEvidence,
)
from app.genie_search import explicit_edit

if TYPE_CHECKING:
    from app.genie_workflow import Workflow

COMPARATIVES = {
    "spicier": (
        r"\b(?:spicier|more spicy|zyada (?:teekha|tikha))\b"
        r"|(?<!chatpata )(?<!chatpati )(?<!khata )\baur (?:teekha|tikha)\b"
    ),
    "milder": r"\b(milder|less spicy|kam (?:teekha|tikha))\b",
    "faster": r"\b(faster|less time|sooner|(?:aur )?jaldi deliver)\b",
    "cheaper": r"\b(cheaper|less expensive|more affordable|aur sasta|aur affordable)\b",
    "better_rated": r"\b(better rated|higher rated|higher rating)\b",
    "lighter": r"\b(lighter|aur halka)\b",
    "different": r"\b(other options|more options|different options|aur options)\b",
}
EXPLAIN = re.compile(r"\b(?:why|kyun|kyon)\b", re.I)
ADVICE = re.compile(
    r"\b(?:(?:which|what|restaurants?)\b[^?]{0,45}\bavoid"
    r"|should i (?:choose|pick|eat)|which one should)\b",
    re.I,
)
CONTEXT = re.compile(r"\b(?:these|those|both|same|this|that|inme|previous|of them)\b", re.I)
VENUE = re.compile(r"\b(?:restaurants?|kaunsa restaurant)\b", re.I)
ORDINAL = re.compile(
    r"\b(?:first|second|third|fourth|fifth|pehl[aei]|doosr[aei]|[1-5](?:st|nd|rd|th)?)\b", re.I
)
PAIR_STYLES = {
    "noodles": ("manchurian", "spring roll", "dumpling", "soup"),
    "fried rice": ("manchurian", "spring roll", "dumpling", "soup"),
    "biryani": ("raita", "salad", "kebab"),
    "dosa": ("vada", "sambar", "chutney"),
    "idli": ("vada", "sambar", "chutney"),
}
DRINK_STYLES = ("lassi", "juice", "tea", "coffee", "buttermilk", "lemonade")


def historical_only(text: str) -> bool:
    return not explicit_edit(text) and bool(EXPLAIN.search(text) or ADVICE.search(text))


def literal_dish_comparison(text: str) -> tuple[str, str] | None:
    phrase = text.strip().rstrip(".!?")
    if VENUE.search(phrase):
        return None
    phrase = re.sub(r"\s+(?:compare them|please compare them)$", "", phrase, flags=re.I)
    matched = re.fullmatch(
        r"(?:please\s+)?(?:compare\s+)?([^?!.]{1,80}?)\s+(?:vs\.?|versus)\s+([^?!.]{1,80})",
        phrase,
        re.I,
    ) or re.fullmatch(r"compare\s+([^?!.]{1,80}?)\s+and\s+([^?!.]{1,80})", phrase, re.I)
    if not matched:
        return None
    first, second = (name.strip() for name in matched.groups())
    if any(
        CONTEXT.search(name) or ORDINAL.fullmatch(name) or normalized_name(name) in {"it", "them"}
        for name in (first, second)
    ):
        return None
    return first, second


def ground_objective(intent: Intent, text: str) -> None:
    if explicit_edit(text):
        return
    phrase = text.casefold()
    changes = [name for name, pattern in COMPARATIVES.items() if re.search(pattern, phrase)]
    if pair_names := literal_dish_comparison(text):
        intent.objective = "compare"
        intent.references = list(pair_names)
        intent.follows_context = False
    elif EXPLAIN.search(phrase):
        intent.objective = "explain"
    elif ADVICE.search(phrase):
        intent.objective = "advice"
        if re.search(r"\bavoid\b", phrase):
            intent.advice_goal = "avoid"
            criteria = (
                ("allergen", r"allerg|peanut|ingredient"),
                ("diet", r"diet|jain|vegetarian"),
                ("spice", r"spic|tikha|teekha"),
                ("price", r"price|budget|cost|expensive"),
                ("eta", r"slow|delivery|eta"),
                ("rating", r"rat(?:ed|ing|ings)"),
            )
            criterion = next((key for key, pattern in criteria if re.search(pattern, phrase)), None)
            intent.criterion = Intent.model_validate(
                {"kind": intent.kind, "criterion": criterion}
            ).criterion
    elif re.search(r"\b(?:side dish|goes well with|drink with|along with|pair with)\b", phrase):
        intent.objective = "pair"
    elif re.search(r"\bmenu\b", phrase) and (VENUE.search(phrase) or intent.restaurant):
        intent.objective = "menu"
    elif VENUE.search(phrase) and re.search(r"\b(?:both|together)\b", phrase):
        intent.objective = "restaurant"
    elif VENUE.search(phrase) and re.search(
        r"\b(which|recommend|kaunsa|best|find|compare|show)\b", phrase
    ):
        intent.objective = (
            "compare"
            if CONTEXT.search(phrase) and not re.search(r"\bboth\b", phrase)
            else "restaurant"
        )
        if re.search(r"\b(?:rating|rated)\b", phrase):
            intent.criterion = "rating"
        elif re.search(r"\b(?:fastest|quickest|jaldi)\b", phrase):
            intent.criterion = "eta"
        elif re.search(r"\b(?:cheapest|affordable|sasta)\b", phrase):
            intent.criterion = "price"
    elif re.search(r"\b(?:value for money|best value|worth the price)\b", phrase):
        intent.objective = "value"
    elif changes or re.search(r"\bsame but\b", phrase):
        intent.objective = "refine"
        if re.fullmatch(
            r"(?:thoda\s+)?(?:aur\s+)?jaldi deliver(?: hone wala)?[.!?]?", phrase.strip()
        ):
            intent.references = []
            intent.dish = None
            intent.option = None
    elif re.search(r"\bchatpat[aei] aur (?:teekha|tikha)\b", phrase):
        intent.objective = "dish"
        intent.changes = []
    elif (
        intent.objective in {"advice", "compare", "refine"}
        and re.search(r"\b(?:recommend|suggest|find)\b", phrase)
        and not CONTEXT.search(phrase)
    ):
        intent.objective = "dish"
        intent.changes = []
    if changes:
        intent.changes = Intent.model_validate({"kind": intent.kind, "changes": changes}).changes
    if intent.objective != "dish" and not ORDINAL.search(phrase):
        intent.option = None
    if intent.objective == "refine":
        intent.references = [
            name
            for name in intent.references
            if normalized_name(name) in normalized_name(text)
            and normalized_name(name)
            not in {"dish", "food", "option", "options", "previous option"}
        ]
        if intent.dish and normalized_name(intent.dish) not in normalized_name(text):
            intent.dish = None
        if set(intent.changes) & {"spicier", "milder"} and not re.search(r"\d\s*/\s*5", phrase):
            intent.min_spice = intent.max_spice = None
        if "faster" in intent.changes and not re.search(r"\d+\s*(?:min|minute)", phrase):
            intent.max_eta_minutes = None


def family(name: str) -> str:
    return normalized_name(name.split(" (", 1)[0])


def dish_reference(items: list[Recommendation], intent: Intent, text: str) -> Recommendation | None:
    if intent.option and intent.option <= len(items):
        return items[intent.option - 1]
    names = [*intent.references, *([intent.dish] if intent.dish else [])]
    exact = [
        item
        for item in items
        if any(
            normalized_name(name)
            in {item.dish.id.lower(), normalized_name(item.dish.name), family(item.dish.name)}
            for name in names
        )
    ]
    if names:
        return exact[0] if len(exact) == 1 else None
    if re.search(r"\b(?:cheaper|cheapest)\b", text, re.I) and items:
        price = min(item.dish.unit_price_paise for item in items)
        matches = [item for item in items if item.dish.unit_price_paise == price]
        return matches[0] if len(matches) == 1 else None
    spice = re.search(r"\b([0-5])\s*/\s*5\b", text)
    if spice:
        matches = [item for item in items if item.dish.spice_level == int(spice[1])]
        return matches[0] if len(matches) == 1 else None
    return items[0] if len(items) == 1 else None


def values(item: Recommendation) -> dict[str, int | float]:
    dish = item.dish
    return {
        "spicier": dish.spice_level,
        "milder": -dish.spice_level,
        "faster": -(dish.eta_minutes if dish.eta_minutes is not None else 100_001),
        "cheaper": -dish.unit_price_paise,
        "better_rated": dish.rating,
    }


def compare_candidates(
    old: list[Recommendation],
    pool: list[Recommendation],
    changes: list[str],
    *,
    prefer_fast: bool = False,
) -> tuple[list[Recommendation], bool]:
    if not old:
        return [], False
    axes = [axis for axis in changes if axis in values(old[0])]
    original = {item.dish.id for item in old}
    anchor = {axis: median_low([values(item)[axis] for item in old]) for axis in axes}
    ranked = []
    for item in pool:
        if "different" in changes and item.dish.id in original:
            continue
        point = values(item)
        gains = [axis for axis in axes if point[axis] > anchor[axis]]
        if axes and not gains:
            continue
        labels = {
            "spicier": "more spice",
            "milder": "less spice",
            "faster": "shorter ETA",
            "cheaper": "lower price",
            "better_rated": "higher rating",
        }
        gains_text = ", ".join(labels[axis] for axis in gains)
        caution = "Compared with the reference · " + gains_text if gains else item.reason
        if gains and len(gains) < len(axes):
            caution = "Trade-off · " + gains_text + " only"
        modest = abs(point["milder"] - anchor["milder"]) if "milder" in axes else 0
        ranked.append(
            (
                (
                    -len(gains),
                    modest,
                    -point["faster"] if prefer_fast or "faster" in axes else 0,
                    -point["cheaper"] if "cheaper" in axes else 0,
                    -point["better_rated"],
                    item.dish.id,
                ),
                item.model_copy(update={"reason": caution}),
                len(gains) == len(axes),
            )
        )
    ranked.sort(key=lambda row: row[0])
    exact = [row[1] for row in ranked if row[2]]
    return (exact or [row[1] for row in ranked])[:5], bool(exact)


def rupees(paise: int) -> str:
    return f"₹{paise / 100:,.2f}".removesuffix(".00")


def dish_facts(item: Recommendation) -> str:
    dish = item.dish
    eta = f", estimated {dish.eta_minutes} min" if dish.eta_minutes is not None else ""
    return (
        f"{dish.name} at {item.restaurant} ({rupees(dish.unit_price_paise)}, "
        f"{dish.rating:g}/5, spice {dish.spice_level}/5{eta})"
    )


def value_pick(items: list[Recommendation]) -> Recommendation:
    return min(
        items,
        key=lambda item: (
            item.dish.unit_price_paise / max(item.dish.rating, 1),
            -item.dish.rating,
            -values(item)["faster"],
            item.dish.id,
        ),
    )


def compatible_snapshot(work: "Workflow", dish: DishSummary) -> bool:
    limits = work.search_filters(1)
    cap = work.spending_cap()
    allergens = set(work.profile.get("allergens", [])).union(limits["exclude_allergens"])
    return (
        allows_diet(strongest_diet(work.profile.get("diet"), limits.get("diet")), dish)
        and (
            not allergens
            or (dish.allergens is not None and not allergens.intersection(dish.allergens))
        )
        and (cap is None or dish.unit_price_paise <= cap)
        and within_spice(dish.spice_level, limits.get("min_spice"), limits.get("max_spice"))
        and (
            limits.get("max_eta_minutes") is None
            or (dish.eta_minutes is not None and dish.eta_minutes <= limits["max_eta_minutes"])
        )
    )


def publish_context(work: "Workflow", context: SearchContext) -> None:
    work.saved.previous_catalog_context = work.saved.catalog_context
    work.saved.catalog_context = context


def contextual_search(work: "Workflow") -> SearchContext | None:
    if work.saved.previous_catalog_context and re.search(
        r"\b(?:previous (?:group|options?)|earlier (?:group|options?)|before that)\b",
        work.text,
        re.I,
    ):
        return work.saved.previous_catalog_context
    return work.saved.catalog_context


async def show_restaurants(
    work: "Workflow", intent: Intent, previous: SearchContext | None
) -> None:
    if intent.objective == "menu":
        rows = previous.restaurants if previous else []
        chosen = [
            row.restaurant
            for row in rows
            if (
                intent.restaurant
                and normalized_name(intent.restaurant)
                in {normalized_name(row.restaurant.name), row.restaurant.id.lower()}
            )
        ]
        if intent.option and intent.option <= len(rows):
            chosen = [rows[intent.option - 1].restaurant]
        if not chosen and not intent.restaurant and previous:
            chosen = [
                row.restaurant
                for row in rows
                if row.restaurant.id == previous.preferred_restaurant_id
            ]
        if not chosen and intent.restaurant:
            result = await work.tools.call(
                "search_restaurants", SearchResult, restaurant_name=intent.restaurant
            )
            chosen = result.restaurants
        if len(chosen) != 1:
            work.ask("Which restaurant's menu should I show?", retain=True)
            return
        args = work.search_filters(1)
        args = {k: v for k, v in args.items() if k not in {"budget", "strict_budget", "quantity"}}
        cap = work.spending_cap()
        if cap is not None:
            args["max_price"] = cap // 100
        menu = await work.tools.call("get_menu", MenuResult, restaurant_id=chosen[0].id, **args)
        items = [
            Recommendation(restaurant=menu.restaurant.name, dish=dish)
            for dish in menu.dishes[:5]
            if menu.restaurant.is_open and (cap is None or dish.unit_price_paise <= cap)
        ]
        await work.suggest(items)
        publish_context(
            work, SearchContext(intent=intent, limits=work.saved.constraints, dishes=items)
        )
        work.result = (
            f"Here is the compatible menu at {menu.restaurant.name}."
            if items
            else (f"I found no available menu items within your limits at {menu.restaurant.name}.")
        )
        return
    if (
        previous
        and previous.pairing_main
        and previous.dishes
        and re.search(r"\bboth\b", work.text, re.I)
    ):
        main = previous.pairing_main
        side = previous.dishes[0]
        work.result = (
            f"Yes. I found {main.dish.name} and {side.dish.name} together at {side.restaurant}."
        )
        return
    if re.search(r"\bboth\b", work.text, re.I) and len(intent.references) != 2:
        work.ask("Which two dishes should I check for a shared restaurant?", retain=True)
        return
    filters = work.search_filters(intent.quantity or 1)
    cap = work.spending_cap()
    if cap is not None:
        filters["budget"] = (cap + 1) // 100
        filters["strict_budget"] = cap % 100 == 99
    if intent.follows_context and previous and not intent.dish and previous.intent.dish:
        intent.dish = previous.intent.dish
    filters.update(
        {
            key: value
            for key, value in {
                "cuisine": intent.cuisine,
                "restaurant_name": intent.restaurant,
                "dish_name": intent.dish,
            }.items()
            if value
        }
    )
    filters["limit"] = 50
    evidence = SearchEvidence(arguments=[{"tool": "search_restaurants", **filters}])
    work.save_search(evidence)
    result = await work.tools.call("search_restaurants", SearchResult, **filters)
    evidence.candidates = [row.id for row in result.restaurants]
    if len(intent.references) == 2 and re.search(r"\bboth\b", work.text, re.I):
        pair_sets = []
        for term in intent.references:
            args = {**filters, "dish_name": term}
            evidence.arguments.append({"tool": "search_restaurants", **args})
            matching = await work.tools.call("search_restaurants", SearchResult, **args)
            pair_sets.append({row.id: row for row in matching.restaurants})
        first, second = pair_sets
        result.restaurants = [
            left.model_copy(
                update={
                    "eligible_dishes": [left.eligible_dishes[0], second[key].eligible_dishes[0]],
                    "min_price_paise": left.min_price_paise + second[key].min_price_paise,
                    "min_eta_minutes": max(left.min_eta_minutes, second[key].min_eta_minutes),
                }
            )
            for key, left in first.items()
            if key in second
            and (cap is None or left.min_price_paise + second[key].min_price_paise <= cap)
        ]
    objective = intent.criterion or "rating"
    ordered = sorted(
        result.restaurants,
        key=lambda row: (
            {"eta": row.min_eta_minutes, "price": row.min_price_paise}.get(objective, -row.rating),
            -row.rating,
            row.id,
        ),
    )
    if not ordered:
        work.result = "I found no open restaurant with an eligible menu for this request."
        return
    choices = []
    for row in ordered[:5]:
        reason = {
            "eta": f"Fastest eligible dish estimate here is {row.min_eta_minutes} min",
            "price": f"Eligible menu items from {rupees(row.min_price_paise)}",
        }.get(objective, f"Restaurant rating {row.rating:g}/5")
        choices.append(RestaurantRecommendation(restaurant=row, reason=reason))
    winner = choices[0]
    evidence.selected = [row.restaurant.id for row in choices]
    work.saved.recommendations = []
    publish_context(
        work,
        SearchContext(
            intent=intent,
            limits=work.saved.constraints,
            restaurants=choices,
            preferred_restaurant_id=winner.restaurant.id,
        ),
    )
    await work.emit(Recommendations(items=[], restaurants=choices))
    work.result = (
        f"I'd start with {winner.restaurant.name}. {winner.reason} among the matching restaurants."
    )


async def pair(work: "Workflow", intent: Intent, previous: SearchContext | None) -> None:
    name = intent.pairing_main or intent.dish
    if name and (" " + normalized_name(name) + " ") not in (" " + normalized_name(work.text) + " "):
        name = None
    if not name and (
        literal := re.search(
            r"\bwith (?:the )?([^?.!]{1,100}?)(?:\s+(?:under|within)\b|[?.!]|$)",
            work.text,
            re.I,
        )
    ):
        phrase = literal[1].strip()
        if normalized_name(phrase) not in {
            "this",
            "it",
            "this dish",
            "my meal",
            "my order",
            "my cart",
            "that dish",
        }:
            name = phrase
    old = previous.dishes if previous else []
    main = (
        previous.pairing_main
        if previous and previous.pairing_main and not name
        else dish_reference(old, intent.model_copy(update={"dish": name}), work.text)
    )
    if (
        work.cart
        and work.cart.items
        and (not name or any(family(name) in family(line.dish.name) for line in work.cart.items))
    ):
        lines = [
            line for line in work.cart.items if not name or family(name) in family(line.dish.name)
        ]
        if len(lines) == 1:
            main = Recommendation(
                restaurant=work.cart_restaurant or "the cart restaurant", dish=lines[0].dish
            )
    filters = work.search_filters(1)
    filters.pop("budget", None)
    filters.pop("strict_budget", None)
    filters["limit"] = 20
    evidence = SearchEvidence()
    work.save_search(evidence)
    cap = work.spending_cap()
    if main is None and name:
        arguments = {**filters, "queries": [name], "max_total_paise": cap, "distinct_names": False}
        evidence.arguments.append({"tool": "search_dishes", **arguments})
        matches = await work.tools.call("search_dishes", DishSearchResult, **arguments)
        evidence.candidates = [row.dish.id for row in matches.matches]
        known = [row for row in matches.matches if row.match in {"exact", "text"}]
        if known:
            row = known[0]
            main = Recommendation(restaurant=row.restaurant.name, dish=row.dish)
    if main is None:
        if name:
            work.result = (
                "I found no available match for that main under your current restrictions."
            )
        else:
            work.ask("Which main dish should I pair with?", retain=True)
        return
    if not compatible_snapshot(work, main.dish):
        work.result = "That main dish does not match your current profile and limits."
        return
    queries = [term for term in intent.search_terms if family(term) != family(main.dish.name)]
    if not queries and previous and previous.pairing_main:
        queries = previous.intent.search_terms
    if work.cart and work.cart.items:
        if work.cart.restaurant_id != main.dish.restaurant_id:
            work.result = (
                "That pairing would require another restaurant. "
                "Which dish from your cart should I pair with?"
            )
            return
        if cap is not None:
            cap -= work.cart.total_paise
            if not any(line.dish.id == main.dish.id for line in work.cart.items):
                cap -= main.dish.unit_price_paise
    elif cap is not None:
        cap -= main.dish.unit_price_paise
    if cap is not None and cap < 0:
        work.result = "There is no remaining budget for a side with that main dish."
        return
    arguments = {
        **filters,
        "queries": queries[:8],
        "restaurant_id": main.dish.restaurant_id,
        "max_total_paise": cap,
        "distinct_names": True,
    }
    evidence.arguments.append({"tool": "search_dishes", **arguments})
    result = await work.tools.call("search_dishes", DishSearchResult, **arguments)
    evidence.candidates.extend(row.dish.id for row in result.matches)
    excluded_ids = (
        {item.dish.id for item in old}
        if previous
        and previous.pairing_main
        and (re.search(r"\b(?:another|different|other)\b", work.text, re.I))
        else set()
    )
    sides = [
        Recommendation(
            restaurant=row.restaurant.name,
            dish=row.dish,
            reason="Available with the main dish from the same restaurant",
        )
        for row in result.matches
        if (not queries or row.match in {"exact", "text"})
        and family(row.dish.name) != family(main.dish.name)
        and row.dish.id not in excluded_ids
    ]
    if sides and not queries:
        try:
            ranking = await work.provider.assess(
                {
                    "pairing_main": main.dish.name,
                    "candidates": [{"id": side.dish.id, "dish": side.dish.name} for side in sides],
                },
                work.usage,
            )
        except ProviderFailure:
            work.usage.provider_failures += 1
            ranking = None
        allowed = {side.dish.id: side for side in sides}
        proposed = (
            [
                allowed[did]
                for did in dict.fromkeys(item.dish_id for item in ranking.items)
                if did in allowed
            ]
            if ranking
            else []
        )
        if not proposed:
            main_style = family(main.dish.name)
            hints = (
                DRINK_STYLES
                if re.search(r"\b(?:drink|beverage)\b", work.text, re.I)
                else next((tags for style, tags in PAIR_STYLES.items() if style in main_style), ())
            )
            proposed = [
                side for side in sides if any(hint in family(side.dish.name) for hint in hints)
            ]
        sides = proposed
    sides = sides[:5]
    evidence.selected = [item.dish.id for item in sides]
    await work.suggest(sides)
    if not sides:
        work.result = (
            f"I found no eligible side for {main.dish.name} at {main.restaurant} "
            "within the remaining budget and restrictions."
        )
        return
    publish_context(
        work,
        SearchContext(
            intent=intent, limits=work.saved.constraints, dishes=sides, pairing_main=main
        ),
    )
    work.result = (
        f"{sides[0].dish.name} is a possible side for {main.dish.name} from {main.restaurant}."
    )


async def compare_named_dishes(work: "Workflow", intent: Intent, names: tuple[str, str]) -> None:
    selected: list[Recommendation] = []
    missing: list[str] = []
    for name in names:
        query = Intent(kind=intent.kind, dish=name)
        matches = await work.discover(query, expanded=True)
        exact = next((item for item in matches if family(item.dish.name) == family(name)), None)
        if exact is None:
            missing.append(name)
        else:
            selected.append(exact)
    if missing:
        work.result = (
            "I couldn't verify an eligible exact match for "
            + " and ".join(missing)
            + " within your current limits."
        )
        return
    await work.suggest(selected)
    publish_context(
        work, SearchContext(intent=intent, limits=work.saved.constraints, dishes=selected)
    )
    work.result = (
        "Here are the eligible catalog matches: " + "; ".join(map(dish_facts, selected)) + "."
    )


def advise(
    work: "Workflow", intent: Intent, previous: SearchContext | None, items: list[Recommendation]
) -> None:
    if intent.objective == "explain":
        if previous and previous.restaurants and not items:
            venues = previous.restaurants
            matches = [
                row
                for row in venues
                if intent.restaurant
                and normalized_name(intent.restaurant) == normalized_name(row.restaurant.name)
            ]
            if intent.option and intent.option <= len(venues):
                matches = [venues[intent.option - 1]]
            if len(matches) == 1 or len(venues) == 1:
                row = matches[0] if matches else venues[0]
                work.result = f"{row.restaurant.name} matched the restaurant search. {row.reason}."
            else:
                work.ask("Which restaurant would you like me to explain?", retain=True)
            return
        target = dish_reference(items, intent, work.text)
        if target is None:
            work.ask("Which dish would you like me to explain?", retain=True)
            return
        evidence = f" {target.reason}." if target.reason else ""
        work.result = (
            f"I suggested {dish_facts(target)} based on the search at that turn.{evidence}"
        )
        return
    if not items:
        if previous and previous.restaurants and intent.advice_goal == "avoid":
            venue_criterion = intent.criterion or "rating"
            labels = {
                "rating": "lowest listed rating",
                "price": "highest starting price",
                "eta": "slowest estimated delivery",
            }
            if venue_criterion not in labels:
                work.ask(
                    "Which restaurant's dishes should I check for that restriction?", retain=True
                )
                return
            rows = [row.restaurant for row in previous.restaurants]
            candidate = min(
                rows,
                key=lambda row: (
                    {
                        "rating": row.rating,
                        "price": -row.min_price_paise,
                        "eta": -row.min_eta_minutes,
                    }[venue_criterion],
                    row.id,
                ),
            )
            work.result = (
                f"If you want to avoid the {labels[venue_criterion]} "
                "among the displayed restaurants, "
                f"skip {candidate.name}. It has a listed rating of {candidate.rating:g}/5, "
                f"eligible dishes from {rupees(candidate.min_price_paise)}, and "
                f"a fastest eligible estimate of {candidate.min_eta_minutes} minutes."
            )
            return
        work.ask("Which dishes would you like me to compare?", retain=True)
        return
    if intent.advice_goal == "avoid":
        criterion = intent.criterion
        if criterion == "allergen" and work.profile.get("allergens"):
            exclusions = set(work.profile["allergens"])
            conflict = [
                item.dish.name
                for item in items
                if item.dish.allergens is None or exclusions.intersection(item.dish.allergens)
            ]
            work.result = (
                "Avoid these based on listed or missing allergen metadata: " + ", ".join(conflict)
                if conflict
                else "The displayed allergen lists show no conflict with your saved exclusions."
            ) + " Catalog labels cannot establish all ingredients or cross-contact."
        elif criterion == "diet":
            diet = strongest_diet(work.profile.get("diet"), intent.diet)
            mismatches = [item.dish.name for item in items if not allows_diet(diet, item.dish)]
            work.result = (
                "These conflict with the requested diet: " + ", ".join(mismatches)
                if mismatches
                else "The displayed dietary labels fit the current diet preference."
            )
        elif criterion in {"spice", "price", "eta"}:
            axis = {"spice": "spicier", "price": "cheaper", "eta": "faster"}[criterion]
            candidates = [
                item for item in items if criterion != "eta" or item.dish.eta_minutes is not None
            ]
            if not candidates:
                work.result = "I don't have a delivery estimate for those options."
                return
            sign = 1 if criterion == "spice" else -1
            highest = max(candidates, key=lambda item: (sign * values(item)[axis], item.dish.id))
            label = {"spice": "highest spice", "price": "highest price", "eta": "longest estimate"}
            work.result = (
                f"If you want to avoid the {label[criterion]}, that is {dish_facts(highest)}."
            )
        else:
            work.ask(
                "Should I compare allergens, diet, spice, price, or delivery time?", retain=True
            )
        return
    items = [item for item in items if compatible_snapshot(work, item.dish)]
    if not items:
        work.result = "The displayed options do not match your current profile and limits."
        return
    cheapest = min(
        items, key=lambda item: (item.dish.unit_price_paise, -item.dish.rating, item.dish.id)
    )
    rated = min(
        items, key=lambda item: (-item.dish.rating, item.dish.unit_price_paise, item.dish.id)
    )
    if intent.criterion == "eta":
        best = min(items, key=lambda item: (-values(item)["faster"], item.dish.id))
        work.result = (
            f"For the fastest estimated delivery among these options, choose {dish_facts(best)}."
        )
    elif intent.criterion == "rating":
        work.result = f"The highest dish rating among these options is {dish_facts(rated)}."
    elif intent.criterion == "price":
        work.result = f"The lowest listed price among these options is {dish_facts(cheapest)}."
    else:
        best = value_pick(items)
        work.result = (
            f"For value among these options, I'd pick {dish_facts(best)} "
            "using price per rating point."
        )
        if cheapest.dish.id != best.dish.id:
            work.result += f" Cheapest is {dish_facts(cheapest)}."
        if rated.dish.id not in {best.dish.id, cheapest.dish.id}:
            work.result += f" Highest rated is {dish_facts(rated)}."
