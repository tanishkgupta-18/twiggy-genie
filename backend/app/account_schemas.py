"""HTTP request and response models for accounts and evaluator enrolment."""

from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr, field_validator

from app.catalog_types import MAX_BUDGET_RUPEES, Diet, canonical_allergens, canonical_city

Budget = Annotated[int, Field(strict=True, ge=0, le=MAX_BUDGET_RUPEES)]
AllergenTerm = Annotated[str, Field(min_length=1, max_length=40)]
AllergenList = Annotated[list[AllergenTerm], Field(max_length=16)]


class RequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, allow_inf_nan=False)


class Credentials(RequestModel):
    email: EmailStr
    password: SecretStr = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        value = value.casefold()
        if len(value) > 254:
            raise ValueError("Email address is too long")
        return value


class Registration(Credentials):
    password: SecretStr = Field(min_length=12, max_length=128)


class TokenResponse(BaseModel):
    token: str


class MeResponse(BaseModel):
    id: UUID
    email: str


class ProfilePatch(RequestModel):
    address: str | None = Field(default=None, max_length=500)
    city: str | None = Field(default=None, max_length=32)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    diet: Diet | None = None
    allergens: AllergenList = Field(default_factory=list)
    budget: Budget | None = None

    @field_validator("city")
    @classmethod
    def normalize_city(cls, value: str | None) -> str | None:
        return canonical_city(value) if value is not None else None

    @field_validator("allergens")
    @classmethod
    def normalize_allergens(cls, values: list[str]) -> list[str]:
        return canonical_allergens(values)


class ProfileResponse(BaseModel):
    address: str | None
    city: str | None
    lat: float | None
    lng: float | None
    diet: Diet | None
    allergens: list[str]
    budget: int | None
    revision: int


class EvalProfile(RequestModel):
    diet: Diet
    allergens: AllergenList
    city: str = Field(max_length=32)
    budget: Budget

    @field_validator("city")
    @classmethod
    def normalize_city(cls, value: str) -> str:
        return canonical_city(value)

    @field_validator("allergens")
    @classmethod
    def normalize_allergens(cls, values: list[str]) -> list[str]:
        return canonical_allergens(values)
