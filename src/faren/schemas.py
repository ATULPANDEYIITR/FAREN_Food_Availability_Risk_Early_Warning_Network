"""Validated API request models."""

from __future__ import annotations

from datetime import date, datetime, timezone

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class ObservationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    region: str = Field(min_length=2, max_length=80)
    market: str = Field(min_length=2, max_length=120)
    commodity: str = Field(min_length=2, max_length=80)
    observed_at: datetime = Field(default_factory=_utc_now)
    stock_days: float = Field(ge=0, le=365, allow_inf_nan=False)
    price_change_pct: float = Field(ge=-100, le=1000, allow_inf_nan=False)
    lead_time_days: float = Field(ge=0, le=365, allow_inf_nan=False)
    supply_coverage_pct: float = Field(ge=0, le=100, allow_inf_nan=False)
    demand_pressure_pct: float = Field(ge=-100, le=500, allow_inf_nan=False)
    source_name: str = Field(default="Operator submitted", min_length=2, max_length=120)

    @field_validator("region", "market", "commodity", "source_name")
    @classmethod
    def reject_blank_values(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("This field cannot be blank")
        return value

    @field_validator("observed_at")
    @classmethod
    def normalise_datetime(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)



class ScenarioAdjustments(BaseModel):
    """Bounded absolute changes applied to a baseline observation."""

    model_config = ConfigDict(extra="forbid")

    stock_days_delta: float = Field(default=0, ge=-365, le=365, allow_inf_nan=False)
    price_change_delta_pct: float = Field(default=0, ge=-1000, le=1000, allow_inf_nan=False)
    lead_time_delta_days: float = Field(default=0, ge=-365, le=365, allow_inf_nan=False)
    supply_coverage_delta_pct: float = Field(default=0, ge=-100, le=100, allow_inf_nan=False)
    demand_pressure_delta_pct: float = Field(default=0, ge=-500, le=500, allow_inf_nan=False)


class ScenarioAssessmentRequest(BaseModel):
    """A non-persistent what-if assessment from an operator-supplied baseline."""

    model_config = ConfigDict(extra="forbid")

    baseline: ObservationCreate
    adjustments: ScenarioAdjustments = Field(default_factory=ScenarioAdjustments)


from typing import Literal
import re
from pydantic import field_validator


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=3, max_length=50, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=1, max_length=128)


class UserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=3, max_length=50, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=12, max_length=128)
    role: Literal["admin", "operator", "viewer"] = "viewer"

    @field_validator("password")
    @classmethod
    def reject_weak_placeholder_passwords(cls, value: str) -> str:
        return _validate_new_password(value)


class UserStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    active: bool


def _validate_new_password(value: str) -> str:
    if value.strip() != value:
        raise ValueError("Password cannot begin or end with whitespace")
    if value.casefold() in {
        "password12345", "password123456", "passwordpassword",
        "changeme12345", "admin12345678", "123456789012", "1234567890123456",
    }:
        raise ValueError("Choose a unique password")
    return value


class PasswordChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)

    @field_validator("new_password")
    @classmethod
    def validate_new_password(cls, value: str) -> str:
        return _validate_new_password(value)


class PasswordReset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    new_password: str = Field(min_length=12, max_length=128)

    @field_validator("new_password")
    @classmethod
    def validate_new_password(cls, value: str) -> str:
        return _validate_new_password(value)


class InvestigationCaseCreate(BaseModel):
    """A validated food availability investigation case."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=4, max_length=160)
    description: str = Field(min_length=10, max_length=6000)
    region: str = Field(min_length=2, max_length=80)
    market: str = Field(min_length=2, max_length=120)
    commodity: str = Field(min_length=2, max_length=80)
    severity: Literal["low", "moderate", "high", "critical"] = "moderate"
    due_date: date | None = None
    linked_observation_id: int | None = Field(default=None, ge=1)
    assigned_to: str | None = Field(default=None, min_length=3, max_length=50)

    @field_validator("title", "description", "region", "market", "commodity")
    @classmethod
    def reject_blank_case_values(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("This field cannot be blank")
        return value

    @field_validator("assigned_to")
    @classmethod
    def normalise_assignee(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not value.strip():
            return None
        if not re.fullmatch(r"[A-Za-z0-9_.-]{3,50}", value):
            raise ValueError("Assignee must be a valid FAREN username")
        return value


class InvestigationCaseUpdate(BaseModel):
    """Optimistic-lock update for an existing case."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    version: int = Field(ge=1)
    title: str | None = Field(default=None, min_length=4, max_length=160)
    description: str | None = Field(default=None, min_length=10, max_length=6000)
    region: str | None = Field(default=None, min_length=2, max_length=80)
    market: str | None = Field(default=None, min_length=2, max_length=120)
    commodity: str | None = Field(default=None, min_length=2, max_length=80)
    severity: Literal["low", "moderate", "high", "critical"] | None = None
    status: Literal["open", "investigating", "monitoring", "resolved", "closed"] | None = None
    due_date: date | None = None
    linked_observation_id: int | None = Field(default=None, ge=1)
    assigned_to: str | None = Field(default=None, min_length=3, max_length=50)

    @field_validator("title", "description", "region", "market", "commodity")
    @classmethod
    def reject_blank_case_values(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("This field cannot be blank")
        return value

    @field_validator("assigned_to")
    @classmethod
    def normalise_assignee(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not value.strip():
            return None
        if not re.fullmatch(r"[A-Za-z0-9_.-]{3,50}", value):
            raise ValueError("Assignee must be a valid FAREN username")
        return value


class InvestigationCaseNoteCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    body: str = Field(min_length=1, max_length=4000)

    @field_validator("body")
    @classmethod
    def reject_blank_note(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("A case note cannot be blank")
        return value
