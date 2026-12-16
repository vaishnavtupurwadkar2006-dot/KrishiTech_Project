"""B2B procurement and buyer verification endpoints (API_SPECIFICATION.md §3, §8)."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import forbidden, not_found
from app.modules.crops.models import CropCycle
from app.modules.farms.models import Farm
from app.modules.identity.deps import (
    AuthContext,
    get_auth,
    request_meta,
    require_role,
    require_verified_buyer,
)
from app.modules.identity.models import (
    AppUser,
    BuyerProfile,
    BuyerVerificationDocument,
    BuyerVerificationRequest,
)
from app.modules.procurement import service
from app.modules.procurement.models import (
    BuyerRequirement,
    CropAvailability,
    Enquiry,
    EnquiryMessage,
    Match,
    Offer,
    OrderChangeRequest,
    ProcurementOrder,
)
from app.modules.procurement.schemas import (
    AllocateLotIn,
    AvailabilityCreate,
    AvailabilityOut,
    AvailabilityPatch,
    BuyerDashboardOut,
    CounterOfferIn,
    EnquiryCreate,
    EnquiryMessageIn,
    EnquiryOut,
    MatchOut,
    OfferCreate,
    OfferOut,
    OrderChangeRequestIn,
    OrderOut,
    OrderStatusIn,
    RequirementCreate,
    RequirementOut,
    RequirementPatch,
    VerificationDecisionIn,
    VerificationRequestOut,
    VerificationSubmitIn,
)
from app.modules.reference.models import Crop, District, Unit

router = APIRouter(tags=["procurement"])
farmer_only = require_role("farmer")
buyer_only = require_role("buyer")
admin_only = require_role("admin")


def _avail_out(av: CropAvailability, db: Session, *, viewer_role: str = "farmer") -> AvailabilityOut:
    crop = db.get(Crop, av.crop_id)
    unit = db.get(Unit, av.quantity_unit_id)
    farmer = db.get(AppUser, av.farmer_id)
    cycle = db.get(CropCycle, av.crop_cycle_id)
    farm = db.get(Farm, cycle.farm_id) if cycle else None
    dist = db.get(District, farm.district_id) if farm else None

    loc_parts: list[str] = []
    if farm and av.location_level == "village" and farm.village:
        loc_parts.append(farm.village)
    if farm and av.location_level in ("village", "taluka") and farm.taluka:
        loc_parts.append(farm.taluka)
    if dist:
        loc_parts.append(dist.name)

    show_identity = viewer_role == "farmer" or av.show_farmer_name
    return AvailabilityOut(
        id=av.id,
        crop_cycle_id=av.crop_cycle_id,
        season_label=av.season_label,
        farmer_id=av.farmer_id if show_identity else None,
        farmer_name=farmer.full_name if (farmer and show_identity) else None,
        crop_id=av.crop_id,
        crop_name=crop.name if crop else "",
        variety_text=av.variety_text,
        expected_from=av.expected_from,
        expected_to=av.expected_to,
        quantity_estimate=av.quantity_estimate,
        quantity_unit_id=av.quantity_unit_id,
        unit_code=unit.code if unit else "",
        grade=av.grade,
        quality_notes=av.quality_notes,
        expected_price_per_unit=av.expected_price_per_unit,
        price_unit_id=av.price_unit_id,
        location_level=av.location_level,
        location_label=", ".join(loc_parts) if loc_parts else "Goa / MH / KA",
        status=av.status,
        published_at=av.published_at,
        last_confirmed_at=av.last_confirmed_at,
    )


def _req_out(req: BuyerRequirement, db: Session) -> RequirementOut:
    bp = db.get(BuyerProfile, req.buyer_profile_id)
    crop = db.get(Crop, req.crop_id)
    unit = db.get(Unit, req.unit_id)
    return RequirementOut(
        id=req.id,
        buyer_profile_id=req.buyer_profile_id,
        business_name=bp.business_name if bp else "",
        crop_id=req.crop_id,
        crop_name=crop.name if crop else "",
        quantity=req.quantity,
        unit_id=req.unit_id,
        unit_code=unit.code if unit else "",
        grade_requirement=req.grade_requirement,
        price_min=req.price_min,
        price_max=req.price_max,
        period_start=req.period_start,
        period_end=req.period_end,
        delivery_district_id=req.delivery_district_id,
        logistics=req.logistics,
        status=req.status,
        created_at=req.created_at,
    )


def _offer_out(o: Offer, db: Session) -> OfferOut:
    bp = db.get(BuyerProfile, o.buyer_profile_id)
    farmer = db.get(AppUser, o.farmer_id)
    crop = db.get(Crop, o.crop_id)
    unit = db.get(Unit, o.unit_id)
    ord_row = db.scalar(select(ProcurementOrder.id).where(ProcurementOrder.offer_id == o.id))
    return OfferOut(
        id=o.id,
        buyer_profile_id=o.buyer_profile_id,
        buyer_name=bp.business_name if bp else "",
        farmer_id=o.farmer_id,
        farmer_name=farmer.full_name if farmer else "",
        crop_id=o.crop_id,
        crop_name=crop.name if crop else "",
        crop_cycle_id=o.crop_cycle_id,
        initiated_by=o.initiated_by,
        quantity=o.quantity,
        unit_id=o.unit_id,
        unit_code=unit.code if unit else "",
        price_per_unit=o.price_per_unit,
        price_unit_id=o.price_unit_id,
        price_unit_code=_unit_code(db, o.price_unit_id),
        delivery_from=o.delivery_from,
        delivery_to=o.delivery_to,
        delivery_terms=o.delivery_terms,
        quality_terms=o.quality_terms,
        message=o.message,
        status=o.status,
        current_round=o.current_round,
        awaiting_party=service._awaiting_party(o),
        mandi_reference=o.mandi_reference,
        counter_offers=[
            {
                "id": str(co.id),
                "round_no": co.round_no,
                "proposed_by": co.proposed_by,
                "quantity": str(co.quantity),
                "unit_id": co.unit_id,
                "unit_code": _unit_code(db, co.unit_id),
                "price_per_unit": str(co.price_per_unit),
                "price_unit_id": co.price_unit_id,
                "price_unit_code": _unit_code(db, co.price_unit_id),
                "delivery_from": str(co.delivery_from),
                "delivery_to": str(co.delivery_to),
                "delivery_terms": co.delivery_terms,
                "quality_terms": co.quality_terms,
                "message": co.message,
                "status": co.status,
                "created_at": co.created_at.isoformat(),
            }
            for co in o.counter_offers
        ],
        order_id=ord_row,
        created_at=o.created_at,
    )


def _unit_code(db: Session, unit_id: int) -> str:
    unit = db.get(Unit, unit_id)
    return unit.code if unit else ""


def _order_out(o: ProcurementOrder, db: Session) -> OrderOut:
    bp = db.get(BuyerProfile, o.buyer_profile_id)
    farmer = db.get(AppUser, o.farmer_id)
    crop = db.get(Crop, o.crop_id)
    unit = db.get(Unit, o.unit_id)
    crs = list(
        db.scalars(
            select(OrderChangeRequest)
            .where(OrderChangeRequest.order_id == o.id)
            .order_by(OrderChangeRequest.created_at.desc())
        )
    )
    return OrderOut(
        id=o.id,
        order_number=o.order_number,
        offer_id=o.offer_id,
        buyer_profile_id=o.buyer_profile_id,
        buyer_name=bp.business_name if bp else "",
        farmer_id=o.farmer_id,
        farmer_name=farmer.full_name if farmer else "",
        crop_id=o.crop_id,
        crop_name=crop.name if crop else "",
        crop_cycle_id=o.crop_cycle_id,
        agreed_quantity=o.agreed_quantity,
        unit_id=o.unit_id,
        unit_code=unit.code if unit else "",
        agreed_price_per_unit=o.agreed_price_per_unit,
        agreed_total=o.agreed_total,
        grade_requirement=o.grade_requirement,
        delivery_from=o.delivery_from,
        delivery_to=o.delivery_to,
        delivery_terms=o.delivery_terms,
        status=o.status,
        cancel_reason=o.cancel_reason,
        allocated_quantity=o.allocated_quantity,
        dispatched_quantity=o.dispatched_quantity,
        received_quantity=o.received_quantity,
        shortfall_quantity=o.shortfall_quantity,
        allocations=[
            {
                "id": str(a.id),
                "lot_id": str(a.lot_id),
                "quantity": str(a.quantity),
                "quantity_base": str(a.quantity_base),
                "status": a.status,
            }
            for a in o.allocations
        ],
        events=[
            {
                "from_status": e.from_status,
                "to_status": e.to_status,
                "trigger": e.trigger,
                "note": e.note,
                "created_at": e.created_at.isoformat(),
            }
            for e in o.events
        ],
        change_requests=[
            {
                "id": str(cr.id),
                "proposed_by": cr.proposed_by,
                "change_type": cr.change_type,
                "new_quantity": str(cr.new_quantity) if cr.new_quantity is not None else None,
                "new_delivery_to": str(cr.new_delivery_to) if cr.new_delivery_to else None,
                "reason": cr.reason,
                "status": cr.status,
            }
            for cr in crs
        ],
        created_at=o.created_at,
    )


def _verif_out(req: BuyerVerificationRequest, db: Session) -> VerificationRequestOut:
    bp = db.get(BuyerProfile, req.buyer_profile_id)
    docs = list(
        db.scalars(select(BuyerVerificationDocument).where(BuyerVerificationDocument.request_id == req.id))
    )
    return VerificationRequestOut(
        id=req.id,
        buyer_profile_id=req.buyer_profile_id,
        business_name=bp.business_name if bp else "",
        submitted_at=req.submitted_at,
        status=req.status,
        reviewer_notes=req.reviewer_notes,
        reviewed_at=req.reviewed_at,
        documents=[{"media_asset_id": str(d.media_asset_id), "doc_type": d.doc_type} for d in docs],
    )


# ---------------------------------------------------------------- Buyer Verification
@router.post(
    "/buyer/verification", response_model=VerificationRequestOut, status_code=status.HTTP_201_CREATED
)
def submit_verification(
    data: VerificationSubmitIn,
    request: Request,
    ctx: AuthContext = Depends(buyer_only),
    db: Session = Depends(get_db),
) -> VerificationRequestOut:
    return _verif_out(service.submit_verification(db, ctx, data, request_meta(request)), db)


@router.get("/buyer/verification", response_model=list[VerificationRequestOut])
def my_verification(
    ctx: AuthContext = Depends(buyer_only), db: Session = Depends(get_db)
) -> list[VerificationRequestOut]:
    assert ctx.user.buyer_profile is not None
    rows = db.scalars(
        select(BuyerVerificationRequest)
        .where(BuyerVerificationRequest.buyer_profile_id == ctx.user.buyer_profile.id)
        .order_by(BuyerVerificationRequest.submitted_at.desc())
    )
    return [_verif_out(r, db) for r in rows]


@router.get("/admin/verification-requests", response_model=list[VerificationRequestOut])
def list_verifications(
    status_filter: str | None = Query(default=None, alias="status"),
    _: AuthContext = Depends(admin_only),
    db: Session = Depends(get_db),
) -> list[VerificationRequestOut]:
    stmt = select(BuyerVerificationRequest).order_by(BuyerVerificationRequest.submitted_at.desc())
    if status_filter:
        stmt = stmt.where(BuyerVerificationRequest.status == status_filter)
    return [_verif_out(r, db) for r in db.scalars(stmt)]


@router.post("/admin/verification-requests/{req_id}/decide", response_model=VerificationRequestOut)
def decide_verification(
    req_id: uuid.UUID,
    data: VerificationDecisionIn,
    request: Request,
    ctx: AuthContext = Depends(admin_only),
    db: Session = Depends(get_db),
) -> VerificationRequestOut:
    return _verif_out(service.decide_verification(db, ctx, req_id, data, request_meta(request)), db)


# ---------------------------------------------------------------- Availability (Farmer)
@router.post("/crop-cycles/{cycle_id}/availability", response_model=AvailabilityOut, status_code=201)
def create_availability(
    cycle_id: uuid.UUID,
    data: AvailabilityCreate,
    request: Request,
    ctx: AuthContext = Depends(farmer_only),
    db: Session = Depends(get_db),
) -> AvailabilityOut:
    return _avail_out(service.create_availability(db, ctx, cycle_id, data, request_meta(request)), db)


@router.patch("/availability/{avail_id}", response_model=AvailabilityOut)
def patch_availability(
    avail_id: uuid.UUID,
    data: AvailabilityPatch,
    request: Request,
    ctx: AuthContext = Depends(farmer_only),
    db: Session = Depends(get_db),
) -> AvailabilityOut:
    return _avail_out(service.patch_availability(db, ctx, avail_id, data, request_meta(request)), db)


@router.post("/availability/{avail_id}/confirm", response_model=AvailabilityOut)
def confirm_availability(
    avail_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(farmer_only),
    db: Session = Depends(get_db),
) -> AvailabilityOut:
    return _avail_out(service.confirm_availability(db, ctx, avail_id, request_meta(request)), db)


@router.get("/availability/mine", response_model=list[AvailabilityOut])
def my_availability(
    ctx: AuthContext = Depends(farmer_only), db: Session = Depends(get_db)
) -> list[AvailabilityOut]:
    rows = db.scalars(
        select(CropAvailability)
        .where(CropAvailability.farmer_id == ctx.user.id)
        .order_by(CropAvailability.created_at.desc())
    )
    return [_avail_out(a, db) for a in rows]


# ---------------------------------------------------------------- Requirements & Discovery (Buyer)
@router.get("/requirements", response_model=list[RequirementOut])
def list_requirements(
    ctx: AuthContext = Depends(buyer_only), db: Session = Depends(get_db)
) -> list[RequirementOut]:
    assert ctx.user.buyer_profile is not None
    rows = db.scalars(
        select(BuyerRequirement)
        .where(BuyerRequirement.buyer_profile_id == ctx.user.buyer_profile.id)
        .order_by(BuyerRequirement.created_at.desc())
    )
    return [_req_out(r, db) for r in rows]


@router.post("/requirements", response_model=RequirementOut, status_code=201)
def create_requirement(
    data: RequirementCreate,
    request: Request,
    ctx: AuthContext = Depends(buyer_only),
    db: Session = Depends(get_db),
) -> RequirementOut:
    return _req_out(service.create_requirement(db, ctx, data, request_meta(request)), db)


@router.patch("/requirements/{req_id}", response_model=RequirementOut)
def patch_requirement(
    req_id: uuid.UUID,
    data: RequirementPatch,
    request: Request,
    ctx: AuthContext = Depends(buyer_only),
    db: Session = Depends(get_db),
) -> RequirementOut:
    return _req_out(service.patch_requirement(db, ctx, req_id, data, request_meta(request)), db)


@router.get("/requirements/{req_id}/matches", response_model=list[MatchOut])
def requirement_matches(
    req_id: uuid.UUID, ctx: AuthContext = Depends(require_verified_buyer), db: Session = Depends(get_db)
) -> list[MatchOut]:
    req = db.get(BuyerRequirement, req_id)
    if req is None or (ctx.user.buyer_profile and req.buyer_profile_id != ctx.user.buyer_profile.id):
        raise not_found("Requirement not found.")
    rows = db.scalars(
        select(Match)
        .where(Match.requirement_id == req.id, Match.status != "dismissed_by_buyer")
        .order_by(Match.overall_score.desc())
    )
    out: list[MatchOut] = []
    for m in rows:
        av = db.get(CropAvailability, m.availability_id)
        crop = db.get(Crop, req.crop_id)
        out.append(
            MatchOut(
                id=m.id,
                requirement_id=m.requirement_id,
                availability_id=m.availability_id,
                crop_name=crop.name if crop else "",
                overall_score=m.overall_score,
                hard_fail=m.hard_fail,
                factors=m.factors,
                status=m.status,
                availability=_avail_out(av, db, viewer_role="buyer") if av else None,
            )
        )
    return out


@router.get("/discover/availability", response_model=list[AvailabilityOut])
def discover_availability(
    crop: int | None = None,
    from_date: date | None = Query(default=None, alias="from"),
    to_date: date | None = Query(default=None, alias="to"),
    _: AuthContext = Depends(buyer_only),
    db: Session = Depends(get_db),
) -> list[AvailabilityOut]:
    stmt = (
        select(CropAvailability)
        .where(CropAvailability.status == "published")
        .order_by(CropAvailability.expected_from)
    )
    if crop is not None:
        stmt = stmt.where(CropAvailability.crop_id == crop)
    if from_date is not None:
        stmt = stmt.where(CropAvailability.expected_to >= from_date)
    if to_date is not None:
        stmt = stmt.where(CropAvailability.expected_from <= to_date)
    return [_avail_out(a, db, viewer_role="buyer") for a in db.scalars(stmt)]


@router.get("/opportunities", response_model=list[MatchOut])
def farmer_opportunities(
    ctx: AuthContext = Depends(farmer_only), db: Session = Depends(get_db)
) -> list[MatchOut]:
    av_ids = list(db.scalars(select(CropAvailability.id).where(CropAvailability.farmer_id == ctx.user.id)))
    if not av_ids:
        return []
    rows = db.scalars(
        select(Match)
        .where(Match.availability_id.in_(av_ids), Match.status != "dismissed_by_farmer")
        .order_by(Match.overall_score.desc())
    )
    out: list[MatchOut] = []
    for m in rows:
        req = db.get(BuyerRequirement, m.requirement_id)
        if req and req.status == "open":
            crop = db.get(Crop, req.crop_id)
            out.append(
                MatchOut(
                    id=m.id,
                    requirement_id=m.requirement_id,
                    availability_id=m.availability_id,
                    crop_name=crop.name if crop else "",
                    overall_score=m.overall_score,
                    hard_fail=m.hard_fail,
                    factors=m.factors,
                    status=m.status,
                    requirement=_req_out(req, db),
                )
            )
    return out


@router.post("/matches/{match_id}/dismiss")
def dismiss_match(
    match_id: uuid.UUID, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)
) -> dict[str, str]:
    m = db.get(Match, match_id)
    if m is None:
        raise not_found("Match not found.")
    m.status = "dismissed_by_farmer" if ctx.role == "farmer" else "dismissed_by_buyer"
    db.commit()
    return {"status": m.status}


# ---------------------------------------------------------------- Enquiries
@router.post("/enquiries", response_model=EnquiryOut, status_code=201)
def create_enquiry(
    data: EnquiryCreate,
    request: Request,
    ctx: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
) -> EnquiryOut:
    enq = service.create_enquiry(db, ctx, data, request_meta(request))
    return EnquiryOut(
        id=enq.id,
        requirement_id=enq.requirement_id,
        availability_id=enq.availability_id,
        buyer_profile_id=enq.buyer_profile_id,
        farmer_id=enq.farmer_id,
        subject=enq.subject,
        status=enq.status,
        messages=[
            {
                "id": str(m.id),
                "sender_user_id": str(m.sender_user_id),
                "body": m.body,
                "created_at": m.created_at.isoformat(),
            }
            for m in enq.messages
        ],
        created_at=enq.created_at,
    )


@router.get("/enquiries", response_model=list[EnquiryOut])
def list_enquiries(ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)) -> list[EnquiryOut]:
    stmt = select(Enquiry).order_by(Enquiry.created_at.desc())
    if ctx.role == "farmer":
        stmt = stmt.where(Enquiry.farmer_id == ctx.user.id)
    elif ctx.role == "buyer" and ctx.user.buyer_profile:
        stmt = stmt.where(Enquiry.buyer_profile_id == ctx.user.buyer_profile.id)
    else:
        return []
    return [
        EnquiryOut(
            id=e.id,
            requirement_id=e.requirement_id,
            availability_id=e.availability_id,
            buyer_profile_id=e.buyer_profile_id,
            farmer_id=e.farmer_id,
            subject=e.subject,
            status=e.status,
            messages=[
                {
                    "id": str(m.id),
                    "sender_user_id": str(m.sender_user_id),
                    "body": m.body,
                    "created_at": m.created_at.isoformat(),
                }
                for m in e.messages
            ],
            created_at=e.created_at,
        )
        for e in db.scalars(stmt)
    ]


@router.post("/enquiries/{enq_id}/messages", response_model=EnquiryOut)
def add_enquiry_message(
    enq_id: uuid.UUID,
    data: EnquiryMessageIn,
    ctx: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
) -> EnquiryOut:
    enq = db.get(Enquiry, enq_id)
    if enq is None:
        raise not_found("Enquiry not found.")
    if not (
        (ctx.role == "farmer" and enq.farmer_id == ctx.user.id)
        or (
            ctx.role == "buyer"
            and ctx.user.buyer_profile
            and enq.buyer_profile_id == ctx.user.buyer_profile.id
        )
    ):
        raise not_found("Enquiry not found.")
    enq.messages.append(EnquiryMessage(sender_user_id=ctx.user.id, body=data.body.strip()))
    enq.status = "answered"
    db.commit()
    return EnquiryOut(
        id=enq.id,
        requirement_id=enq.requirement_id,
        availability_id=enq.availability_id,
        buyer_profile_id=enq.buyer_profile_id,
        farmer_id=enq.farmer_id,
        subject=enq.subject,
        status=enq.status,
        messages=[
            {
                "id": str(m.id),
                "sender_user_id": str(m.sender_user_id),
                "body": m.body,
                "created_at": m.created_at.isoformat(),
            }
            for m in enq.messages
        ],
        created_at=enq.created_at,
    )


# ---------------------------------------------------------------- Offers
@router.post("/offers", response_model=OfferOut, status_code=201)
def create_offer(
    data: OfferCreate,
    request: Request,
    ctx: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
) -> OfferOut:
    return _offer_out(service.create_offer(db, ctx, data, request_meta(request)), db)


@router.get("/offers", response_model=list[OfferOut])
def list_offers(
    status_filter: str | None = Query(default=None, alias="status"),
    ctx: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
) -> list[OfferOut]:
    stmt = select(Offer).order_by(Offer.created_at.desc())
    if ctx.role == "farmer":
        stmt = stmt.where(Offer.farmer_id == ctx.user.id)
    elif ctx.role == "buyer" and ctx.user.buyer_profile:
        stmt = stmt.where(Offer.buyer_profile_id == ctx.user.buyer_profile.id)
    elif not ctx.is_admin:
        raise forbidden()
    if status_filter:
        stmt = stmt.where(Offer.status == status_filter)
    return [_offer_out(o, db) for o in db.scalars(stmt)]


@router.get("/offers/{offer_id}", response_model=OfferOut)
def get_offer(
    offer_id: uuid.UUID, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)
) -> OfferOut:
    o = db.get(Offer, offer_id)
    if o is None:
        raise not_found("Offer not found.")
    if not ctx.is_admin:
        service._ensure_offer_party(ctx, o)
    return _offer_out(o, db)


@router.post("/offers/{offer_id}/counter", response_model=OfferOut)
def counter_offer(
    offer_id: uuid.UUID,
    data: CounterOfferIn,
    request: Request,
    ctx: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
) -> OfferOut:
    return _offer_out(service.counter_offer(db, ctx, offer_id, data, request_meta(request)), db)


@router.post("/offers/{offer_id}/accept", response_model=OrderOut, status_code=201)
def accept_offer(
    offer_id: uuid.UUID,
    request: Request,
    expected_round: int | None = Query(default=None, ge=0),
    ctx: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
) -> OrderOut:
    return _order_out(service.accept_offer(db, ctx, offer_id, request_meta(request), expected_round), db)


@router.post("/offers/{offer_id}/reject", response_model=OfferOut)
def reject_offer(
    offer_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
) -> OfferOut:
    return _offer_out(
        service.reject_or_withdraw_offer(db, ctx, offer_id, "reject", request_meta(request)), db
    )


@router.post("/offers/{offer_id}/withdraw", response_model=OfferOut)
def withdraw_offer(
    offer_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
) -> OfferOut:
    return _offer_out(
        service.reject_or_withdraw_offer(db, ctx, offer_id, "withdraw", request_meta(request)), db
    )


# ---------------------------------------------------------------- Orders & Allocations
@router.get("/orders", response_model=list[OrderOut])
def list_orders(ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)) -> list[OrderOut]:
    stmt = select(ProcurementOrder).order_by(ProcurementOrder.created_at.desc())
    if ctx.role == "farmer":
        stmt = stmt.where(ProcurementOrder.farmer_id == ctx.user.id)
    elif ctx.role == "buyer" and ctx.user.buyer_profile:
        stmt = stmt.where(ProcurementOrder.buyer_profile_id == ctx.user.buyer_profile.id)
    elif not ctx.is_admin:
        raise forbidden()
    return [_order_out(o, db) for o in db.scalars(stmt)]


@router.get("/orders/{order_id}", response_model=OrderOut)
def get_order(
    order_id: uuid.UUID, ctx: AuthContext = Depends(get_auth), db: Session = Depends(get_db)
) -> OrderOut:
    o = db.get(ProcurementOrder, order_id)
    if o is None:
        raise not_found("Order not found.")
    if not (
        ctx.is_admin
        or (ctx.role == "farmer" and o.farmer_id == ctx.user.id)
        or (
            ctx.role == "buyer" and ctx.user.buyer_profile and o.buyer_profile_id == ctx.user.buyer_profile.id
        )
    ):
        raise not_found("Order not found.")
    return _order_out(o, db)


@router.post("/orders/{order_id}/allocations", response_model=OrderOut, status_code=201)
def allocate_lot(
    order_id: uuid.UUID,
    data: AllocateLotIn,
    request: Request,
    ctx: AuthContext = Depends(farmer_only),
    db: Session = Depends(get_db),
) -> OrderOut:
    service.allocate_lot_to_order(db, ctx, order_id, data.lot_id, data.quantity, request_meta(request))
    order = db.get(ProcurementOrder, order_id)
    assert order is not None
    return _order_out(order, db)


@router.post("/allocations/{alloc_id}/release", response_model=OrderOut)
def release_allocation(
    alloc_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(farmer_only),
    db: Session = Depends(get_db),
) -> OrderOut:
    alloc = service.release_allocation(db, ctx, alloc_id, request_meta(request))
    order = db.get(ProcurementOrder, alloc.order_id)
    assert order is not None
    return _order_out(order, db)


@router.post("/orders/{order_id}/status", response_model=OrderOut)
def transition_order(
    order_id: uuid.UUID,
    data: OrderStatusIn,
    request: Request,
    ctx: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
) -> OrderOut:
    return _order_out(service.transition_order_status(db, ctx, order_id, data, request_meta(request)), db)


@router.post("/orders/{order_id}/change-requests", status_code=201)
def propose_change_request(
    order_id: uuid.UUID,
    data: OrderChangeRequestIn,
    request: Request,
    ctx: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    cr = service.propose_change_request(db, ctx, order_id, data, request_meta(request))
    return {"id": str(cr.id), "status": cr.status, "change_type": cr.change_type}


@router.post("/order-change-requests/{cr_id}/{decision}")
def respond_change_request(
    cr_id: uuid.UUID,
    decision: str,
    request: Request,
    ctx: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if decision not in ("accept", "reject", "withdraw"):
        raise not_found("Unknown action.")
    cr = service.respond_change_request(db, ctx, cr_id, decision, request_meta(request))
    return {"id": str(cr.id), "status": cr.status}


@router.get("/dashboard/buyer", response_model=BuyerDashboardOut)
def buyer_dashboard(
    ctx: AuthContext = Depends(buyer_only), db: Session = Depends(get_db)
) -> BuyerDashboardOut:
    assert ctx.user.buyer_profile is not None
    bp = ctx.user.buyer_profile
    reqs = list(
        db.scalars(
            select(BuyerRequirement).where(
                BuyerRequirement.buyer_profile_id == bp.id, BuyerRequirement.status == "open"
            )
        )
    )
    req_ids = [r.id for r in reqs]
    matches = (
        list(
            db.scalars(
                select(Match)
                .where(Match.requirement_id.in_(req_ids), Match.status != "dismissed_by_buyer")
                .order_by(Match.overall_score.desc())
            )
        )
        if req_ids
        else []
    )
    offers = list(
        db.scalars(
            select(Offer).where(Offer.buyer_profile_id == bp.id, Offer.status.in_(("pending", "countered")))
        )
    )
    orders = list(
        db.scalars(
            select(ProcurementOrder)
            .where(ProcurementOrder.buyer_profile_id == bp.id)
            .order_by(ProcurementOrder.created_at.desc())
        )
    )
    active_orders = [o for o in orders if o.status not in ("completed", "cancelled")]
    recent_matches: list[MatchOut] = []
    for m in matches[:5]:
        req = db.get(BuyerRequirement, m.requirement_id)
        av = db.get(CropAvailability, m.availability_id)
        crop = db.get(Crop, req.crop_id) if req else None
        recent_matches.append(
            MatchOut(
                id=m.id,
                requirement_id=m.requirement_id,
                availability_id=m.availability_id,
                crop_name=crop.name if crop else "",
                overall_score=m.overall_score,
                hard_fail=m.hard_fail,
                factors=m.factors,
                status=m.status,
                availability=_avail_out(av, db, viewer_role="buyer") if av else None,
            )
        )
    return BuyerDashboardOut(
        verification_status=bp.verification_status,
        open_requirements_count=len(reqs),
        matches_count=len(matches),
        pending_offers_count=len(offers),
        active_orders_count=len(active_orders),
        recent_matches=recent_matches,
        recent_orders=[_order_out(o, db) for o in orders[:5]],
    )
