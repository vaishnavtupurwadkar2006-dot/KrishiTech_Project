"""B2B procurement, matching, negotiation, order allocation, and buyer verification service."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError, forbidden, not_found
from app.modules.crops.models import CropCycle, ProduceLot
from app.modules.farms.models import Farm
from app.modules.identity.deps import AuthContext, ensure_owner
from app.modules.identity.models import BuyerProfile, BuyerVerificationDocument, BuyerVerificationRequest
from app.modules.media.models import MediaAsset
from app.modules.notifications.service import notify
from app.modules.platform.audit import RequestMeta, record
from app.modules.procurement.models import (
    BuyerRequirement,
    CounterOffer,
    CropAvailability,
    Enquiry,
    EnquiryMessage,
    LotAllocation,
    Match,
    Offer,
    OrderChangeRequest,
    OrderStatusEvent,
    ProcurementOrder,
)
from app.modules.procurement.schemas import (
    AvailabilityCreate,
    AvailabilityPatch,
    CounterOfferIn,
    EnquiryCreate,
    OfferCreate,
    OrderChangeRequestIn,
    OrderStatusIn,
    RequirementCreate,
    RequirementPatch,
    VerificationDecisionIn,
    VerificationSubmitIn,
)
from app.modules.reference.models import Crop, District, Unit


def _confirmed_trade_unit(db: Session, unit_id: int) -> Unit:
    u = db.get(Unit, unit_id)
    if u is None or not u.confirmed or u.to_base is None or u.kind not in ("mass", "count"):
        raise AppError(422, "invalid_unit", "Choose a confirmed mass or count unit.")
    return u


def _order_total(db: Session, quantity: Decimal, unit_id: int, price: Decimal, price_unit_id: int) -> Decimal:
    quantity_unit = _confirmed_trade_unit(db, unit_id)
    price_unit = _confirmed_trade_unit(db, price_unit_id)
    if quantity_unit.kind != price_unit.kind:
        raise AppError(422, "incompatible_price_unit", "Price and quantity must use the same kind of unit.")
    assert quantity_unit.to_base and price_unit.to_base
    return (quantity * quantity_unit.to_base / price_unit.to_base * price).quantize(Decimal("0.01"))


# ---------------------------------------------------------------- Buyer Verification
def submit_verification(
    db: Session, ctx: AuthContext, data: VerificationSubmitIn, meta: RequestMeta
) -> BuyerVerificationRequest:
    bp = ctx.user.buyer_profile
    if bp is None:
        raise forbidden()
    media_ids = [d.media_asset_id for d in data.documents]
    rows = list(db.scalars(select(MediaAsset).where(MediaAsset.id.in_(media_ids))))
    found = {m.id: m for m in rows if m.deleted_at is None and m.owner_user_id == ctx.user.id}
    if len(found) != len(set(media_ids)):
        raise AppError(422, "invalid_media", "One or more verification documents could not be found.")

    req = BuyerVerificationRequest(buyer_profile_id=bp.id, status="pending")
    db.add(req)
    db.flush()
    for doc in data.documents:
        db.add(
            BuyerVerificationDocument(
                request_id=req.id, media_asset_id=doc.media_asset_id, doc_type=doc.doc_type
            )
        )
    bp.verification_status = "pending"
    record(
        db,
        "buyer_verification.submit",
        actor_id=ctx.user.id,
        entity_type="buyer_verification_request",
        entity_id=req.id,
        meta=meta,
    )
    db.commit()
    return req


def decide_verification(
    db: Session,
    ctx: AuthContext,
    req_id: uuid.UUID,
    data: VerificationDecisionIn,
    meta: RequestMeta,
) -> BuyerVerificationRequest:
    req = db.get(BuyerVerificationRequest, req_id)
    if req is None:
        raise not_found("Verification request not found.")
    if req.status != "pending":
        raise AppError(409, "already_decided", "This verification request has already been reviewed.")
    bp = db.get(BuyerProfile, req.buyer_profile_id)
    assert bp is not None
    now = datetime.now(UTC)
    req.status = data.decision
    req.reviewer_id = ctx.user.id
    req.reviewed_at = now
    req.reviewer_notes = data.notes

    if data.decision == "approved":
        bp.verification_status = "verified"
        bp.verified_at = now
        bp.verified_by = ctx.user.id
        msg = "Your business is verified. You can now publish open requirements and contact farmers."
    elif data.decision == "rejected":
        bp.verification_status = "rejected"
        msg = f"Your verification was not approved. {data.notes or ''}".strip()
    else:
        bp.verification_status = "pending"
        msg = f"More information is needed for your verification: {data.notes or ''}".strip()

    notify(
        db,
        user_id=bp.user_id,
        type="verification_result",
        title="Buyer verification update",
        body=msg,
        entity_type="buyer_verification_request",
        entity_id=req.id,
    )
    record(
        db,
        "buyer_verification.decide",
        actor_id=ctx.user.id,
        entity_type="buyer_verification_request",
        entity_id=req.id,
        changes={"decision": data.decision},
        meta=meta,
    )
    db.commit()
    return req


# ---------------------------------------------------------------- Crop Availability
def create_availability(
    db: Session, ctx: AuthContext, cycle_id: uuid.UUID, data: AvailabilityCreate, meta: RequestMeta
) -> CropAvailability:
    cycle = db.get(CropCycle, cycle_id)
    if cycle is None or cycle.archived_at is not None:
        raise not_found("Crop cycle not found.")
    ensure_owner(cycle.farmer_id, ctx, admin_can_read=False)
    if data.expected_to < data.expected_from:
        raise AppError(422, "invalid_window", "Expected end date must be on or after start date.")
    _confirmed_trade_unit(db, data.quantity_unit_id)
    if data.price_unit_id is not None:
        _confirmed_trade_unit(db, data.price_unit_id)

    existing_open = db.scalar(
        select(CropAvailability).where(
            CropAvailability.crop_cycle_id == cycle.id,
            CropAvailability.status.in_(("draft", "published", "paused")),
        )
    )
    if existing_open is not None:
        raise AppError(409, "availability_exists", "This crop cycle already has an open availability.")

    now = datetime.now(UTC)
    avail = CropAvailability(
        crop_cycle_id=cycle.id,
        season_label=data.season_label
        or (cycle.current_season_label if cycle.lifecycle_type == "perennial" else None),
        farmer_id=ctx.user.id,
        crop_id=cycle.crop_id,
        variety_id=cycle.variety_id,
        variety_text=cycle.variety_text,
        expected_from=data.expected_from,
        expected_to=data.expected_to,
        quantity_estimate=data.quantity_estimate,
        quantity_unit_id=data.quantity_unit_id,
        grade=data.grade,
        quality_notes=data.quality_notes,
        expected_price_per_unit=data.expected_price_per_unit,
        price_unit_id=data.price_unit_id,
        location_level=data.location_level,
        show_farmer_name=data.show_farmer_name,
        show_photos=data.show_photos,
        show_progress=data.show_progress,
        status="published" if data.publish else "draft",
        published_at=now if data.publish else None,
        last_confirmed_at=now if data.publish else None,
    )
    db.add(avail)
    db.flush()
    if avail.status == "published":
        _match_availability_with_open_requirements(db, avail)
    record(
        db,
        "availability.create",
        actor_id=ctx.user.id,
        entity_type="crop_availability",
        entity_id=avail.id,
        meta=meta,
    )
    db.commit()
    return avail


def patch_availability(
    db: Session, ctx: AuthContext, avail_id: uuid.UUID, data: AvailabilityPatch, meta: RequestMeta
) -> CropAvailability:
    avail = db.get(CropAvailability, avail_id)
    if avail is None:
        raise not_found("Availability not found.")
    ensure_owner(avail.farmer_id, ctx, admin_can_read=False)
    if (data.expected_to or avail.expected_to) < (data.expected_from or avail.expected_from):
        raise AppError(422, "invalid_harvest_window", "Harvest end date must be on or after the start date.")
    for field in (
        "expected_from",
        "expected_to",
        "quantity_estimate",
        "expected_price_per_unit",
        "grade",
        "quality_notes",
        "location_level",
        "show_farmer_name",
    ):
        val = getattr(data, field)
        if val is not None:
            setattr(avail, field, val)
    if data.status is not None:
        avail.status = data.status
        if data.status == "published":
            now = datetime.now(UTC)
            avail.published_at = avail.published_at or now
            avail.last_confirmed_at = now
    if avail.status == "published" and (
        data.status == "published"
        or data.expected_from is not None
        or data.expected_to is not None
        or data.quantity_estimate is not None
    ):
        avail.last_confirmed_at = datetime.now(UTC)
        _match_availability_with_open_requirements(db, avail)
    record(
        db,
        "availability.update",
        actor_id=ctx.user.id,
        entity_type="crop_availability",
        entity_id=avail.id,
        meta=meta,
    )
    db.commit()
    return avail


def confirm_availability(
    db: Session, ctx: AuthContext, avail_id: uuid.UUID, meta: RequestMeta
) -> CropAvailability:
    avail = db.get(CropAvailability, avail_id)
    if avail is None:
        raise not_found("Availability not found.")
    ensure_owner(avail.farmer_id, ctx, admin_can_read=False)
    avail.last_confirmed_at = datetime.now(UTC)
    if avail.status == "paused":
        avail.status = "published"
    db.commit()
    return avail


# ---------------------------------------------------------------- Buyer Requirements
def create_requirement(
    db: Session, ctx: AuthContext, data: RequirementCreate, meta: RequestMeta
) -> BuyerRequirement:
    bp = ctx.user.buyer_profile
    if bp is None:
        raise forbidden()
    if data.period_end < data.period_start:
        raise AppError(422, "invalid_period", "End date must be on or after start date.")
    if data.price_min and data.price_max and data.price_max < data.price_min:
        raise AppError(422, "invalid_price_range", "Max price must be >= min price.")
    if db.get(Crop, data.crop_id) is None:
        raise AppError(422, "invalid_crop", "Select a valid crop.")
    _confirmed_trade_unit(db, data.unit_id)

    can_open = bp.verification_status == "verified"
    if data.open_immediately and not can_open:
        raise AppError(
            403,
            "buyer_not_verified",
            "Only verified buyers can publish open requirements. Save as draft until verified.",
        )

    req = BuyerRequirement(
        buyer_profile_id=bp.id,
        created_by=ctx.user.id,
        crop_id=data.crop_id,
        variety_id=data.variety_id,
        variety_text=data.variety_text,
        any_variety=data.any_variety,
        quantity=data.quantity,
        unit_id=data.unit_id,
        min_lot_quantity=data.min_lot_quantity,
        grade_requirement=data.grade_requirement,
        price_min=data.price_min,
        price_max=data.price_max,
        price_unit_id=data.price_unit_id,
        period_start=data.period_start,
        period_end=data.period_end,
        delivery_location_text=data.delivery_location_text,
        delivery_district_id=data.delivery_district_id,
        logistics=data.logistics,
        special_requirements=data.special_requirements,
        status="open" if data.open_immediately else "draft",
    )
    db.add(req)
    db.flush()
    if req.status == "open":
        _match_requirement_with_published_availability(db, req)
    record(
        db,
        "requirement.create",
        actor_id=ctx.user.id,
        entity_type="buyer_requirement",
        entity_id=req.id,
        meta=meta,
    )
    db.commit()
    return req


def patch_requirement(
    db: Session, ctx: AuthContext, req_id: uuid.UUID, data: RequirementPatch, meta: RequestMeta
) -> BuyerRequirement:
    req = db.get(BuyerRequirement, req_id)
    if req is None:
        raise not_found("Requirement not found.")
    bp = ctx.user.buyer_profile
    if bp is None or req.buyer_profile_id != bp.id:
        raise not_found("Requirement not found.")
    if data.status == "open" and bp.verification_status != "verified":
        raise AppError(403, "buyer_not_verified", "Your business must be verified to open a requirement.")
    for field in ("quantity", "price_min", "price_max", "period_start", "period_end", "status"):
        val = getattr(data, field)
        if val is not None:
            setattr(req, field, val)
    if req.status == "open":
        _match_requirement_with_published_availability(db, req)
    db.commit()
    return req


# ---------------------------------------------------------------- Deterministic Matching Engine
def _score_pair(
    db: Session, req: BuyerRequirement, avail: CropAvailability
) -> tuple[Decimal, bool, list[dict[str, Any]]]:
    factors: list[dict[str, Any]] = []
    hard_fail = False

    # 1. Crop match (0.35)
    if req.crop_id == avail.crop_id:
        factors.append(
            {
                "factor": "crop",
                "status": "meets",
                "score": 1.0,
                "weight": 0.35,
                "explanation": "Crop matches requirement.",
            }
        )
        crop_s = 1.0
    else:
        factors.append(
            {
                "factor": "crop",
                "status": "fails",
                "score": 0.0,
                "weight": 0.35,
                "explanation": "Different crop.",
            }
        )
        crop_s = 0.0
        hard_fail = True

    # 2. Harvest window overlap (0.25)
    overlap_start = max(req.period_start, avail.expected_from)
    overlap_end = min(req.period_end, avail.expected_to)
    if overlap_end >= overlap_start:
        factors.append(
            {
                "factor": "window",
                "status": "meets",
                "score": 1.0,
                "weight": 0.25,
                "explanation": f"Harvest window overlaps ({overlap_start} to {overlap_end}).",
            }
        )
        win_s = 1.0
    else:
        gap = (overlap_start - overlap_end).days
        if gap <= 14:
            factors.append(
                {
                    "factor": "window",
                    "status": "partial",
                    "score": 0.5,
                    "weight": 0.25,
                    "explanation": f"Harvest window is {gap} days outside target period.",
                }
            )
            win_s = 0.5
        else:
            factors.append(
                {
                    "factor": "window",
                    "status": "fails",
                    "score": 0.0,
                    "weight": 0.25,
                    "explanation": f"Window misses target period by {gap} days.",
                }
            )
            win_s = 0.0

    # 3. Quantity compatibility (0.20)
    req_u = db.get(Unit, req.unit_id)
    avail_u = db.get(Unit, avail.quantity_unit_id)
    qty_s = 0.0
    if req_u and avail_u and req_u.kind == avail_u.kind and req_u.to_base and avail_u.to_base:
        req_base = req.quantity * req_u.to_base
        avail_base = avail.quantity_estimate * avail_u.to_base
        ratio = min(1.0, float(avail_base / req_base)) if req_base > 0 else 1.0
        qty_s = round(ratio, 2)
        st = "meets" if ratio >= 0.8 else "partial"
        factors.append(
            {
                "factor": "quantity",
                "status": st,
                "score": qty_s,
                "weight": 0.20,
                "explanation": f"Estimated supply covers {int(ratio * 100)}% of requirement.",
            }
        )
    else:
        factors.append(
            {
                "factor": "quantity",
                "status": "fails",
                "score": 0.0,
                "weight": 0.20,
                "explanation": "Incompatible quantity units (mass vs count).",
            }
        )
        hard_fail = True

    # 4. Location (0.20)
    cycle = db.get(CropCycle, avail.crop_cycle_id)
    farm = db.get(Farm, cycle.farm_id) if cycle else None
    loc_s = 0.5
    if req.delivery_district_id is None:
        factors.append(
            {
                "factor": "location",
                "status": "unknown",
                "score": 0.7,
                "weight": 0.20,
                "explanation": "No delivery district restriction set.",
            }
        )
        loc_s = 0.7
    elif farm and farm.district_id == req.delivery_district_id:
        factors.append(
            {
                "factor": "location",
                "status": "meets",
                "score": 1.0,
                "weight": 0.20,
                "explanation": "Same district as delivery location.",
            }
        )
        loc_s = 1.0
    elif farm:
        req_dist = db.get(District, req.delivery_district_id)
        if req_dist and req_dist.state_id == farm.state_id:
            factors.append(
                {
                    "factor": "location",
                    "status": "partial",
                    "score": 0.6,
                    "weight": 0.20,
                    "explanation": "Same state as delivery location.",
                }
            )
            loc_s = 0.6
        else:
            factors.append(
                {
                    "factor": "location",
                    "status": "partial",
                    "score": 0.3,
                    "weight": 0.20,
                    "explanation": "Different state from delivery location.",
                }
            )
            loc_s = 0.3

    score = Decimal(str(round(0.35 * crop_s + 0.25 * win_s + 0.20 * qty_s + 0.20 * loc_s, 4)))
    return score, hard_fail, factors


def _upsert_match(db: Session, req: BuyerRequirement, avail: CropAvailability) -> Match:
    score, hard_fail, factors = _score_pair(db, req, avail)
    m = db.scalar(select(Match).where(Match.requirement_id == req.id, Match.availability_id == avail.id))
    if m is None:
        m = Match(
            requirement_id=req.id,
            availability_id=avail.id,
            overall_score=score,
            hard_fail=hard_fail,
            factors=factors,
        )
        db.add(m)
    else:
        m.overall_score, m.hard_fail, m.factors = score, hard_fail, factors
    return m


def _match_requirement_with_published_availability(db: Session, req: BuyerRequirement) -> None:
    avails = list(
        db.scalars(
            select(CropAvailability).where(
                CropAvailability.crop_id == req.crop_id, CropAvailability.status == "published"
            )
        )
    )
    for av in avails:
        _upsert_match(db, req, av)


def _match_availability_with_open_requirements(db: Session, avail: CropAvailability) -> None:
    reqs = list(
        db.scalars(
            select(BuyerRequirement).where(
                BuyerRequirement.crop_id == avail.crop_id, BuyerRequirement.status == "open"
            )
        )
    )
    for req in reqs:
        _upsert_match(db, req, avail)


# ---------------------------------------------------------------- Enquiries
def create_enquiry(db: Session, ctx: AuthContext, data: EnquiryCreate, meta: RequestMeta) -> Enquiry:
    if data.requirement_id is None and data.availability_id is None:
        raise AppError(422, "target_required", "Specify a requirement or availability.")

    req = db.get(BuyerRequirement, data.requirement_id) if data.requirement_id else None
    avail = db.get(CropAvailability, data.availability_id) if data.availability_id else None

    if ctx.role == "buyer":
        bp = ctx.user.buyer_profile
        if bp is None or bp.verification_status != "verified":
            raise AppError(
                403, "buyer_not_verified", "Your business must be verified before contacting farmers."
            )
        if avail is None:
            raise not_found("Availability not found.")
        farmer_id = avail.farmer_id
        buyer_profile_id = bp.id
        initiated_by = "buyer"
        recipient_user_id = farmer_id
    elif ctx.role == "farmer":
        if req is None:
            raise not_found("Requirement not found.")
        bp = db.get(BuyerProfile, req.buyer_profile_id)
        assert bp is not None
        farmer_id = ctx.user.id
        buyer_profile_id = bp.id
        initiated_by = "farmer"
        recipient_user_id = bp.user_id
    else:
        raise forbidden()

    enq = Enquiry(
        requirement_id=req.id if req else None,
        availability_id=avail.id if avail else None,
        match_id=data.match_id,
        buyer_profile_id=buyer_profile_id,
        farmer_id=farmer_id,
        initiated_by=initiated_by,
        subject=data.subject.strip(),
    )
    enq.messages.append(EnquiryMessage(sender_user_id=ctx.user.id, body=data.message.strip()))
    db.add(enq)
    db.flush()
    notify(
        db,
        user_id=recipient_user_id,
        type="offer_received",
        title=f"New enquiry: {enq.subject}",
        body=data.message[:160],
        entity_type="enquiry",
        entity_id=enq.id,
    )
    db.commit()
    return enq


# ---------------------------------------------------------------- Offers & Counter-offers
def _awaiting_party(offer: Offer) -> str | None:
    if offer.status in ("accepted", "rejected", "withdrawn", "expired"):
        return None
    if offer.current_round == 0:
        return "farmer" if offer.initiated_by == "buyer" else "buyer"
    latest = offer.counter_offers[-1]
    return "farmer" if latest.proposed_by == "buyer" else "buyer"


def _ensure_offer_party(ctx: AuthContext, offer: Offer) -> str:
    if ctx.role == "farmer" and offer.farmer_id == ctx.user.id:
        return "farmer"
    if ctx.role == "buyer" and ctx.user.buyer_profile and offer.buyer_profile_id == ctx.user.buyer_profile.id:
        return "buyer"
    raise not_found("Offer not found.")


def create_offer(db: Session, ctx: AuthContext, data: OfferCreate, meta: RequestMeta) -> Offer:
    if data.delivery_to < data.delivery_from:
        raise AppError(422, "invalid_delivery_window", "Delivery end date must be on or after start date.")
    _order_total(db, data.quantity, data.unit_id, data.price_per_unit, data.price_unit_id)

    crop_cycle_id: uuid.UUID | None = None
    if ctx.role == "buyer":
        bp = ctx.user.buyer_profile
        if bp is None or bp.verification_status != "verified":
            raise AppError(403, "buyer_not_verified", "Your business must be verified before making offers.")
        buyer_profile_id = bp.id
        if data.availability_id:
            av = db.get(CropAvailability, data.availability_id)
            if av is None or av.status != "published":
                raise not_found("Availability not found.")
            if av.crop_id != data.crop_id:
                raise AppError(422, "offer_crop_mismatch", "Choose the crop listed in the harvest estimate.")
            farmer_id = av.farmer_id
            crop_cycle_id = av.crop_cycle_id
        elif data.farmer_id:
            farmer_id = data.farmer_id
            crop_cycle_id = data.crop_cycle_id
        else:
            raise AppError(422, "farmer_required", "Specify an availability or farmer.")
        initiated_by = "buyer"
        recipient_user_id = farmer_id
    elif ctx.role == "farmer":
        farmer_id = ctx.user.id
        crop_cycle_id = data.crop_cycle_id
        if data.requirement_id:
            req = db.get(BuyerRequirement, data.requirement_id)
            if req is None:
                raise not_found("Requirement not found.")
            buyer_profile_id = req.buyer_profile_id
        elif data.buyer_profile_id:
            buyer_profile_id = data.buyer_profile_id
        else:
            raise AppError(422, "buyer_required", "Specify a requirement or buyer.")
        bp = db.get(BuyerProfile, buyer_profile_id)
        if bp is None:
            raise not_found("Buyer not found.")
        initiated_by = "farmer"
        recipient_user_id = bp.user_id
    else:
        raise forbidden()

    offer = Offer(
        enquiry_id=data.enquiry_id,
        match_id=data.match_id,
        requirement_id=data.requirement_id,
        availability_id=data.availability_id,
        buyer_profile_id=buyer_profile_id,
        farmer_id=farmer_id,
        crop_id=data.crop_id,
        crop_cycle_id=crop_cycle_id,
        initiated_by=initiated_by,
        quantity=data.quantity,
        unit_id=data.unit_id,
        price_per_unit=data.price_per_unit,
        price_unit_id=data.price_unit_id,
        delivery_from=data.delivery_from,
        delivery_to=data.delivery_to,
        delivery_terms=data.delivery_terms,
        quality_terms=data.quality_terms,
        message=data.message,
        mandi_reference={"available": False, "note": "Mandi benchmark reference arrives in Phase 5."},
    )
    db.add(offer)
    db.flush()
    notify(
        db,
        user_id=recipient_user_id,
        type="offer_received",
        title="New procurement offer",
        body=f"Offer for {data.quantity} units at INR {data.price_per_unit}/unit.",
        entity_type="offer",
        entity_id=offer.id,
    )
    record(db, "offer.create", actor_id=ctx.user.id, entity_type="offer", entity_id=offer.id, meta=meta)
    db.commit()
    return offer


def counter_offer(
    db: Session, ctx: AuthContext, offer_id: uuid.UUID, data: CounterOfferIn, meta: RequestMeta
) -> Offer:
    offer = db.scalar(select(Offer).where(Offer.id == offer_id).with_for_update())
    if offer is None:
        raise not_found("Offer not found.")
    party = _ensure_offer_party(ctx, offer)
    if _awaiting_party(offer) != party:
        raise AppError(409, "not_your_turn", "Wait for the other party to respond to the latest proposal.")
    if data.delivery_to < data.delivery_from:
        raise AppError(422, "invalid_delivery_window", "Delivery end date must be on or after start date.")
    _order_total(db, data.quantity, data.unit_id, data.price_per_unit, data.price_unit_id)

    for co in offer.counter_offers:
        if co.status == "pending":
            co.status = "superseded"
            co.responded_at = datetime.now(UTC)

    next_round = offer.current_round + 1
    offer.current_round = next_round
    offer.status = "countered"
    co = CounterOffer(
        offer_id=offer.id,
        round_no=next_round,
        proposed_by=party,
        quantity=data.quantity,
        unit_id=data.unit_id,
        price_per_unit=data.price_per_unit,
        price_unit_id=data.price_unit_id,
        delivery_from=data.delivery_from,
        delivery_to=data.delivery_to,
        delivery_terms=data.delivery_terms,
        quality_terms=data.quality_terms,
        message=data.message,
        status="pending",
    )
    offer.counter_offers.append(co)
    bp = db.get(BuyerProfile, offer.buyer_profile_id)
    assert bp is not None
    recipient = bp.user_id if party == "farmer" else offer.farmer_id
    notify(
        db,
        user_id=recipient,
        type="offer_update",
        title=f"Counter-offer (round {next_round})",
        body=f"Counter-proposal: {data.quantity} units at INR {data.price_per_unit}/unit.",
        entity_type="offer",
        entity_id=offer.id,
    )
    db.commit()
    return offer


def accept_offer(
    db: Session,
    ctx: AuthContext,
    offer_id: uuid.UUID,
    meta: RequestMeta,
    expected_round: int | None = None,
) -> ProcurementOrder:
    offer = db.scalar(select(Offer).where(Offer.id == offer_id).with_for_update())
    if offer is None:
        raise not_found("Offer not found.")
    party = _ensure_offer_party(ctx, offer)
    if offer.status == "accepted":
        raise AppError(409, "offer_already_accepted", "This offer has already been accepted.")
    if expected_round is not None and offer.current_round != expected_round:
        raise AppError(409, "offer_terms_changed", "The offer terms changed. Review the latest proposal.")
    if _awaiting_party(offer) != party:
        raise AppError(409, "not_your_turn", "Only the receiving party can accept the latest proposal.")

    now = datetime.now(UTC)
    if offer.current_round > 0 and offer.counter_offers:
        latest = offer.counter_offers[-1]
        latest.status = "accepted"
        latest.responded_at = now
        qty, unit_id = latest.quantity, latest.unit_id
        price, price_unit_id = latest.price_per_unit, latest.price_unit_id
        d_from, d_to, d_terms = latest.delivery_from, latest.delivery_to, latest.delivery_terms
        quality_terms = latest.quality_terms
    else:
        qty, unit_id = offer.quantity, offer.unit_id
        price, price_unit_id = offer.price_per_unit, offer.price_unit_id
        d_from, d_to, d_terms = offer.delivery_from, offer.delivery_to, offer.delivery_terms
        quality_terms = offer.quality_terms

    offer.status = "accepted"
    offer.accepted_at = now

    agreed_total = _order_total(db, qty, unit_id, price, price_unit_id)
    order_no = f"KT-{now.year}-{uuid.uuid4().hex[:6].upper()}"
    cycle = db.get(CropCycle, offer.crop_cycle_id) if offer.crop_cycle_id else None

    order = ProcurementOrder(
        order_number=order_no,
        offer_id=offer.id,
        buyer_profile_id=offer.buyer_profile_id,
        farmer_id=offer.farmer_id,
        crop_id=offer.crop_id,
        crop_cycle_id=offer.crop_cycle_id,
        availability_id=offer.availability_id,
        season_label=cycle.current_season_label if cycle and cycle.lifecycle_type == "perennial" else None,
        agreed_quantity=qty,
        unit_id=unit_id,
        agreed_price_per_unit=price,
        price_unit_id=price_unit_id,
        agreed_total=agreed_total,
        grade_requirement=quality_terms,
        delivery_from=d_from,
        delivery_to=d_to,
        delivery_terms=d_terms,
        status="confirmed",
    )
    order.events.append(
        OrderStatusEvent(
            from_status=None,
            to_status="confirmed",
            actor_user_id=ctx.user.id,
            trigger="offer_accepted",
            note=f"Created from offer {offer.id}",
        )
    )
    db.add(order)
    db.flush()

    bp = db.get(BuyerProfile, offer.buyer_profile_id)
    assert bp is not None
    other_user = bp.user_id if party == "farmer" else offer.farmer_id
    notify(
        db,
        user_id=other_user,
        type="order_update",
        title=f"Order confirmed: {order.order_number}",
        body=f"Offer accepted for {qty} units (INR {agreed_total}).",
        entity_type="procurement_order",
        entity_id=order.id,
    )
    record(
        db,
        "offer.accept",
        actor_id=ctx.user.id,
        entity_type="procurement_order",
        entity_id=order.id,
        changes={"offer_id": str(offer.id), "order_number": order.order_number},
        meta=meta,
    )
    db.commit()
    return order


def reject_or_withdraw_offer(
    db: Session, ctx: AuthContext, offer_id: uuid.UUID, action: str, meta: RequestMeta
) -> Offer:
    offer = db.scalar(select(Offer).where(Offer.id == offer_id).with_for_update())
    if offer is None:
        raise not_found("Offer not found.")
    party = _ensure_offer_party(ctx, offer)
    awaiting = _awaiting_party(offer)
    if awaiting is None:
        raise AppError(409, "offer_closed", f"Offer is already '{offer.status}'.")

    if action == "reject" and awaiting != party:
        raise AppError(409, "not_your_turn", "Only the receiving party can reject.")
    if action == "withdraw" and awaiting == party:
        raise AppError(409, "not_your_turn", "Only the proposer can withdraw.")

    offer.status = "rejected" if action == "reject" else "withdrawn"
    if offer.counter_offers and offer.counter_offers[-1].status == "pending":
        offer.counter_offers[-1].status = offer.status
        offer.counter_offers[-1].responded_at = datetime.now(UTC)
    db.commit()
    return offer


# ---------------------------------------------------------------- Orders, Lots & Allocations
def _recompute_order_allocation_status(
    db: Session, order: ProcurementOrder, actor_id: uuid.UUID, trigger: str, note: str
) -> None:
    if order.status in ("cancelled", "disputed", "completed", "delivered"):
        return
    prev = order.status
    if order.allocated_quantity <= 0:
        new_status = "confirmed"
    elif order.allocated_quantity < order.agreed_quantity:
        new_status = "partially_allocated"
    else:
        new_status = "allocated"
    if new_status != prev:
        order.status = new_status
        order.events.append(
            OrderStatusEvent(
                from_status=prev, to_status=new_status, actor_user_id=actor_id, trigger=trigger, note=note
            )
        )


def allocate_lot_to_order(
    db: Session,
    ctx: AuthContext,
    order_id: uuid.UUID,
    lot_id: uuid.UUID,
    quantity: Decimal,
    meta: RequestMeta,
) -> LotAllocation:
    order = db.scalar(select(ProcurementOrder).where(ProcurementOrder.id == order_id).with_for_update())
    lot = db.scalar(select(ProduceLot).where(ProduceLot.id == lot_id).with_for_update())
    if lot is None or order is None:
        raise not_found("Lot or order not found.")
    ensure_owner(order.farmer_id, ctx, admin_can_read=False)
    if lot.farmer_id != order.farmer_id or lot.crop_id != order.crop_id:
        raise AppError(409, "lot_crop_mismatch", "Lot must belong to the same farmer and crop as the order.")
    if lot.status == "discarded":
        raise AppError(409, "lot_discarded", "Cannot allocate a discarded lot.")
    if order.status not in ("confirmed", "partially_allocated"):
        raise AppError(
            409, "order_not_allocatable", f"Order in status '{order.status}' cannot accept allocations."
        )

    lot_u = _confirmed_trade_unit(db, lot.unit_id)
    ord_u = _confirmed_trade_unit(db, order.unit_id)
    if lot_u.kind != ord_u.kind:
        raise AppError(
            422, "incompatible_units", "Lot and order units must be of the same kind (mass or count)."
        )
    assert lot_u.to_base and ord_u.to_base

    # `quantity` in request is in the lot's unit
    qty_base = (quantity * lot_u.to_base).quantize(Decimal("0.001"))
    qty_in_order_unit = (qty_base / ord_u.to_base).quantize(Decimal("0.001"))

    if quantity > lot.available_quantity:
        raise AppError(409, "allocation_exceeds_lot", "Allocation exceeds the lot's available quantity.")
    order_remaining = order.agreed_quantity - order.allocated_quantity
    if qty_in_order_unit > order_remaining:
        raise AppError(409, "allocation_exceeds_order", "Allocation exceeds the order's remaining quantity.")

    alloc = LotAllocation(
        lot_id=lot.id,
        order_id=order.id,
        quantity=quantity,
        unit_id=lot.unit_id,
        quantity_base=qty_base,
        status="reserved",
    )
    db.add(alloc)

    lot.reserved_quantity += quantity
    lot.status = "fully_reserved" if lot.available_quantity <= 0 else "partially_reserved"
    order.allocated_quantity += qty_in_order_unit
    _recompute_order_allocation_status(
        db, order, ctx.user.id, "allocation_changed", f"Allocated {quantity} {lot_u.code} from {lot.lot_code}"
    )

    bp = db.get(BuyerProfile, order.buyer_profile_id)
    if bp:
        notify(
            db,
            user_id=bp.user_id,
            type="order_update",
            title=f"Lot allocated to {order.order_number}",
            body=f"{quantity} {lot_u.code} reserved from {lot.lot_code}. Order is now {order.status}.",
            entity_type="procurement_order",
            entity_id=order.id,
        )
    record(
        db,
        "lot_allocation.create",
        actor_id=ctx.user.id,
        entity_type="procurement_order",
        entity_id=order.id,
        changes={"lot_id": str(lot.id), "quantity": str(quantity)},
        meta=meta,
    )
    db.commit()
    return alloc


def release_allocation(
    db: Session, ctx: AuthContext, alloc_id: uuid.UUID, meta: RequestMeta
) -> LotAllocation:
    alloc = db.get(LotAllocation, alloc_id)
    if alloc is None:
        raise not_found("Allocation not found.")
    order = db.scalar(select(ProcurementOrder).where(ProcurementOrder.id == alloc.order_id).with_for_update())
    lot = db.scalar(select(ProduceLot).where(ProduceLot.id == alloc.lot_id).with_for_update())
    assert lot and order
    ensure_owner(order.farmer_id, ctx, admin_can_read=False)
    db.refresh(alloc)
    if alloc.status != "reserved":
        raise AppError(409, "cannot_release", f"Cannot release an allocation in status '{alloc.status}'.")

    lot_u = _confirmed_trade_unit(db, lot.unit_id)
    ord_u = _confirmed_trade_unit(db, order.unit_id)
    assert ord_u.to_base
    qty_in_order_unit = (alloc.quantity_base / ord_u.to_base).quantize(Decimal("0.001"))

    alloc.status = "released"
    lot.reserved_quantity = max(Decimal("0"), lot.reserved_quantity - alloc.quantity)
    lot.status = (
        "available" if lot.reserved_quantity == 0 and lot.dispatched_quantity == 0 else "partially_reserved"
    )
    order.allocated_quantity = max(Decimal("0"), order.allocated_quantity - qty_in_order_unit)
    _recompute_order_allocation_status(
        db,
        order,
        ctx.user.id,
        "allocation_changed",
        f"Released {alloc.quantity} {lot_u.code} from {lot.lot_code}",
    )
    db.commit()
    return alloc


def _locked_reserved_lots(
    db: Session, order: ProcurementOrder
) -> tuple[list[LotAllocation], dict[uuid.UUID, ProduceLot]]:
    """Lock an order's reserved produce lots in deterministic lot_id order."""
    reserved = sorted(
        (alloc for alloc in order.allocations if alloc.status == "reserved"),
        key=lambda alloc: (alloc.lot_id, alloc.id),
    )
    lot_ids = sorted({alloc.lot_id for alloc in reserved})
    if not lot_ids:
        return reserved, {}
    lots = {
        lot.id: lot
        for lot in db.scalars(
            select(ProduceLot).where(ProduceLot.id.in_(lot_ids)).order_by(ProduceLot.id).with_for_update()
        )
    }
    return reserved, lots


def transition_order_status(
    db: Session, ctx: AuthContext, order_id: uuid.UUID, data: OrderStatusIn, meta: RequestMeta
) -> ProcurementOrder:
    order = db.scalar(select(ProcurementOrder).where(ProcurementOrder.id == order_id).with_for_update())
    if order is None:
        raise not_found("Order not found.")
    is_farmer = ctx.role == "farmer" and order.farmer_id == ctx.user.id
    is_buyer = (
        ctx.role == "buyer"
        and ctx.user.buyer_profile is not None
        and order.buyer_profile_id == ctx.user.buyer_profile.id
    )
    if not (is_farmer or is_buyer or ctx.is_admin):
        raise not_found("Order not found.")

    target = data.status
    prev = order.status
    if target == "ready_for_pickup":
        if not is_farmer or prev != "allocated":
            raise AppError(
                409, "invalid_order_transition", "Order must be allocated before marking ready for pickup."
            )
    elif target == "in_transit":
        if not is_farmer or prev != "ready_for_pickup":
            raise AppError(409, "invalid_order_transition", "Order must be ready for pickup before dispatch.")
        reserved, lots = _locked_reserved_lots(db, order)
        for alloc in reserved:
            lot = lots.get(alloc.lot_id)
            if lot:
                lot.reserved_quantity = max(Decimal("0"), lot.reserved_quantity - alloc.quantity)
                lot.dispatched_quantity += alloc.quantity
                lot.status = (
                    "depleted"
                    if lot.available_quantity <= 0 and lot.reserved_quantity == 0
                    else lot.status
                )
            alloc.status = "dispatched"
        order.dispatched_quantity = order.allocated_quantity
    elif target == "delivered":
        if not is_buyer or prev != "in_transit":
            raise AppError(
                409, "invalid_order_transition", "Only the buyer can confirm delivery of an in-transit order."
            )
        received = data.received_quantity
        if received is None or received > order.dispatched_quantity:
            raise AppError(
                422, "invalid_receipt_quantity", "Enter the quantity received, up to the dispatched quantity."
            )
        if received < order.dispatched_quantity and not (data.reason or "").strip():
            raise AppError(
                422, "receipt_reason_required", "Explain why less than the dispatched quantity was received."
            )
        order.received_quantity = received
    elif target == "completed":
        if not (is_buyer or ctx.is_admin) or prev not in ("delivered", "disputed"):
            raise AppError(409, "invalid_order_transition", "Order must be delivered before completion.")
    elif target == "cancelled":
        if prev not in ("confirmed", "partially_allocated", "allocated", "ready_for_pickup"):
            message = (
                "This order has already been handed over and cannot be cancelled."
                if prev in ("in_transit", "delivered", "completed", "disputed")
                else f"Order in status '{prev}' cannot be cancelled."
            )
            raise AppError(409, "invalid_order_transition", message)
        reason = (data.reason or "").strip()
        if not reason:
            raise AppError(422, "cancel_reason_required", "Provide a reason for cancelling the order.")
        order.cancel_reason = reason
        reserved, lots = _locked_reserved_lots(db, order)
        for alloc in reserved:
            lot = lots.get(alloc.lot_id)
            if lot:
                lot.reserved_quantity = max(Decimal("0"), lot.reserved_quantity - alloc.quantity)
                lot.status = (
                    "available"
                    if lot.reserved_quantity == 0 and lot.dispatched_quantity == 0
                    else "partially_reserved"
                )
            alloc.status = "released"
        order.allocated_quantity = Decimal("0")
        data = data.model_copy(update={"reason": reason})
    elif target == "disputed" and prev not in ("in_transit", "delivered"):
        raise AppError(
            409, "invalid_order_transition", "Disputes apply only to in-transit or delivered orders."
        )

    order.status = target
    order.events.append(
        OrderStatusEvent(
            from_status=prev,
            to_status=target,
            actor_user_id=ctx.user.id,
            trigger="party_action",
            note=data.reason,
        )
    )
    db.commit()
    return order


def propose_change_request(
    db: Session, ctx: AuthContext, order_id: uuid.UUID, data: OrderChangeRequestIn, meta: RequestMeta
) -> OrderChangeRequest:
    order = db.scalar(select(ProcurementOrder).where(ProcurementOrder.id == order_id).with_for_update())
    if order is None:
        raise not_found("Order not found.")
    if ctx.role == "farmer" and order.farmer_id == ctx.user.id:
        party = "farmer"
    elif (
        ctx.role == "buyer" and ctx.user.buyer_profile and order.buyer_profile_id == ctx.user.buyer_profile.id
    ):
        party = "buyer"
    else:
        raise not_found("Order not found.")

    _validate_order_change(order, data.change_type, data.new_quantity, data.new_delivery_to)
    existing = db.scalar(
        select(OrderChangeRequest).where(
            OrderChangeRequest.order_id == order.id, OrderChangeRequest.status == "pending"
        )
    )
    if existing is not None:
        raise AppError(409, "change_request_pending", "An order change request is already pending.")

    cr = OrderChangeRequest(
        order_id=order.id,
        proposed_by=party,
        change_type=data.change_type,
        new_quantity=data.new_quantity,
        new_delivery_to=data.new_delivery_to,
        reason=data.reason,
    )
    db.add(cr)
    db.commit()
    return cr


def _validate_order_change(
    order: ProcurementOrder, change_type: str, quantity: Decimal | None, delivery_to: date | None
) -> None:
    if order.status not in ("confirmed", "partially_allocated", "allocated", "ready_for_pickup"):
        raise AppError(409, "order_change_unavailable", "Order terms can only be changed before dispatch.")
    if change_type == "reduce_quantity" and (
        quantity is None or quantity >= order.agreed_quantity or quantity < order.allocated_quantity
    ):
        raise AppError(
            422, "invalid_reduced_quantity", "Enter a lower quantity that covers all existing allocations."
        )
    if change_type == "extend_delivery_window" and (delivery_to is None or delivery_to <= order.delivery_to):
        raise AppError(
            422, "invalid_delivery_window", "Enter a date after the current end of the pickup window."
        )
    if change_type == "cancel_remaining" and not (
        Decimal("0") < order.allocated_quantity < order.agreed_quantity
    ):
        raise AppError(
            409, "no_partial_allocation", "Cancelling the remainder requires a partial allocation."
        )


def respond_change_request(
    db: Session, ctx: AuthContext, cr_id: uuid.UUID, decision: str, meta: RequestMeta
) -> OrderChangeRequest:
    cr = db.get(OrderChangeRequest, cr_id)
    if cr is None:
        raise not_found("Change request not found.")
    order = db.scalar(select(ProcurementOrder).where(ProcurementOrder.id == cr.order_id).with_for_update())
    assert order is not None
    db.refresh(cr)
    if ctx.role == "farmer" and order.farmer_id == ctx.user.id:
        party = "farmer"
    elif (
        ctx.role == "buyer" and ctx.user.buyer_profile and order.buyer_profile_id == ctx.user.buyer_profile.id
    ):
        party = "buyer"
    else:
        raise not_found("Change request not found.")

    if cr.status != "pending":
        raise AppError(409, "already_responded", "This change request is no longer pending.")
    if decision in ("accept", "reject") and cr.proposed_by == party:
        raise AppError(409, "not_your_turn", "Only the other party can accept or reject.")
    if decision == "withdraw" and cr.proposed_by != party:
        raise AppError(409, "not_your_turn", "Only the proposer can withdraw.")

    now = datetime.now(UTC)
    cr.responded_by = ctx.user.id
    cr.responded_at = now

    if decision == "accept":
        _validate_order_change(order, cr.change_type, cr.new_quantity, cr.new_delivery_to)
        cr.status = "accepted"
        if cr.change_type == "reduce_quantity" and cr.new_quantity is not None:
            if cr.new_quantity < order.allocated_quantity:
                raise AppError(
                    409, "below_allocated", "New quantity cannot be less than already allocated quantity."
                )
            order.shortfall_quantity = (order.shortfall_quantity or Decimal("0")) + (
                order.agreed_quantity - cr.new_quantity
            )
            order.agreed_quantity = cr.new_quantity
            order.agreed_total = _order_total(
                db, order.agreed_quantity, order.unit_id, order.agreed_price_per_unit, order.price_unit_id
            )
            _recompute_order_allocation_status(
                db, order, ctx.user.id, "change_request", f"Accepted quantity reduction to {cr.new_quantity}"
            )
        elif cr.change_type == "extend_delivery_window" and cr.new_delivery_to is not None:
            order.delivery_to = cr.new_delivery_to
        elif cr.change_type == "cancel_remaining":
            order.shortfall_quantity = (order.shortfall_quantity or Decimal("0")) + (
                order.agreed_quantity - order.allocated_quantity
            )
            order.agreed_quantity = order.allocated_quantity
            order.agreed_total = _order_total(
                db, order.agreed_quantity, order.unit_id, order.agreed_price_per_unit, order.price_unit_id
            )
            _recompute_order_allocation_status(
                db, order, ctx.user.id, "change_request", "Cancelled remaining unallocated quantity"
            )
    elif decision == "reject":
        cr.status = "rejected"
    else:
        cr.status = "withdrawn"

    db.commit()
    return cr
