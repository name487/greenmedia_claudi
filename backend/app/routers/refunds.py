"""Refund requests for the team (web dashboard → Payments → Refunds, and the staff app): see the owners' requests,
then "Complete refund" — the money goes back through Razorpay (or is recorded, for a practice payment), the plan the
payment bought is cancelled, the owner sees it in the app and gets an email — or reject the request with a note."""

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import mailer, plans
from ..ai_posts import _iso
from ..config import settings
from ..db import get_db
from ..models import Client, PlanPayment, RefundRequest, Task, User
from ..security import audit, can, require_section, visible_client_ids

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/refund-requests", tags=["refunds"])


def may_handle(user: User) -> bool:
    """The team handles refunds (an owner can't refund themselves): staff who may edit clients."""
    return not user.client_id and user.role != "client" and can(user, "client.edit")


def request_out(r: RefundRequest, pay: PlanPayment, c: Client, handler: str = "") -> dict:
    return {"id": r.id, "client_id": c.id, "company_name": c.company_name, "status": r.status, "reason": r.reason or "",
            "note": r.note or "", "created_at": _iso(r.created_at), "handled_at": _iso(r.handled_at), "handled_by": handler,
            "refund_amount": r.refund_amount, "suggested_amount": plans.suggested_refund(pay), "gateway_fee_pct": plans.GATEWAY_FEE_PCT,
            "payment": {**plans.payment_out(pay), "payment_ref": pay.payment_ref, "test": pay.provider == "razorpay" and plans.test_mode()}}


@router.get("")
def list_requests(status: str = "", user: User = Depends(require_section("dashboard")), db: Session = Depends(get_db)):
    ids = visible_client_ids(db, user)
    if not ids:
        return {"requests": [], "counts": {"open": 0, "refunded": 0, "rejected": 0}, "can_handle": False, "refund_days": settings.refund_days}
    q = select(RefundRequest).where(RefundRequest.client_id.in_(ids))
    if status:
        q = q.where(RefundRequest.status == status)
    reqs = list(db.scalars(q.order_by(RefundRequest.id.desc()).limit(300)))
    pays = {p.id: p for p in db.scalars(select(PlanPayment).where(PlanPayment.id.in_({r.payment_id for r in reqs})))} if reqs else {}
    clients = {c.id: c for c in db.scalars(select(Client).where(Client.id.in_({r.client_id for r in reqs})))} if reqs else {}
    names = {u.id: u.name for u in db.scalars(select(User).where(User.id.in_({r.handled_by for r in reqs if r.handled_by})))}
    counts = {"open": 0, "refunded": 0, "rejected": 0} | dict(db.execute(
        select(RefundRequest.status, func.count()).where(RefundRequest.client_id.in_(ids)).group_by(RefundRequest.status)).all())
    return {"requests": [request_out(r, pays[r.payment_id], clients[r.client_id], names.get(r.handled_by, "")) for r in reqs],
            "counts": counts, "can_handle": may_handle(user), "refund_days": settings.refund_days}


def _open_request(db: Session, user: User, request_id: int) -> RefundRequest:
    r = db.get(RefundRequest, request_id)
    if not r or r.client_id not in visible_client_ids(db, user):
        raise HTTPException(404, "Refund request not found")
    if not may_handle(user):
        raise HTTPException(403, "Only the Green Media team can complete or reject refunds")
    if r.status != "open":
        raise HTTPException(409, f"This request is already {r.status}")
    return r


def _close_task(db: Session, r: RefundRequest) -> None:
    for t in db.scalars(select(Task).where(Task.client_id == r.client_id, Task.title.like(f"Refund request:%(payment #{r.payment_id})"))):
        t.status = "done"


def _email_owner(db: Session, c: Client, subject: str, body: str) -> None:
    to = next((u.email for u in db.scalars(select(User).where(User.client_id == c.id, User.status == "active")) if u.email), "")
    to = to or next((x.email for x in c.contacts if x.email), "")
    if not to:
        return
    try:
        mailer.send(to, subject, body)
    except mailer.MailError as e:  # the refund itself is done; a lost email mustn't undo it
        log.warning("Refund email to client %s failed: %s", c.id, e)


class CompleteIn(BaseModel):
    amount: int | None = Field(None, ge=100)  # paise; default: what was paid less the gateway's charges
    note: str = Field("", max_length=1000)


@router.post("/{request_id}/complete")
def complete(request_id: int, body: CompleteIn, user: User = Depends(require_section("dashboard")), db: Session = Depends(get_db)):
    r = _open_request(db, user, request_id)
    pay, c = db.get(PlanPayment, r.payment_id), db.get(Client, r.client_id)
    amount = body.amount if body.amount is not None else plans.suggested_refund(pay)
    try:
        plans.refund(db, pay, amount, body.note.strip())
    except plans.PlanError as e:
        db.rollback()
        raise HTTPException(422 if "Razorpay didn't" not in str(e) else 502, str(e)) from e
    r.status, r.refund_amount, r.note, r.handled_by, r.handled_at = "refunded", amount, body.note.strip(), user.id, datetime.now(timezone.utc)
    _close_task(db, r)
    audit(db, user, f"refunded ₹{amount / 100:,.2f} for payment #{pay.id} ({pay.refund_ref}); plan cancelled",
          client_id=c.id, entity_type="refund_request", entity_id=r.id)
    db.commit()
    plan = plans.PLAN.get(pay.plan_key, {}).get("name", pay.plan_key)
    _email_owner(db, c, f"Your refund of ₹{amount / 100:,.2f} is on its way",
                 f"Hello {c.company_name},\n\nWe've refunded ₹{amount / 100:,.2f} for your {plan} plan payment (#{pay.id}) and the plan "
                 "has been cancelled.\n" + (f"\nNote from our team: {body.note.strip()}\n" if body.note.strip() else "")
                 + "\nThe amount reaches your account within 5–7 business days, depending on your bank and payment provider."
                 + (f"\nRefund reference: {pay.refund_ref}" if pay.provider == "razorpay" else "") + "\n\nGreen Media\n")
    db.refresh(r)
    return request_out(r, pay, c, user.name)


class RejectIn(BaseModel):
    note: str = Field(min_length=3, max_length=1000)


@router.post("/{request_id}/reject")
def reject(request_id: int, body: RejectIn, user: User = Depends(require_section("dashboard")), db: Session = Depends(get_db)):
    r = _open_request(db, user, request_id)
    pay, c = db.get(PlanPayment, r.payment_id), db.get(Client, r.client_id)
    r.status, r.note, r.handled_by, r.handled_at = "rejected", body.note.strip(), user.id, datetime.now(timezone.utc)
    _close_task(db, r)
    audit(db, user, f"rejected the refund request for payment #{pay.id}", client_id=c.id, entity_type="refund_request", entity_id=r.id)
    db.commit()
    _email_owner(db, c, "About your refund request", f"Hello {c.company_name},\n\nYour refund request for payment #{pay.id} wasn't approved.\n\n"
                 f"{body.note.strip()}\n\nYour plan stays active. Reply to this email if you have questions.\n\nGreen Media\n")
    db.refresh(r)
    return request_out(r, pay, c, user.name)
