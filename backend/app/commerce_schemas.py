"""Shared catalog and cart contracts for REST and future commerce clients."""

from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.account_schemas import AllergenList, RequestModel
from app.catalog_types import MAX_BUDGET_RUPEES, Diet, VegType, canonical_allergens, canonical_city

DishId = Annotated[str, Field(pattern=r"^D[0-9]{4}$")]
Quantity = Annotated[int, Field(strict=True, ge=1, le=99)]
Spice = Annotated[int, Field(ge=0, le=5)]
Minutes = Annotated[int, Field(gt=0, le=100_000)]
Rupees = Annotated[int, Field(ge=0, le=MAX_BUDGET_RUPEES)]
ClockMode = Literal["live", "simulation"]


class MenuFilters(RequestModel):
    query: str | None = Field(default=None, min_length=1, max_length=120)
    dish_name: str | None = Field(default=None, min_length=1, max_length=120)
    diet: Diet | None = None
    exclude_allergens: AllergenList = Field(default_factory=list)
    max_price: Rupees | None = None
    min_spice: Spice | None = None
    max_spice: Spice | None = None
    max_eta_minutes: Minutes | None = None
    limit: int = Field(default=10, ge=1, le=50)
    cursor: str | None = Field(default=None, pattern=r"^[0-9]{1,6}$")

    @field_validator("query", "dish_name", mode="before")
    @classmethod
    def strip_text(cls, value: object) -> object:
        return " ".join(value.split()) if isinstance(value, str) else value

    @field_validator("exclude_allergens")
    @classmethod
    def normalize_allergens(cls, values: list[str]) -> list[str]:
        return canonical_allergens(values)

    @model_validator(mode="after")
    def validate_spice(self) -> Self:
        if self.min_spice is not None and self.max_spice is not None:
            if self.min_spice > self.max_spice:
                raise ValueError("Minimum spice exceeds maximum")
        return self


class SearchFilters(MenuFilters):
    city: str | None = Field(default=None, max_length=32)
    cuisine: str | None = Field(default=None, min_length=1, max_length=100)
    restaurant_name: str | None = Field(default=None, min_length=1, max_length=120)
    budget: Rupees | None = None
    strict_budget: bool = False
    min_rating: float | None = Field(default=None, ge=0, le=5)
    quantity: int = Field(default=1, ge=1, le=99)
    open_only: bool = True

    @field_validator("city")
    @classmethod
    def normalize_city(cls, value: str | None) -> str | None:
        return canonical_city(value) if value is not None else None

    @field_validator("cuisine", "restaurant_name", mode="before")
    @classmethod
    def strip_search_text(cls, value: object) -> object:
        return MenuFilters.strip_text(value)

    @model_validator(mode="after")
    def validate_strict_budget(self) -> Self:
        if self.strict_budget and self.budget is None:
            raise ValueError("A strict budget requires a budget amount")
        return self


class DishSummary(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: VegType
    jain_friendly: bool
    spice_level: int
    allergens: list[str] | None
    unit_price_paise: int
    prep_minutes: int
    rating: float
    eta_minutes: int | None
    eta_is_estimated: bool


class RestaurantSummary(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    price_band: int
    is_open: bool
    open_hours: str


Cuisine = Literal[
    "Biryani",
    "Chinese",
    "Desserts",
    "Healthy",
    "North Indian",
    "Seafood",
    "South Indian",
    "Street Food",
]
DishSearchTerm = Annotated[str, Field(min_length=1, max_length=80)]
SearchRanking = Literal["relevance", "price", "rating", "eta"]


class DishSearchFilters(SearchFilters):
    queries: list[DishSearchTerm] = Field(default_factory=list, max_length=8)
    cuisines: list[Cuisine] = Field(default_factory=list, max_length=6)
    restaurant_id: str | None = Field(default=None, pattern=r"^R[0-9]{3}$")
    max_total_paise: int | None = Field(default=None, ge=0, le=MAX_BUDGET_RUPEES * 100)
    ranking: SearchRanking = "relevance"
    distinct_names: bool = False
    limit: int = Field(default=12, ge=1, le=20)


class DishMatch(BaseModel):
    dish: DishSummary
    restaurant: RestaurantSummary
    match: Literal["exact", "text", "fuzzy", "cuisine", "browse"]


class DishSearchResult(BaseModel):
    matches: list[DishMatch]
    next_cursor: str | None
    service_clock: ClockMode


class RestaurantMatch(RestaurantSummary):
    eligible_dishes: list[DishSummary]
    matched_dish_count: int
    min_price_paise: int
    min_eta_minutes: int


class SearchResult(BaseModel):
    restaurants: list[RestaurantMatch]
    next_cursor: str | None
    service_clock: ClockMode


class MenuResult(BaseModel):
    restaurant: RestaurantSummary
    dishes: list[DishSummary]
    next_cursor: str | None
    service_clock: ClockMode


class VersionCheck(RequestModel):
    expected_version: int | None = Field(default=None, strict=True, ge=0, le=2**63 - 1)


class AddItem(VersionCheck):
    dish_id: DishId
    quantity: Quantity = 1


class SetQuantity(VersionCheck):
    quantity: Quantity


class ReplaceItem(VersionCheck):
    old_dish_id: DishId
    new_dish_id: DishId
    quantity: Quantity


class QuantityTarget(RequestModel):
    dish_id: DishId
    quantity: Quantity


class ConstraintPatch(VersionCheck):
    max_total_paise: int | None = Field(default=None, strict=True, ge=0, le=MAX_BUDGET_RUPEES * 100)
    diet: Diet | None = None
    exclude_allergens: AllergenList = Field(default_factory=list)
    max_eta_minutes: Annotated[Minutes, Field(strict=True)] | None = None
    min_spice: Annotated[Spice, Field(strict=True)] | None = None
    max_spice: Annotated[Spice, Field(strict=True)] | None = None
    quantity_targets: list[QuantityTarget] = Field(default_factory=list, max_length=100)

    @field_validator("exclude_allergens")
    @classmethod
    def normalize_allergens(cls, values: list[str]) -> list[str]:
        return canonical_allergens(values)

    @model_validator(mode="after")
    def validate_patch(self) -> Self:
        changes = self.model_dump(exclude_unset=True, exclude={"expected_version"})
        if not any(value is not None and value != [] for value in changes.values()):
            raise ValueError("Supply at least one cart constraint")
        ids = [target.dish_id for target in self.quantity_targets]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate quantity targets")
        return self


class RestaurantReplacement(AddItem):
    limits: ConstraintPatch | None = None

    @model_validator(mode="after")
    def validate_replacement_limits(self) -> Self:
        if self.limits and (
            self.limits.quantity_targets or self.limits.expected_version is not None
        ):
            raise ValueError("Replacement limits apply to the order, not individual items")
        return self


class CartConstraints(BaseModel):
    max_total_paise: int | None
    effective_max_total_paise: int | None
    approved_budget_paise: int | None
    diet: Diet | None
    exclude_allergens: list[str]
    max_eta_minutes: int | None
    min_spice: int | None
    max_spice: int | None
    quantity_targets: list[QuantityTarget]


class CommerceIssue(BaseModel):
    code: str
    message: str
    details: dict[str, str | int | None] = Field(default_factory=dict)


class CommerceErrorDetail(CommerceIssue):
    request_id: str


class CommerceErrorResponse(BaseModel):
    error: CommerceErrorDetail


class CartLine(BaseModel):
    dish: DishSummary
    quantity: int
    line_total_paise: int


class CartSummary(BaseModel):
    id: UUID
    version: int
    restaurant_id: str | None
    items: list[CartLine]
    total_paise: int
    currency: Literal["INR"] = "INR"
    eta_minutes: int | None
    eta_is_estimated: bool
    service_clock: ClockMode
    constraints: CartConstraints
    warnings: list[CommerceIssue]


class ActiveCart(BaseModel):
    cart: CartSummary | None


class CartView(ActiveCart):
    restaurant: RestaurantSummary | None = None
