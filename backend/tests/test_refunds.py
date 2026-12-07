"""Refunds: the owner asks within the refund window, the team presses "Complete refund" — the money goes back through
Razorpay (or is recorded for a practice payment), the plan is cancelled, and the owner sees it in the app."""

import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import select

from app import mailer, plans
from app.db import SessionLocal
from app.models import AuditLog, Client, PlanPayment, Task

from .conftest import login
from .test_owner_settings import _paid
from .test_plans import razorpay  # noqa: F401  (fixture)


def _ask(client, portal, pid, reason="Not what I expected"):
    r = client.post("/api/clients/1/refunds", headers=portal, json={"payment_id": pid, "reason": reason})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_demo_refund_cancels_the_plan(client, admin, portal, monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, "send", lambda to, subject, body: sent.append((to, subject, body)) or "sent")
    pid = _paid(client, portal, days_ago=6)  # paid 6 days ago: still inside the 7-day window
    assert client.get("/api/clients/1/plan", headers=portal).json()["status"]["state"] == "active"
    rid = _ask(client, portal, pid)

    # the team sees it, with the amount less the 3% gateway charge offered
    lst = client.get("/api/refund-requests?status=open", headers=admin).json()
    row = next(r for r in lst["requests"] if r["id"] == rid)
    assert lst["can_handle"] and lst["counts"]["open"] >= 1
    assert row["company_name"] == "Smile Dental Studio" and row["reason"] == "Not what I expected"
    assert row["payment"]["amount"] == 1600000 and row["suggested_amount"] == 1552000 and row["payment"]["demo"]

    # the owner can't complete their own refund; an SEO without client.edit can't either
    assert client.post(f"/api/refund-requests/{rid}/complete", headers=portal, json={}).status_code == 403
    seo = login(client, "kabir@greenmedia.in")
    assert client.post(f"/api/refund-requests/{rid}/complete", headers=seo, json={}).status_code == 403
    assert client.post(f"/api/refund-requests/{rid}/complete", headers=admin, json={"amount": 1700000}).status_code == 422  # more than paid

    out = client.post(f"/api/refund-requests/{rid}/complete", headers=admin, json={"note": "3% gateway charge deducted"})
    assert out.status_code == 200, out.text
    o = out.json()
    assert o["status"] == "refunded" and o["refund_amount"] == 1552000 and o["handled_by"]
    assert o["payment"]["status"] == "refunded" and o["payment"]["refund_ref"] == f"demo_rfnd_{pid}" and o["payment"]["refunded_at"]
    assert client.post(f"/api/refund-requests/{rid}/complete", headers=admin, json={}).status_code == 409  # only once

    # the owner's app: plan cancelled, the payment shows refunded, the request shows the amount and note
    plan = client.get("/api/clients/1/plan", headers=portal).json()
    assert plan["status"]["state"] == "expired" and plan["payments"][0]["status"] == "refunded"
    mine = client.get("/api/clients/1/refunds", headers=portal).json()
    req = mine["requests"][0]
    assert req["status"] == "refunded" and req["refund_amount"] == 1552000 and req["note"] == "3% gateway charge deducted"
    assert req["payment"]["refunded_at"] and all(p["id"] != pid for p in mine["payments"])
    assert sent and "₹15,520.00" in sent[0][1] and "plan has been cancelled" in sent[0][2]

    # the web Payments page shows it as refunded
    ov = client.get("/api/plan-payments", headers=admin).json()
    assert ov["summary"]["refunded"] >= 1552000 and any(p["id"] == pid and p["status"] == "refunded" for p in ov["payments"])
    with SessionLocal() as db:
        assert db.scalar(select(Task).where(Task.title.like(f"Refund request:%(payment #{pid})"))).status == "done"
        assert db.scalar(select(AuditLog).where(AuditLog.entity_type == "refund_request", AuditLog.entity_id == str(rid)))


def test_refund_keeps_other_plans(client, admin, portal):
    first = _paid(client, portal, "social_monthly")
    second = _paid(client, portal, "pro_12")  # runs on after the month
    with SessionLocal() as db:
        month_end = db.get(PlanPayment, first).period_end
    rid = _ask(client, portal, second)
    assert client.post(f"/api/refund-requests/{rid}/complete", headers=admin, json={"amount": 500000}).json()["refund_amount"] == 500000
    st = client.get("/api/clients/1/plan", headers=portal).json()["status"]
    assert st["state"] == "active" and st["valid_until"] == month_end.isoformat() and st["plan"]["name"] == "Social Media"


def test_reject_with_note(client, admin, portal):
    pid = _paid(client, portal)
    rid = _ask(client, portal, pid)
    assert client.post(f"/api/refund-requests/{rid}/reject", headers=admin, json={"note": ""}).status_code == 422
    r = client.post(f"/api/refund-requests/{rid}/reject", headers=admin, json={"note": "Onboarding is complete"}).json()
    assert r["status"] == "rejected" and r["payment"]["status"] == "paid"
    assert client.get("/api/clients/1/plan", headers=portal).json()["status"]["state"] == "active"
    assert client.post(f"/api/refund-requests/{rid}/complete", headers=admin, json={}).status_code == 409
    assert client.get("/api/refund-requests", headers=portal).json()["can_handle"] is False


def _sign(secret: str, msg: bytes) -> str:
    return hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()


def test_razorpay_refund(client, admin, portal, razorpay, monkeypatch):  # noqa: F811
    refunds = []

    def fake(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/refund"):
            body = json.loads(req.content)
            refunds.append((req.url.path, body))
            if body["amount"] == 12345:
                return httpx.Response(400, json={"error": {"code": "BAD_REQUEST_ERROR", "description": "The refund amount is invalid"}})
            return httpx.Response(200, json={"id": "rfnd_1", "entity": "refund", "amount": body["amount"], "status": "pending"})
        return razorpay(req)

    monkeypatch.setattr(plans, "http", httpx.Client(transport=httpx.MockTransport(fake)))
    out = client.post("/api/clients/1/plan/checkout", headers=portal, json={"plan": "pro_12"}).json()
    razorpay.links["plink_1"].update(status="paid", payments=[{"payment_id": "pay_R1", "status": "captured"}])
    assert client.get(f"/api/clients/1/plan/payments/{out['id']}", headers=portal).json()["status"] == "paid"
    rid = _ask(client, portal, out["id"])
    row = client.get("/api/refund-requests", headers=admin).json()["requests"][0]
    assert row["payment"]["payment_ref"] == "pay_R1" and row["payment"]["test"] is True

    bad = client.post(f"/api/refund-requests/{rid}/complete", headers=admin, json={"amount": 12345})
    assert bad.status_code == 502 and "The refund amount is invalid" in bad.json()["detail"]
    with SessionLocal() as db:  # nothing changed
        assert db.get(PlanPayment, out["id"]).status == "paid" and db.get(Client, 1).plan_until

    ok = client.post(f"/api/refund-requests/{rid}/complete", headers=admin, json={}).json()
    assert refunds[-1][0] == "/v1/payments/pay_R1/refund" and refunds[-1][1]["amount"] == 1552000 and refunds[-1][1]["speed"] == "normal"
    assert ok["payment"]["refund_ref"] == "rfnd_1" and ok["payment"]["refund_status"] == "pending"

    # Razorpay's webhook says it has reached the bank
    body = json.dumps({"event": "refund.processed", "payload": {"refund": {"entity": {"id": "rfnd_1", "status": "processed"}}}}).encode()
    assert client.post("/api/plan/razorpay/webhook", content=body, headers={"X-Razorpay-Signature": _sign("hook-secret", body)}).json() == {"ok": True}
    assert client.get("/api/clients/1/plan", headers=portal).json()["payments"][0]["refund_status"] == "processed"


def test_refund_window(client, portal):
    late = _paid(client, portal, days_ago=8)
    assert client.post("/api/clients/1/refunds", headers=portal, json={"payment_id": late}).status_code == 409
    with SessionLocal() as db:  # paid just under 7 days ago: still allowed
        db.get(PlanPayment, late).paid_at = datetime.now(timezone.utc) - timedelta(days=6, hours=23)
        db.commit()
    assert _ask(client, portal, late)


def test_cancel_from_my_plan_shows_for_the_team(client, admin, portal):
    month, year = _paid(client, portal, "social_monthly"), _paid(client, portal, "pro_12")
    pays = {p["id"]: p for p in client.get("/api/clients/1/plan", headers=portal).json()["payments"]}
    assert pays[year]["can_cancel"] and pays[year]["refund_request"] is None
    assert not pays[month]["can_cancel"] and pays[month]["why_not"] == "Monthly plans aren't refundable"
    # the owner taps Cancel plan (the same request as Settings → Refund Request)
    rid = _ask(client, portal, year, "Too expensive for us")
    p = next(x for x in client.get("/api/clients/1/plan", headers=portal).json()["payments"] if x["id"] == year)
    assert not p["can_cancel"] and p["refund_request"]["status"] == "open" and p["status"] == "paid"
    # the web Payments page: the payment and the client are flagged
    ov = client.get("/api/plan-payments", headers=admin).json()
    row = next(x for x in ov["payments"] if x["id"] == year)
    assert row["refund_request"] == {**row["refund_request"], "id": rid, "status": "open", "reason": "Too expensive for us"}
    assert next(x for x in ov["plans"] if x["client_id"] == 1)["cancel_requested"] and ov["summary"]["cancel_requests"] >= 1
    # completed: no longer flagged, the plan falls back to the month
    client.post(f"/api/refund-requests/{rid}/complete", headers=admin, json={})
    ov = client.get("/api/plan-payments", headers=admin).json()
    assert not next(x for x in ov["plans"] if x["client_id"] == 1)["cancel_requested"]
    assert next(x for x in ov["payments"] if x["id"] == year)["refund_request"]["status"] == "refunded"
