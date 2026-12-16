from __future__ import annotations

import threading
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.modules.identity.service import create_admin
from app.modules.reference.models import Crop, District, State, Unit
from tests.helpers import csrf, login, register_buyer, register_farmer


def _setup_ref(db: Session) -> tuple[int, int, int, int, int, int]:
    goa = db.scalar(select(State).where(State.code == "GA"))
    assert goa is not None
    dist = db.scalar(select(District).where(District.state_id == goa.id))
    assert dist is not None
    acre = db.scalar(select(Unit).where(Unit.code == "ACRE"))
    kg = db.scalar(select(Unit).where(Unit.code == "KG"))
    q = db.scalar(select(Unit).where(Unit.code == "QUINTAL"))
    tomato = db.scalar(select(Crop).where(Crop.name == "Tomato"))
    assert acre and kg and q and tomato
    return goa.id, dist.id, acre.id, kg.id, q.id, tomato.id


def test_full_procurement_workflow_and_allocation_rules(
    client: TestClient, db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "storage_local_dir", str(tmp_path))
    state_id, dist_id, acre_id, kg_id, q_id, tomato_id = _setup_ref(db)

    # 1. Farmer creates farm, plot, crop cycle, and publishes availability
    farmer = TestClient(client.app, base_url="http://testserver")
    register_farmer(farmer, phone="9876511001")
    farm_id = farmer.post(
        "/api/v1/farms",
        headers=csrf(farmer),
        json={"name": "Mapusa Plot Farm", "state_id": state_id, "district_id": dist_id},
    ).json()["id"]
    plot_id = farmer.post(
        f"/api/v1/farms/{farm_id}/plots",
        headers=csrf(farmer),
        json={"name": "Plot A", "area": "2.0", "area_unit_id": acre_id},
    ).json()["id"]
    cycle_id = farmer.post(
        "/api/v1/crop-cycles",
        headers=csrf(farmer),
        json={
            "plot_id": plot_id,
            "crop_id": tomato_id,
            "sowing_date": str(date.today() - timedelta(days=30)),
            "cultivated_area": "1.0",
            "area_unit_id": acre_id,
        },
    ).json()["id"]

    av = farmer.post(
        f"/api/v1/crop-cycles/{cycle_id}/availability",
        headers=csrf(farmer),
        json={
            "expected_from": str(date.today() + timedelta(days=10)),
            "expected_to": str(date.today() + timedelta(days=30)),
            "quantity_estimate": "500",
            "quantity_unit_id": kg_id,
            "grade": "A",
            "show_farmer_name": False,
            "publish": True,
        },
    )
    assert av.status_code == 201
    avail_id = av.json()["id"]

    # 2. Buyer registers; unverified buyer cannot open requirement or send offer
    buyer = TestClient(client.app, base_url="http://testserver")
    register_buyer(buyer, email="buyer-p4@example.com")
    r_unverif = buyer.post(
        "/api/v1/requirements",
        headers=csrf(buyer),
        json={
            "crop_id": tomato_id,
            "quantity": "400",
            "unit_id": kg_id,
            "period_start": str(date.today() + timedelta(days=5)),
            "period_end": str(date.today() + timedelta(days=35)),
            "delivery_district_id": dist_id,
            "open_immediately": True,
        },
    )
    assert r_unverif.status_code == 403 and r_unverif.json()["error"]["code"] == "buyer_not_verified"

    # Buyer uploads verification doc and submits request
    up = buyer.post(
        "/api/v1/media/upload-url",
        headers=csrf(buyer),
        json={"purpose": "verification_doc", "content_type": "application/pdf", "size_bytes": 100},
    ).json()
    buyer.put(f"/api/v1/media/{up['media_id']}/upload", headers=csrf(buyer), content=b"%PDF-1.4 test")
    buyer.post(f"/api/v1/media/{up['media_id']}/complete", headers=csrf(buyer))
    v_sub = buyer.post(
        "/api/v1/buyer/verification",
        headers=csrf(buyer),
        json={"documents": [{"media_asset_id": up["media_id"], "doc_type": "gst_certificate"}]},
    )
    assert v_sub.status_code == 201
    verif_id = v_sub.json()["id"]

    # Admin approves buyer
    create_admin(db, email="admin-p4@example.com", full_name="Admin P4", password="Admin-Password-2026!")
    admin = TestClient(client.app, base_url="http://testserver")
    assert login(admin, "admin-p4@example.com", "Admin-Password-2026!").status_code == 200
    dec = admin.post(
        f"/api/v1/admin/verification-requests/{verif_id}/decide",
        headers=csrf(admin),
        json={"decision": "approved", "notes": "GST verified"},
    )
    assert dec.status_code == 200 and dec.json()["status"] == "approved"

    # Buyer sees verification notification
    notifs = buyer.get("/api/v1/notifications").json()
    assert notifs["unread_count"] >= 1

    # 3. Verified buyer creates open requirement & sees deterministic match (with farmer name hidden)
    req = buyer.post(
        "/api/v1/requirements",
        headers=csrf(buyer),
        json={
            "crop_id": tomato_id,
            "quantity": "400",
            "unit_id": kg_id,
            "period_start": str(date.today() + timedelta(days=5)),
            "period_end": str(date.today() + timedelta(days=35)),
            "delivery_district_id": dist_id,
            "open_immediately": True,
        },
    )
    assert req.status_code == 201
    req_id = req.json()["id"]

    matches = buyer.get(f"/api/v1/requirements/{req_id}/matches").json()
    assert len(matches) == 1
    assert Decimal(matches[0]["overall_score"]) > Decimal("0.8")
    assert matches[0]["availability"]["farmer_name"] is None  # visibility respected

    # 4. Offer -> counter-offer -> turn-taking -> accept -> order
    offer = buyer.post(
        "/api/v1/offers",
        headers=csrf(buyer),
        json={
            "requirement_id": req_id,
            "availability_id": avail_id,
            "crop_id": tomato_id,
            "quantity": "400",
            "unit_id": kg_id,
            "price_per_unit": "25.00",
            "price_unit_id": kg_id,
            "delivery_from": str(date.today() + timedelta(days=15)),
            "delivery_to": str(date.today() + timedelta(days=25)),
        },
    )
    assert offer.status_code == 201
    offer_id = offer.json()["id"]

    # Buyer cannot accept or counter their own offer
    assert buyer.post(f"/api/v1/offers/{offer_id}/accept", headers=csrf(buyer)).status_code == 409

    # Farmer counters at 28.00/kg
    co = farmer.post(
        f"/api/v1/offers/{offer_id}/counter",
        headers=csrf(farmer),
        json={
            "quantity": "400",
            "unit_id": kg_id,
            "price_per_unit": "28.00",
            "price_unit_id": kg_id,
            "delivery_from": str(date.today() + timedelta(days=15)),
            "delivery_to": str(date.today() + timedelta(days=25)),
            "message": "Grade A price",
            "delivery_terms": "Buyer collects at the farm gate",
            "quality_terms": "Grade A",
        },
    )
    assert co.status_code == 200 and co.json()["current_round"] == 1

    # Buyer accepts counter -> creates confirmed order
    accept_url = f"/api/v1/offers/{offer_id}/accept"
    assert buyer.post(f"{accept_url}?expected_round=0", headers=csrf(buyer)).status_code == 409
    ord_res = buyer.post(f"{accept_url}?expected_round=1", headers=csrf(buyer))
    assert ord_res.status_code == 201
    order_id = ord_res.json()["id"]
    assert ord_res.json()["status"] == "confirmed"
    assert ord_res.json()["delivery_terms"] == "Buyer collects at the farm gate"
    assert ord_res.json()["grade_requirement"] == "Grade A"
    assert Decimal(ord_res.json()["agreed_total"]) == Decimal("11200.00")

    # 5. Harvest event recorded -> notifies buyer, leaves order status 'confirmed'
    h1 = farmer.post(
        f"/api/v1/crop-cycles/{cycle_id}/harvest-events",
        headers=csrf(farmer),
        json={
            "harvest_date": str(date.today()),
            "lots": [{"quantity": "250", "unit_id": kg_id, "grade": "A"}],
        },
    ).json()
    lot1_id = h1["lots"][0]["id"]
    assert farmer.get(f"/api/v1/orders/{order_id}").json()["status"] == "confirmed"
    buyer_notifs = buyer.get("/api/v1/notifications").json()["items"]
    assert any(n["type"] == "harvest_recorded" for n in buyer_notifs)

    # 6. Partial allocation (250/400) -> partially_allocated; release -> confirmed
    a1 = farmer.post(
        f"/api/v1/orders/{order_id}/allocations",
        headers=csrf(farmer),
        json={"lot_id": lot1_id, "quantity": "250"},
    )
    assert a1.status_code == 201 and a1.json()["status"] == "partially_allocated"
    alloc_id = a1.json()["allocations"][0]["id"]

    rel = farmer.post(f"/api/v1/allocations/{alloc_id}/release", headers=csrf(farmer))
    assert rel.status_code == 200 and rel.json()["status"] == "confirmed"

    # Re-allocate 250, then resolve shortfall via OrderChangeRequest (reduce_quantity -> 250)
    farmer.post(
        f"/api/v1/orders/{order_id}/allocations",
        headers=csrf(farmer),
        json={"lot_id": lot1_id, "quantity": "250"},
    )
    cr = farmer.post(
        f"/api/v1/orders/{order_id}/change-requests",
        headers=csrf(farmer),
        json={"change_type": "reduce_quantity", "new_quantity": "250", "reason": "Final picking 250 kg"},
    )
    assert cr.status_code == 201
    cr_id = cr.json()["id"]

    cr_acc = buyer.post(f"/api/v1/order-change-requests/{cr_id}/accept", headers=csrf(buyer))
    assert cr_acc.status_code == 200 and cr_acc.json()["status"] == "accepted"

    ord_after = farmer.get(f"/api/v1/orders/{order_id}").json()
    assert ord_after["status"] == "allocated"
    assert Decimal(ord_after["shortfall_quantity"]) == Decimal("150.000")

    # 7. Order completion steps
    assert (
        farmer.post(
            f"/api/v1/orders/{order_id}/status", headers=csrf(farmer), json={"status": "ready_for_pickup"}
        ).json()["status"]
        == "ready_for_pickup"
    )
    assert (
        farmer.post(
            f"/api/v1/orders/{order_id}/status", headers=csrf(farmer), json={"status": "in_transit"}
        ).json()["status"]
        == "in_transit"
    )
    receipt_url = f"/api/v1/orders/{order_id}/status"
    for invalid in ({}, {"received_quantity": "251"}, {"received_quantity": "225"}):
        receipt = buyer.post(receipt_url, headers=csrf(buyer), json={"status": "delivered", **invalid})
        assert receipt.status_code == 422
    receipt = buyer.post(
        receipt_url,
        headers=csrf(buyer),
        json={"status": "delivered", "received_quantity": "225", "reason": "25 kg rejected at pickup"},
    )
    assert receipt.status_code == 200
    assert receipt.json()["status"] == "delivered"
    farmer_order = farmer.get(f"/api/v1/orders/{order_id}").json()
    assert Decimal(farmer_order["agreed_quantity"]) == 250
    assert Decimal(farmer_order["dispatched_quantity"]) == 250
    assert Decimal(farmer_order["received_quantity"]) == 225
    assert farmer_order["events"][-1]["note"] == "25 kg rejected at pickup"
    assert (
        buyer.post(
            f"/api/v1/orders/{order_id}/status", headers=csrf(buyer), json={"status": "completed"}
        ).json()["status"]
        == "completed"
    )


def test_concurrent_lot_allocation_prevents_oversell(client: TestClient, db: Session) -> None:
    state_id, dist_id, acre_id, kg_id, _, tomato_id = _setup_ref(db)
    farmer = TestClient(client.app, base_url="http://testserver")
    register_farmer(farmer, phone="9876511002")
    farm_id = farmer.post(
        "/api/v1/farms",
        headers=csrf(farmer),
        json={"name": "Conc Farm", "state_id": state_id, "district_id": dist_id},
    ).json()["id"]
    plot_id = farmer.post(
        f"/api/v1/farms/{farm_id}/plots",
        headers=csrf(farmer),
        json={"name": "Plot C", "area": "1.0", "area_unit_id": acre_id},
    ).json()["id"]
    cycle_id = farmer.post(
        "/api/v1/crop-cycles",
        headers=csrf(farmer),
        json={
            "plot_id": plot_id,
            "crop_id": tomato_id,
            "sowing_date": str(date.today() - timedelta(days=30)),
            "cultivated_area": "1.0",
            "area_unit_id": acre_id,
        },
    ).json()["id"]
    lot_id = farmer.post(
        f"/api/v1/crop-cycles/{cycle_id}/harvest-events",
        headers=csrf(farmer),
        json={"harvest_date": str(date.today()), "lots": [{"quantity": "100", "unit_id": kg_id}]},
    ).json()["lots"][0]["id"]

    # Create two verified buyers and two orders of 80 kg each against the same 100 kg lot
    orders: list[str] = []
    for idx in (1, 2):
        b = TestClient(client.app, base_url="http://testserver")
        register_buyer(b, email=f"conc-b{idx}@example.com")
        from app.modules.identity.models import AppUser, BuyerProfile

        u = db.scalar(select(AppUser).where(AppUser.email == f"conc-b{idx}@example.com"))
        assert u is not None
        bp = db.scalar(select(BuyerProfile).where(BuyerProfile.user_id == u.id))
        assert bp is not None
        bp.verification_status = "verified"
        db.commit()

        off = b.post(
            "/api/v1/offers",
            headers=csrf(b),
            json={
                "farmer_id": farmer.get("/api/v1/auth/me").json()["id"],
                "crop_id": tomato_id,
                "crop_cycle_id": cycle_id,
                "quantity": "80",
                "unit_id": kg_id,
                "price_per_unit": "20",
                "price_unit_id": kg_id,
                "delivery_from": str(date.today()),
                "delivery_to": str(date.today() + timedelta(days=5)),
            },
        ).json()["id"]
        o_id = farmer.post(f"/api/v1/offers/{off}/accept", headers=csrf(farmer)).json()["id"]
        orders.append(o_id)

    statuses: list[int] = []
    lock = threading.Lock()
    barrier = threading.Barrier(2)

    def try_alloc(order_id: str) -> None:
        c = TestClient(client.app, base_url="http://testserver")
        login(c, "9876511002")
        barrier.wait(timeout=5)
        r = c.post(
            f"/api/v1/orders/{order_id}/allocations",
            headers=csrf(c),
            json={"lot_id": lot_id, "quantity": "80"},
        )
        with lock:
            statuses.append(r.status_code)

    t1 = threading.Thread(target=try_alloc, args=(orders[0],))
    t2 = threading.Thread(target=try_alloc, args=(orders[1],))
    t1.start()
    t2.start()
    t1.join(timeout=10)
    t2.join(timeout=10)

    assert sorted(statuses) == [201, 409]


def test_order_cancellation_releases_lots_and_guards_state(client: TestClient, db: Session) -> None:
    from app.modules.identity.models import AppUser, BuyerProfile

    state_id, dist_id, acre_id, kg_id, _, tomato_id = _setup_ref(db)
    farmer = TestClient(client.app, base_url="http://testserver")
    register_farmer(farmer, phone="9876511003")
    farmer_id = farmer.get("/api/v1/auth/me").json()["id"]
    farm_id = farmer.post(
        "/api/v1/farms",
        headers=csrf(farmer),
        json={"name": "Cancel Farm", "state_id": state_id, "district_id": dist_id},
    ).json()["id"]
    plot_id = farmer.post(
        f"/api/v1/farms/{farm_id}/plots",
        headers=csrf(farmer),
        json={"name": "Plot Cancel", "area": "1.0", "area_unit_id": acre_id},
    ).json()["id"]
    cycle_id = farmer.post(
        "/api/v1/crop-cycles",
        headers=csrf(farmer),
        json={
            "plot_id": plot_id,
            "crop_id": tomato_id,
            "sowing_date": str(date.today() - timedelta(days=30)),
            "cultivated_area": "1.0",
            "area_unit_id": acre_id,
        },
    ).json()["id"]
    lot_id = farmer.post(
        f"/api/v1/crop-cycles/{cycle_id}/harvest-events",
        headers=csrf(farmer),
        json={"harvest_date": str(date.today()), "lots": [{"quantity": "100", "unit_id": kg_id}]},
    ).json()["lots"][0]["id"]

    buyer1 = TestClient(client.app, base_url="http://testserver")
    register_buyer(buyer1, email="cancel-b1@example.com")
    buyer2 = TestClient(client.app, base_url="http://testserver")
    register_buyer(buyer2, email="cancel-b2@example.com")
    other_farmer = TestClient(client.app, base_url="http://testserver")
    register_farmer(other_farmer, phone="9876511004")

    for email in ("cancel-b1@example.com", "cancel-b2@example.com"):
        u = db.scalar(select(AppUser).where(AppUser.email == email))
        assert u is not None
        bp = db.scalar(select(BuyerProfile).where(BuyerProfile.user_id == u.id))
        assert bp is not None
        bp.verification_status = "verified"
    db.commit()

    def make_order(buyer_client: TestClient, qty: str) -> str:
        off = buyer_client.post(
            "/api/v1/offers",
            headers=csrf(buyer_client),
            json={
                "farmer_id": farmer_id,
                "crop_id": tomato_id,
                "crop_cycle_id": cycle_id,
                "quantity": qty,
                "unit_id": kg_id,
                "price_per_unit": "25",
                "price_unit_id": kg_id,
                "delivery_from": str(date.today()),
                "delivery_to": str(date.today() + timedelta(days=5)),
            },
        ).json()["id"]
        return farmer.post(f"/api/v1/offers/{off}/accept", headers=csrf(farmer)).json()["id"]

    order1_id = make_order(buyer1, "60")
    order2_id = make_order(buyer2, "80")

    # Allocate 60 kg to order 1 and mark ready_for_pickup
    assert (
        farmer.post(
            f"/api/v1/orders/{order1_id}/allocations",
            headers=csrf(farmer),
            json={"lot_id": lot_id, "quantity": "60"},
        ).status_code
        == 201
    )
    assert (
        farmer.post(
            f"/api/v1/orders/{order1_id}/status",
            headers=csrf(farmer),
            json={"status": "ready_for_pickup"},
        ).status_code
        == 200
    )

    # Unrelated accounts cannot cancel
    for stranger in (buyer2, other_farmer):
        res = stranger.post(
            f"/api/v1/orders/{order1_id}/status",
            headers=csrf(stranger),
            json={"status": "cancelled", "reason": "Not my order"},
        )
        assert res.status_code == 404

    # Blank / whitespace reason is rejected
    for blank in ({}, {"reason": "   "}):
        res = buyer1.post(
            f"/api/v1/orders/{order1_id}/status",
            headers=csrf(buyer1),
            json={"status": "cancelled", **blank},
        )
        assert res.status_code == 422

    # Buyer cancels before handover -> releases 60 kg back to lot
    cancelled = buyer1.post(
        f"/api/v1/orders/{order1_id}/status",
        headers=csrf(buyer1),
        json={"status": "cancelled", "reason": "Buyer transport unavailable"},
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["cancel_reason"] == "Buyer transport unavailable"
    assert cancelled.json()["allocations"][0]["status"] == "released"

    def get_lot() -> dict[str, str]:
        lots = farmer.get("/api/v1/produce-lots").json()
        return next(item for item in lots if item["id"] == lot_id)

    lot_after = get_lot()
    assert Decimal(lot_after["reserved_quantity"]) == Decimal("0")
    assert Decimal(lot_after["available_quantity"]) == Decimal("100")

    # Reallocate released produce to order 2 (80 kg > 40 kg previously left)
    assert (
        farmer.post(
            f"/api/v1/orders/{order2_id}/allocations",
            headers=csrf(farmer),
            json={"lot_id": lot_id, "quantity": "80"},
        ).status_code
        == 201
    )

    # Repeat cancel on order 1 is rejected and does not double-release stock
    repeat = buyer1.post(
        f"/api/v1/orders/{order1_id}/status",
        headers=csrf(buyer1),
        json={"status": "cancelled", "reason": "Retry cancel"},
    )
    assert repeat.status_code == 409
    lot_still = get_lot()
    assert Decimal(lot_still["reserved_quantity"]) == Decimal("80")
    assert Decimal(lot_still["available_quantity"]) == Decimal("20")

    # Hand over order 2 -> cancellation after handover is rejected
    assert (
        farmer.post(
            f"/api/v1/orders/{order2_id}/status",
            headers=csrf(farmer),
            json={"status": "ready_for_pickup"},
        ).status_code
        == 200
    )
    assert (
        farmer.post(
            f"/api/v1/orders/{order2_id}/status",
            headers=csrf(farmer),
            json={"status": "in_transit"},
        ).status_code
        == 200
    )
    after_handover = farmer.post(
        f"/api/v1/orders/{order2_id}/status",
        headers=csrf(farmer),
        json={"status": "cancelled", "reason": "Too late"},
    )
    assert after_handover.status_code == 409


def test_concurrent_cancellation_and_handover_lock_lots_deterministically(
    client: TestClient, db: Session
) -> None:
    from app.modules.identity.models import AppUser, BuyerProfile

    state_id, dist_id, acre_id, kg_id, _, tomato_id = _setup_ref(db)
    farmer = TestClient(client.app, base_url="http://testserver")
    register_farmer(farmer, phone="9876511005")
    farmer_id = farmer.get("/api/v1/auth/me").json()["id"]
    farm_id = farmer.post(
        "/api/v1/farms",
        headers=csrf(farmer),
        json={"name": "Lock Farm", "state_id": state_id, "district_id": dist_id},
    ).json()["id"]
    plot_id = farmer.post(
        f"/api/v1/farms/{farm_id}/plots",
        headers=csrf(farmer),
        json={"name": "Lock Plot", "area": "1.0", "area_unit_id": acre_id},
    ).json()["id"]
    cycle_id = farmer.post(
        "/api/v1/crop-cycles",
        headers=csrf(farmer),
        json={
            "plot_id": plot_id,
            "crop_id": tomato_id,
            "sowing_date": str(date.today() - timedelta(days=30)),
            "cultivated_area": "1.0",
            "area_unit_id": acre_id,
        },
    ).json()["id"]
    harvest = farmer.post(
        f"/api/v1/crop-cycles/{cycle_id}/harvest-events",
        headers=csrf(farmer),
        json={
            "harvest_date": str(date.today()),
            "lots": [
                {"quantity": "100", "unit_id": kg_id},
                {"quantity": "100", "unit_id": kg_id},
            ],
        },
    ).json()
    lot_a_id = harvest["lots"][0]["id"]
    lot_b_id = harvest["lots"][1]["id"]

    orders: list[str] = []
    for idx, qty in ((1, "50"), (2, "65")):
        b = TestClient(client.app, base_url="http://testserver")
        register_buyer(b, email=f"lock-b{idx}@example.com")
        u = db.scalar(select(AppUser).where(AppUser.email == f"lock-b{idx}@example.com"))
        assert u is not None
        bp = db.scalar(select(BuyerProfile).where(BuyerProfile.user_id == u.id))
        assert bp is not None
        bp.verification_status = "verified"
        db.commit()
        off = b.post(
            "/api/v1/offers",
            headers=csrf(b),
            json={
                "farmer_id": farmer_id,
                "crop_id": tomato_id,
                "crop_cycle_id": cycle_id,
                "quantity": qty,
                "unit_id": kg_id,
                "price_per_unit": "25",
                "price_unit_id": kg_id,
                "delivery_from": str(date.today()),
                "delivery_to": str(date.today() + timedelta(days=5)),
            },
        ).json()["id"]
        orders.append(farmer.post(f"/api/v1/offers/{off}/accept", headers=csrf(farmer)).json()["id"])

    order1_id, order2_id = orders

    # Reserve from the same two lots in opposite allocation order
    for order_id, allocs in (
        (order1_id, ((lot_a_id, "30"), (lot_b_id, "20"))),
        (order2_id, ((lot_b_id, "40"), (lot_a_id, "25"))),
    ):
        for lot_id, qty in allocs:
            assert (
                farmer.post(
                    f"/api/v1/orders/{order_id}/allocations",
                    headers=csrf(farmer),
                    json={"lot_id": lot_id, "quantity": qty},
                ).status_code
                == 201
            )
        assert (
            farmer.post(
                f"/api/v1/orders/{order_id}/status",
                headers=csrf(farmer),
                json={"status": "ready_for_pickup"},
            ).status_code
            == 200
        )

    results: dict[str, int] = {}
    lock = threading.Lock()
    barrier = threading.Barrier(2)

    def run_handover() -> None:
        c = TestClient(client.app, base_url="http://testserver")
        login(c, "9876511005")
        barrier.wait(timeout=5)
        r = c.post(
            f"/api/v1/orders/{order1_id}/status",
            headers=csrf(c),
            json={"status": "in_transit"},
        )
        with lock:
            results["handover"] = r.status_code

    def run_cancel() -> None:
        c = TestClient(client.app, base_url="http://testserver")
        login(c, "9876511005")
        barrier.wait(timeout=5)
        r = c.post(
            f"/api/v1/orders/{order2_id}/status",
            headers=csrf(c),
            json={"status": "cancelled", "reason": "Concurrent cancel test"},
        )
        with lock:
            results["cancel"] = r.status_code

    t1 = threading.Thread(target=run_handover)
    t2 = threading.Thread(target=run_cancel)
    t1.start()
    t2.start()
    t1.join(timeout=10)
    t2.join(timeout=10)

    assert results == {"handover": 200, "cancel": 200}

    lots = {lot["id"]: lot for lot in farmer.get("/api/v1/produce-lots").json()}
    assert Decimal(lots[lot_a_id]["reserved_quantity"]) == Decimal("0")
    assert Decimal(lots[lot_a_id]["dispatched_quantity"]) == Decimal("30")
    assert Decimal(lots[lot_a_id]["available_quantity"]) == Decimal("70")

    assert Decimal(lots[lot_b_id]["reserved_quantity"]) == Decimal("0")
    assert Decimal(lots[lot_b_id]["dispatched_quantity"]) == Decimal("20")
    assert Decimal(lots[lot_b_id]["available_quantity"]) == Decimal("80")
