"""Request bodies."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


class DecisionIn(BaseModel):
    action: Literal["approve", "reject", "edit", "defer"]
    note: str = Field(default="", max_length=1000)
    proposed_value: str | None = Field(default=None, max_length=2000)


class CommitmentIn(BaseModel):
    description: str = Field(min_length=3, max_length=500)
    customer_id: str
    opportunity_id: str | None = None
    owner_name: str = Field(min_length=2, max_length=200)
    owner_side: str
    importance: str
    due_date: date
    status: str = "New"


class CommitmentPatch(BaseModel):
    description: str | None = Field(default=None, max_length=500)
    owner_name: str | None = None
    owner_side: str | None = None
    importance: str | None = None
    due_date: date | None = None
    status: str | None = None
    note: str | None = Field(default=None, max_length=1000)


class SyntheticTimelineAdvanceIn(BaseModel):
    days: int = Field(default=0, ge=0, le=366)
    weeks: int = Field(default=0, ge=0, le=52)


class SyntheticTodayDecisionIn(BaseModel):
    decision: Literal["accept", "action", "reject", "edit", "defer", "complete"]
    reason: str = Field(default="", max_length=1000)
    edited_text: str = Field(default="", max_length=2000)
    defer_days: int = Field(default=7, ge=1, le=90)
    decided_by: str = Field(default="synthetic-reviewer", max_length=200)


class SyntheticMatchDecisionIn(BaseModel):
    excel_ref: str = Field(min_length=1, max_length=120)
    hubspot_ref: str = Field(min_length=1, max_length=120)
    decided_by: str = Field(default="synthetic-reviewer", max_length=200)


class SettingsPatch(BaseModel):
    poll_interval_minutes: int | None = Field(default=None, ge=5, le=1440)
    model: str | None = Field(default=None, max_length=128)
    hubspot_token: str | None = Field(default=None, max_length=220)
