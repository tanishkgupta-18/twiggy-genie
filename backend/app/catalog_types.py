"""Catalog and profile values shared by the importer, database and API."""

from enum import StrEnum


class Diet(StrEnum):
    VEG = "veg"
    JAIN = "jain"
    EGGETARIAN = "eggetarian"
    NONVEG = "nonveg"


class VegType(StrEnum):
    VEG = "veg"
    EGG = "egg"
    NONVEG = "nonveg"


CITIES = ("Bengaluru", "Chennai", "Delhi", "Hyderabad", "Mumbai", "Pune")
ALLERGENS = ("dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut")
MAX_BUDGET_RUPEES = 1_000_000
_CITY_NAMES = {city.casefold(): city for city in CITIES}
_ALLERGEN_ALIASES = {
    "peanuts": "peanut",
    "tree nuts": "tree_nut",
    "tree nut": "tree_nut",
    "tree_nuts": "tree_nut",
    "milk": "dairy",
    "eggs": "egg",
    "soya": "soy",
}


def canonical_city(value: str) -> str:
    city = _CITY_NAMES.get(value.strip().casefold())
    if city is None:
        raise ValueError("Unsupported catalog city")
    return city


def canonical_allergens(values: list[str]) -> list[str]:
    labels: list[str] = []
    for value in values:
        term = value.strip().casefold()
        label = _ALLERGEN_ALIASES.get(term, term)
        if label not in ALLERGENS:
            raise ValueError("Unknown or ambiguous allergen label")
        if label not in labels:
            labels.append(label)
    return labels
