"""Manage Google Profile (mobile app): read and change the business's Google listing, rewrite its description with AI,
search categories, and add or remove posts (Standard, Offer, Event)."""

import re
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from .. import ai, content_service
from .. import google_profile as gprof
from ..db import get_db
from ..google import api as google_api
from ..google import service as google
from ..models import Client, ContentItem, User
from ..security import audit, can, get_client, require_section
from .content import can_approve

router = APIRouter(prefix="/api/clients", tags=["manage google profile"])


def _owner(user: User, c: Client) -> None:
    if user.client_id != c.id and not can(user, "client.edit"):
        raise HTTPException(403, "Only the business owner can change this")


def _profile(db: Session, user: User, client_id: int) -> Client:
    c = get_client(db, user, client_id)
    if not c.gmb:
        raise HTTPException(409, "Connect the Google profile first")
    return c


@router.get("/{client_id}/google-profile")
def get_profile(client_id: int, user: User = Depends(require_section("dashboard")), db: Session = Depends(get_db)):
    return gprof.view(db, _profile(db, user, client_id))


class Category(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    id: str = Field("", max_length=120)  # Google's "categories/gcid:…" when picked from Google's list


class Day(BaseModel):
    state: Literal["open", "closed", "24h"]
    open: str = ""
    close: str = ""


class ProfilePatch(BaseModel):
    description: str | None = Field(None, max_length=gprof.DESCRIPTION_LIMIT)
    phone: str | None = Field(None, max_length=20, pattern=r"^[+\d][\d\s-]{6,19}$")
    primary_category: Category | None = None
    additional_categories: list[Category] | None = Field(None, max_length=gprof.MAX_ADDITIONAL)
    opening_date: str | None = Field(None, pattern=r"^(\d{4}-(0[1-9]|1[0-2]))?$")
    hours: dict[Literal["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"], Day] | None = None
    website: str | None = Field(None, max_length=300)
    address: str | None = Field(None, max_length=300)
    communication_phone: str | None = Field(None, max_length=20, pattern=r"^([+\d][\d\s-]{6,19})?$")
    branding: bool | None = None
    reply_sign_off: str | None = Field(None, max_length=120)

    @field_validator("opening_date")
    @classmethod
    def _not_future(cls, v):
        if v and v > datetime.now(timezone.utc).strftime("%Y-%m"):
            raise ValueError("The opening date can't be in the future")
        return v


@router.patch("/{client_id}/google-profile")
def save_profile(client_id: int, body: ProfilePatch, user: User = Depends(require_section("dashboard")), db: Session = Depends(get_db)):
    """Save the changed fields. On a live profile the ones Google accepts are sent to Google too; if Google refuses,
    nothing is saved and its reason is returned."""
    c = _profile(db, user, client_id)
    _owner(user, c)
    changes = body.model_dump(exclude_none=True)
    if "hours" in changes:
        changes["hours"] = {k: v for k, v in changes["hours"].items()}
    try:
        mask = gprof.update(c, changes)
    except ValueError as e:
        db.rollback()
        raise HTTPException(422, str(e)) from e
    notes: list[str] = []
    if mask and c.gmb.is_live:
        payload, sent, notes = gprof.google_body(c, mask)
        if sent:
            try:
                google.update_location(c, payload, sent)
            except google_api.GoogleApiError as e:
                db.rollback()
                raise HTTPException(502, f"Google didn't accept the change: {e}") from e
    if "address" in changes and c.gmb.is_live:
        notes.append("Address changes are saved here; change the address on Google itself (Google verifies a new address).")
    audit(db, user, "updated Google profile: " + ", ".join(sorted(changes)), client_id=c.id, entity_type="client", entity_id=c.id)
    db.commit()
    db.refresh(c)
    return {**gprof.view(db, c), "notes": notes, "saved_on_google": bool(mask and c.gmb.is_live and not notes)}


class RewriteIn(BaseModel):
    text: str = Field("", max_length=gprof.DESCRIPTION_LIMIT)


@router.post("/{client_id}/google-profile/rewrite-description")
def rewrite_description(client_id: int, body: RewriteIn, user: User = Depends(require_section("dashboard")), db: Session = Depends(get_db)):
    """A better description for the listing (not saved until the owner saves it)."""
    c = _profile(db, user, client_id)
    _owner(user, c)
    s = gprof.stored(c)
    current = body.text.strip() or s["description"]
    cats = ", ".join([x["name"] for x in ([s["primary_category"]] if s["primary_category"] else []) + s["additional_categories"]])
    system = ("You write Google Business Profile descriptions for Indian small businesses. Plain text, no emojis, no hashtags, "
              f"no phone numbers or links, at most {gprof.DESCRIPTION_LIMIT} characters, 2–4 sentences, factual and friendly. "
              "Never invent awards, prices or claims the owner did not give.")
    prompt = (f"Business: {c.company_name}\nCity: {c.city}\nCategories: {cats or c.industry}\n"
              f"Current description: {current or '(none)'}\nRewrite it so customers searching on Google understand what the business "
              "does, who it serves and why to visit.")
    text, meta = ai.attempt(system, prompt, 400)
    if text:
        text = re.sub(r"\s+", " ", text).strip().strip('"')[:gprof.DESCRIPTION_LIMIT]
    else:  # no AI: a tidy template from what we know
        place = f" in {c.city}" if c.city else ""
        what = cats or c.industry or "local business"
        base = current.rstrip(".") + ". " if current else ""
        text = (f"{base}{c.company_name} is a trusted {what.lower()}{place}. Visit us or call to find out how we can help you.")[:gprof.DESCRIPTION_LIMIT]
    return {"description": text, "source": meta.get("source", "template")}


@router.get("/{client_id}/google-profile/categories")
def categories(client_id: int, q: str = "", user: User = Depends(require_section("dashboard")), db: Session = Depends(get_db)):
    """Category suggestions: Google's own list (with ids, so changes reach Google) on a live profile, else a built-in list."""
    c = _profile(db, user, client_id)
    q = q.strip()
    if len(q) < 2:
        return {"items": [], "source": "none"}
    if c.gmb.is_live:
        try:
            return {"items": [{"name": x.get("displayName", ""), "id": x.get("name", "")} for x in google.search_categories(c, q)],
                    "source": "google"}
        except google_api.GoogleApiError:
            pass  # fall back to the built-in list
    ql = q.lower()
    hits = sorted((n for n in gprof.CATEGORIES if ql in n.lower()), key=lambda n: (not n.lower().startswith(ql), n))
    return {"items": [{"name": n, "id": ""} for n in hits[:20]], "source": "builtin"}


class PostIn(BaseModel):
    type: Literal["STANDARD", "OFFER", "EVENT"] = "STANDARD"
    text: str = Field(min_length=10, max_length=1500)
    title: str = Field("", max_length=58)
    start: str = Field("", pattern=r"^(\d{4}-\d{2}-\d{2})?$")
    end: str = Field("", pattern=r"^(\d{4}-\d{2}-\d{2})?$")
    coupon: str = Field("", max_length=58)
    terms: str = Field("", max_length=500)


@router.post("/{client_id}/google-profile/posts", status_code=201)
def add_post(client_id: int, body: PostIn, user: User = Depends(require_section("dashboard")), db: Session = Depends(get_db)):
    """A post written by hand: Standard, or an Offer / Event with its dates (and an offer's coupon and terms). It goes
    out once approved — at once when this person may approve, otherwise it waits for approval like any post."""
    c = _profile(db, user, client_id)
    if user.client_id != c.id and not can(user, "content.create"):
        raise HTTPException(403, "Your role cannot create posts")
    details = {"title": body.title.strip(), "coupon": body.coupon.strip(), "terms": body.terms.strip()}
    if body.type in ("OFFER", "EVENT"):
        if not body.title.strip():
            raise HTTPException(422, f"Give the {body.type.lower()} a title")
        if not body.start:
            raise HTTPException(422, "Choose the start date")
        try:
            start, end = gprof.valid_date(body.start), gprof.valid_date(body.end or body.start)
        except ValueError as e:
            raise HTTPException(422, "Use real dates") from e
        if end < start:
            raise HTTPException(422, "The end date must be on or after the start date")
        details |= {"start": start.isoformat(), "end": end.isoformat()}
    item = gprof.new_post(db, c, user.id, body.type, body.text.strip(), details)
    if can_approve(db, user):
        now = datetime.now(timezone.utc)
        item.approved_by, item.approved_at = user.id, now
        content_service.schedule(item, now + timedelta(minutes=1))
    audit(db, user, f"Google post added ({body.type.lower()}): {item.topic}", client_id=c.id, entity_type="content", entity_id=item.id)
    db.commit()
    db.refresh(item)
    return gprof.post_out(item)


@router.delete("/{client_id}/google-profile/posts/{post_id}", status_code=204)
def delete_post(client_id: int, post_id: int, user: User = Depends(require_section("dashboard")), db: Session = Depends(get_db)):
    """Remove a post; one already on Google is taken down there too."""
    c = _profile(db, user, client_id)
    if user.client_id != c.id and not can(user, "content.create"):
        raise HTTPException(403, "Your role cannot delete posts")
    item = db.get(ContentItem, post_id)
    if not item or item.client_id != c.id or item.media_type != "text":
        raise HTTPException(404, "Post not found")
    v = next((v for v in item.variants if v.platform == "gmb"), None)
    if v and v.external_post_id and c.gmb.is_live and "/localPosts/" in v.external_post_id:
        try:
            google.delete_post(c, v.external_post_id)
        except google_api.GoogleApiError as e:
            if e.status != 404:  # already gone on Google: fine
                raise HTTPException(502, f"Google didn't remove the post: {e}") from e
    audit(db, user, f"Google post deleted: {item.topic}", client_id=c.id, entity_type="content", entity_id=item.id)
    db.delete(item)
    db.commit()
