"""B2B procurement and buyer verification Pydantic schemas (API_SPECIFICATION.md §3, §8)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class VerificationDocIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    media_asset_id: uuid.UUID
    doc_type: Literal["gst_certificate", "fssai_licence", "apmc_licence", "shop_establishment", "other"]


class VerificationSubmitIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    documents: list[VerificationDocIn] = Field(min_length=1)


class VerificationDecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approved", "rejected", "needs_info"]
    notes: str | None = Field(default=None, max_length=1000)


class VerificationRequestOut(BaseModel):
    id: uuid.UUID
    buyer_profile_id: uuid.UUID
    business_name: str
    submitted_at: datetime
    status: str
    reviewer_notes: str | None
    reviewed_at: datetime | None
    documents: list[dict[str, Any]]


class AvailabilityCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_from: date
    expected_to: date
    quantity_estimate: Decimal = Field(gt=0)
    quantity_unit_id: int
    grade: str | None = Field(default=None, max_length=60)
    quality_notes: str | None = Field(default=None, max_length=1000)
    expected_price_per_unit: Decimal | None = Field(default=None, gt=0)
    price_unit_id: int | None = None
    location_level: Literal["district", "taluka", "village"] = "district"
    show_farmer_name: bool = False
    show_photos: bool = False
    show_progress: bool = True
    season_label: str | None = Field(default=None, max_length=40)
    publish: bool = False


class AvailabilityPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_from: date | None = None
    expected_to: date | None = None
    quantity_estimate: Decimal | None = Field(default=None, gt=0)
    expected_price_per_unit: Decimal | None = Field(default=None, gt=0)
    grade: str | None = Field(default=None, max_length=60)
    quality_notes: str | None = Field(default=None, max_length=1000)
    location_level: Literal["district", "taluka", "village"] | None = None
    show_farmer_name: bool | None = None
    status: Literal["published", "paused", "closed"] | None = None


class AvailabilityOut(BaseModel):
    id: uuid.UUID
    crop_cycle_id: uuid.UUID
    season_label: str | None
    farmer_id: uuid.UUID | None
    farmer_name: str | None
    crop_id: int
    crop_name: str
    variety_text: str | None
    expected_from: date
    expected_to: date
    quantity_estimate: Decimal
    quantity_unit_id: int
    unit_code: str
    grade: str | None
    quality_notes: str | None
    expected_price_per_unit: Decimal | None
    price_unit_id: int | None
    location_level: str
    location_label: str
    status: str
    published_at: datetime | None
    last_confirmed_at: datetime | None


class RequirementCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    crop_id: int
    variety_id: int | None = None
    variety_text: str | None = Field(default=None, max_length=120)
    any_variety: bool = True
    quantity: Decimal = Field(gt=0)
    unit_id: int
    min_lot_quantity: Decimal | None = Field(default=None, gt=0)
    grade_requirement: str | None = Field(default=None, max_length=60)
    price_min: Decimal | None = Field(default=None, gt=0)
    price_max: Decimal | None = Field(default=None, gt=0)
    price_unit_id: int | None = None
    period_start: date
    period_end: date
    delivery_location_text: str | None = Field(default=None, max_length=200)
    delivery_district_id: int | None = None
    logistics: Literal["buyer_pickup", "farmer_delivery", "either"] = "either"
    special_requirements: str | None = Field(default=None, max_length=1000)
    open_immediately: bool = True


class RequirementPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quantity: Decimal | None = Field(default=None, gt=0)
    price_min: Decimal | None = Field(default=None, gt=0)
    price_max: Decimal | None = Field(default=None, gt=0)
    period_start: date | None = None
    period_end: date | None = None
    status: Literal["draft", "open", "paused", "closed"] | None = None


class RequirementOut(BaseModel):
    id: uuid.UUID
    buyer_profile_id: uuid.UUID
    business_name: str
    crop_id: int
    crop_name: str
    quantity: Decimal
    unit_id: int
    unit_code: str
    grade_requirement: str | None
    price_min: Decimal | None
    price_max: Decimal | None
    period_start: date
    period_end: date
    delivery_district_id: int | None
    logistics: str
    status: str
    created_at: datetime


class MatchOut(BaseModel):
    id: uuid.UUID
    requirement_id: uuid.UUID
    availability_id: uuid.UUID
    crop_name: str
    overall_score: Decimal
    hard_fail: bool
    factors: list[dict[str, Any]]
    status: str
    availability: AvailabilityOut | None = None
    requirement: RequirementOut | None = None


class EnquiryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requirement_id: uuid.UUID | None = None
    availability_id: uuid.UUID | None = None
    match_id: uuid.UUID | None = None
    subject: str = Field(min_length=2, max_length=200)
    message: str = Field(min_length=1, max_length=2000)


class EnquiryMessageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: str = Field(min_length=1, max_length=2000)


class EnquiryOut(BaseModel):
    id: uuid.UUID
    requirement_id: uuid.UUID | None
    availability_id: uuid.UUID | None
    buyer_profile_id: uuid.UUID
    farmer_id: uuid.UUID
    subject: str
    status: str
    messages: list[dict[str, Any]]
    created_at: datetime


class OfferCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enquiry_id: uuid.UUID | None = None
    match_id: uuid.UUID | None = None
    requirement_id: uuid.UUID | None = None
    availability_id: uuid.UUID | None = None
    farmer_id: uuid.UUID | None = None
    buyer_profile_id: uuid.UUID | None = None
    crop_id: int
    crop_cycle_id: uuid.UUID | None = None
    quantity: Decimal = Field(gt=0)
    unit_id: int
    price_per_unit: Decimal = Field(gt=0)
    price_unit_id: int
    delivery_from: date
    delivery_to: date
    delivery_terms: str | None = Field(default=None, max_length=500)
    quality_terms: str | None = Field(default=None, max_length=500)
    message: str | None = Field(default=None, max_length=1000)


class CounterOfferIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quantity: Decimal = Field(gt=0)
    unit_id: int
    price_per_unit: Decimal = Field(gt=0)
    price_unit_id: int
    delivery_from: date
    delivery_to: date
    delivery_terms: str | None = Field(default=None, max_length=500)
    quality_terms: str | None = Field(default=None, max_length=500)
    message: str | None = Field(default=None, max_length=1000)


class OfferOut(BaseModel):
    id: uuid.UUID
    buyer_profile_id: uuid.UUID
    buyer_name: str
    farmer_id: uuid.UUID
    farmer_name: str
    crop_id: int
    crop_name: str
    crop_cycle_id: uuid.UUID | None
    initiated_by: str
    quantity: Decimal
    unit_id: int
    unit_code: str
    price_per_unit: Decimal
    price_unit_id: int
    price_unit_code: str
    delivery_from: date
    delivery_to: date
    delivery_terms: str | None
    quality_terms: str | None
    message: str | None
    status: str
    current_round: int
    awaiting_party: str | None
    mandi_reference: dict[str, Any]
    counter_offers: list[dict[str, Any]]
    order_id: uuid.UUID | None = None
    created_at: datetime


class AllocateLotIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lot_id: uuid.UUID
    quantity: Decimal = Field(gt=0)


class OrderStatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["ready_for_pickup", "in_transit", "delivered", "completed", "cancelled", "disputed"]
    received_quantity: Decimal | None = Field(default=None, ge=0, decimal_places=3)
    reason: str | None = Field(default=None, max_length=500)


class OrderChangeRequestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    change_type: Literal["reduce_quantity", "extend_delivery_window", "cancel_remaining"]
    new_quantity: Decimal | None = Field(default=None, gt=0)
    new_delivery_to: date | None = None
    reason: str = Field(min_length=3, max_length=500)


class OrderOut(BaseModel):
    id: uuid.UUID
    order_number: str
    offer_id: uuid.UUID
    buyer_profile_id: uuid.UUID
    buyer_name: str
    farmer_id: uuid.UUID
    farmer_name: str
    crop_id: int
    crop_name: str
    crop_cycle_id: uuid.UUID | None
    agreed_quantity: Decimal
    unit_id: int
    unit_code: str
    agreed_price_per_unit: Decimal
    agreed_total: Decimal
    grade_requirement: str | None
    delivery_from: date
    delivery_to: date
    delivery_terms: str | None
    status: str
    cancel_reason: str | None = None
    allocated_quantity: Decimal
    dispatched_quantity: Decimal
    received_quantity: Decimal | None
    shortfall_quantity: Decimal | None
    allocations: list[dict[str, Any]]
    events: list[dict[str, Any]]
    change_requests: list[dict[str, Any]]
    created_at: datetime


class BuyerDashboardOut(BaseModel):
    verification_status: str
    open_requirements_count: int
    matches_count: int
    pending_offers_count: int
    active_orders_count: int
    recent_matches: list[MatchOut]
    recent_orders: list[OrderOut]
