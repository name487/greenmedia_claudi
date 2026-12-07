"""Manage Google Profile (mobile app): the business's Google listing in one place — description, primary phone,
categories, opening date, regular hours, website, address and the communication phone — plus its photos, posts and the
AI settings that shape what goes out. Saved on the profile (GmbAccount.profile); for a live profile the fields Google's
Business Information API accepts are sent to Google too."""

import re
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import media
from .ai_posts import TZ
from .models import Client, ContentItem, ContentVariant, GoogleMedia

DAYS = ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"]
SHORT = {"MONDAY": "Mon", "TUESDAY": "Tue", "WEDNESDAY": "Wed", "THURSDAY": "Thu", "FRIDAY": "Fri", "SATURDAY": "Sat", "SUNDAY": "Sun"}
LONG = {d: d.title() for d in DAYS}
MAX_ADDITIONAL = 9
DESCRIPTION_LIMIT = 750
PHOTO_TABS = [("ADDITIONAL", "Additional"), ("COVER", "Cover"), ("INTERIOR", "Interior"), ("EXTERIOR", "Exterior")]
POST_TYPES = ["OFFER", "ALERT", "STANDARD", "EVENT"]
HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

# Categories offered when the profile isn't connected to Google (connected profiles search Google's own list).
CATEGORIES = [
    "Accountant", "Advertising agency", "Ayurvedic clinic", "Bakery", "Banquet hall", "Beauty salon", "Bookstore", "Boutique",
    "Cafe", "Car dealer", "Car repair and maintenance", "Carpet wholesaler", "Caterer", "Chartered accountant",
    "Children's clothing store", "Clothing store", "Coaching center", "Computer store", "Construction company",
    "Cosmetics store", "Day spa", "Dental clinic", "Dentist", "Dermatologist", "Diagnostic center", "Electrician",
    "Electronics store", "Event planner", "Eye care center", "Fertility clinic", "Florist", "Furniture store", "Gym",
    "Hair salon", "Hardware store", "Homestay", "Hospital", "Hotel", "Ice cream shop", "Insurance agency",
    "Interior decorator", "Interior designer", "IVF clinic", "Jewelry store", "Landscape designer", "Law firm", "Lawyer",
    "Library", "Mobile phone store", "Modular home dealer", "Office furniture store", "Optician", "Orthopedic surgeon",
    "Packers and movers", "Pediatrician", "Pet groomer", "Pharmacy", "Photographer", "Physiotherapist", "Pizza restaurant",
    "Plumber", "Preschool", "Real estate agency", "Restaurant", "School", "Shoe store", "Software company",
    "Spa", "Sports club", "Supermarket", "Sweet shop", "Tailor", "Tour operator", "Travel agency", "Tuition center",
    "Veterinarian", "Wallpaper store", "Wedding planner", "Wood floor refinishing service", "Yoga studio",
]


def _p(c: Client) -> dict:
    return dict((c.gmb.profile if c.gmb else None) or {})


def _contact_phone(c: Client) -> str:
    return next((x.phone for x in c.contacts if x.phone), "")


def _default_hours() -> dict:
    return {}


def stored(c: Client) -> dict:
    """The profile with defaults filled from what we already know about the business."""
    p = _p(c)
    bv = c.brand_voice or {}
    pref = bv.get("profile") or {}
    return {
        "description": p.get("description", pref.get("description", "")),
        "phone": p.get("phone", _contact_phone(c)),
        "primary_category": p.get("primary_category", {"name": c.industry, "id": ""} if c.industry else None),
        "additional_categories": p.get("additional_categories", []),
        "opening_date": p.get("opening_date", ""),  # "YYYY-MM"
        "hours": p.get("hours", _default_hours()),
        "website": c.website or "",
        "address": p.get("address", (c.gmb.address if c.gmb else "") or c.city or ""),
        "communication_phone": p.get("communication_phone", _contact_phone(c)),
        "branding": p.get("branding", True),
        "reply_sign_off": bv.get("sign_off", ""),
    }


# ---------- hours ----------

def _t(hhmm: str) -> str:
    """'19:00' → '7:00 PM'."""
    h, m = (int(x) for x in hhmm.split(":"))
    return f"{(h % 12) or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"


def _day_text(d: dict | None) -> str:
    if not d or d.get("state") == "closed":
        return "Closed"
    if d.get("state") == "24h":
        return "Open 24 hours"
    return f"{_t(d['open'])} – {_t(d['close'])}"


def hours_summary(hours: dict) -> list[dict]:
    """Days with the same hours grouped: [{"days": "Mon – Sat", "hours": "10:00 AM – 7:00 PM"}, {"days": "Sunday", …}]."""
    if not hours:
        return []
    out, i = [], 0
    while i < 7:
        j = i
        while j + 1 < 7 and _day_text(hours.get(DAYS[j + 1])) == _day_text(hours.get(DAYS[i])):
            j += 1
        days = LONG[DAYS[i]] if i == j else f"{SHORT[DAYS[i]]} – {SHORT[DAYS[j]]}"
        out.append({"days": days, "hours": _day_text(hours.get(DAYS[i]))})
        i = j + 1
    return out


def open_status(hours: dict, now: datetime | None = None) -> dict:
    """{"open": bool, "text": "Open now · closes 7:00 PM" / "Closed · opens 10:00 AM tomorrow"} in India time."""
    if not hours:
        return {"open": False, "text": ""}
    now = (now or datetime.now(timezone.utc)).astimezone(TZ)
    today = DAYS[now.weekday()]
    d = hours.get(today) or {}
    hm = now.strftime("%H:%M")
    if d.get("state") == "24h":
        return {"open": True, "text": "Open 24 hours"}
    if d.get("state") == "open" and d["open"] <= hm < d["close"]:
        return {"open": True, "text": f"Open now · closes {_t(d['close'])}"}
    if d.get("state") == "open" and hm < d["open"]:
        return {"open": False, "text": f"Closed · opens {_t(d['open'])}"}
    for k in range(1, 8):
        nd = hours.get(DAYS[(now.weekday() + k) % 7]) or {}
        if nd.get("state") in ("open", "24h"):
            when = "tomorrow" if k == 1 else LONG[DAYS[(now.weekday() + k) % 7]]
            return {"open": False, "text": f"Closed · opens {_t(nd['open']) if nd.get('state') == 'open' else '12:00 AM'} {when}"}
    return {"open": False, "text": "Closed"}


def clean_hours(hours: dict) -> dict:
    out = {}
    for day in DAYS:
        d = hours.get(day) or {"state": "closed"}
        state = d.get("state", "closed")
        if state == "open":
            if not (HHMM.match(d.get("open", "")) and HHMM.match(d.get("close", ""))) or d["open"] >= d["close"]:
                raise ValueError(f"{LONG[day]}: the closing time must be after the opening time")
            out[day] = {"state": "open", "open": d["open"], "close": d["close"]}
        elif state in ("closed", "24h"):
            out[day] = {"state": state}
        else:
            raise ValueError(f"{LONG[day]}: unknown state")
    return out


# ---------- view ----------

def _photos(db: Session, c: Client) -> list[dict]:
    rows = list(db.scalars(select(GoogleMedia).where(GoogleMedia.client_id == c.id, GoogleMedia.status != "failed")
                           .order_by(GoogleMedia.id.desc())))
    tabs = []
    for key, label in PHOTO_TABS:
        mine = [m for m in rows if m.category == key]
        tabs.append({"key": key, "label": label, "count": len(mine),
                     "items": [{"id": m.id, "kind": m.kind, "status": m.status,
                                "url": media.url(m.thumb_path or m.path)} for m in mine[:12]]})
    return tabs


def _post_type(item: ContentItem) -> str:
    return ((item.gmb_post or {}).get("type") or "STANDARD").upper()


def posts(db: Session, c: Client) -> list[ContentItem]:
    """The profile's text posts (Google Post and the ones added here), newest first; rejected ones left out."""
    q = select(ContentItem).where(ContentItem.client_id == c.id, ContentItem.media_type == "text", ContentItem.status != "rejected")
    return sorted(db.scalars(q), key=lambda i: i.published_at or i.scheduled_at or i.created_at, reverse=True)


def post_out(item: ContentItem) -> dict:
    v = next((v for v in item.variants if v.platform == "gmb"), None)
    d = item.gmb_post or {}
    when = item.published_at or item.scheduled_at or item.created_at
    return {"id": item.id, "type": _post_type(item), "text": v.copy if v else item.master_copy, "title": d.get("title", ""),
            "start": d.get("start", ""), "end": d.get("end", ""), "coupon": d.get("coupon", ""), "status": item.status,
            "posted": item.status == "published", "date": when.isoformat() if when else None}


def view(db: Session, c: Client) -> dict:
    s = stored(c)
    g = c.gmb
    ps = posts(db, c)
    return {
        "client_id": c.id, "name": (g.title if g and g.title else c.company_name), "city": c.city, "industry": c.industry,
        "connected": bool(g and g.status == "connected"), "live": bool(g and g.is_live), "verified": bool(g and g.status == "connected"),
        "maps_uri": (g.maps_uri if g else "") or "", "rating": g.rating if g else 0, "review_count": g.review_count if g else 0,
        "logo_url": _logo_url(c), **s,
        "hours_summary": hours_summary(s["hours"]), "open_status": open_status(s["hours"]),
        "photos": _photos(db, c),
        "posts": [post_out(i) for i in ps[:30]],
        "post_counts": {t: sum(1 for i in ps if _post_type(i) == t) for t in POST_TYPES},
        "limits": {"additional_categories": MAX_ADDITIONAL, "description": DESCRIPTION_LIMIT},
    }


def _logo_url(c: Client) -> str | None:
    logo = (((c.brand_voice or {}).get("profile") or {}).get("photos") or {}).get("logo")
    return media.url(logo) if logo else None


# ---------- changes ----------

def update(c: Client, changes: dict) -> list[str]:
    """Apply validated changes. Returns the Google field paths that changed (for pushing to a live profile)."""
    p = _p(c)
    bv = dict(c.brand_voice or {})
    mask: list[str] = []
    for k, v in changes.items():
        if k == "website":
            v = v.strip()
            c.website = ("https://" + v) if v and not re.match(r"^https?://", v) else v
            mask.append("websiteUri")
        elif k == "reply_sign_off":
            bv["sign_off"] = v.strip()
        elif k == "hours":
            p["hours"] = clean_hours(v)
            mask.append("regularHours")
        elif k == "additional_categories":
            seen, cats = set(), []
            for cat in v:
                key = cat["name"].strip().lower()
                if key and key not in seen and key != ((p.get("primary_category") or {}).get("name") or "").lower():
                    seen.add(key)
                    cats.append({"name": cat["name"].strip(), "id": cat.get("id", "")})
            if len(cats) > MAX_ADDITIONAL:
                raise ValueError(f"Up to {MAX_ADDITIONAL} additional categories")
            p["additional_categories"] = cats
            mask.append("categories")
        elif k == "primary_category":
            p["primary_category"] = {"name": v["name"].strip(), "id": v.get("id", "")}
            mask.append("categories")
        else:
            p[k] = v.strip() if isinstance(v, str) else v
            mask.append({"description": "profile.description", "phone": "phoneNumbers.primaryPhone",
                         "opening_date": "openInfo.openingDate"}.get(k, ""))
    c.brand_voice = bv
    c.gmb.profile = p
    return sorted({m for m in mask if m})


def google_body(c: Client, mask: list[str]) -> tuple[dict, list[str], list[str]]:
    """The Business Information API body for the changed fields. Returns (body, mask actually sent, notes for the owner)."""
    s = stored(c)
    body: dict = {}
    sent, notes = [], []
    for m in mask:
        if m == "websiteUri":
            body["websiteUri"] = c.website or ""
        elif m == "profile.description":
            body["profile"] = {"description": s["description"]}
        elif m == "phoneNumbers.primaryPhone":
            body["phoneNumbers"] = {"primaryPhone": s["phone"]}
        elif m == "openInfo.openingDate":
            if s["opening_date"]:
                y, mo = (int(x) for x in s["opening_date"].split("-"))
                body["openInfo"] = {"openingDate": {"year": y, "month": mo}}
        elif m == "regularHours":
            body["regularHours"] = {"periods": _periods(s["hours"])}
        elif m == "categories":
            prim = s["primary_category"] or {}
            ids = [prim.get("id")] + [x.get("id") for x in s["additional_categories"]]
            if not all(ids):  # Google needs its own category ids: only categories picked from Google's list can be sent
                notes.append("Categories are saved here; pick them from Google's list to change them on Google too.")
                continue
            body["categories"] = {"primaryCategory": {"name": prim["id"]},
                                  "additionalCategories": [{"name": x["id"]} for x in s["additional_categories"]]}
        else:
            continue
        sent.append(m)
    return body, sent, notes


def _periods(hours: dict) -> list[dict]:
    def hm(s):
        h, m = (int(x) for x in s.split(":"))
        return {"hours": h, "minutes": m}
    out = []
    for day in DAYS:
        d = hours.get(day) or {}
        if d.get("state") == "open":
            out.append({"openDay": day, "openTime": hm(d["open"]), "closeDay": day, "closeTime": hm(d["close"])})
        elif d.get("state") == "24h":
            out.append({"openDay": day, "openTime": {"hours": 0, "minutes": 0}, "closeDay": day, "closeTime": {"hours": 24, "minutes": 0}})
    return out


def branding(c: Client) -> bool:
    return bool(stored(c)["branding"]) if c.gmb else True


def new_post(db: Session, c: Client, user_id: int, kind: str, text: str, details: dict) -> ContentItem:
    title = (details.get("title") or "").strip()
    topic = f"Google post ({kind.title()})" + (f": {title}" if title else "")
    item = ContentItem(tenant_id=c.tenant_id, client_id=c.id, topic=topic[:300], content_type="post", master_copy=text, hashtags=[],
                       status="in_review", created_by=user_id, updated_at=datetime.now(timezone.utc), media_type="text",
                       gmb_post={"type": kind, **{k: v for k, v in details.items() if v}},
                       variants=[ContentVariant(platform="gmb", copy=text, format="text")])
    db.add(item)
    db.flush()
    return item


def default_dates() -> tuple[str, str]:
    today = datetime.now(TZ).date()
    return today.isoformat(), (today + timedelta(days=7)).isoformat()


def valid_date(s: str) -> date:
    return date.fromisoformat(s)
