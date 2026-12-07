"""Deterministic demo data: 1 agency tenant, 6 users (one per role), 24 clients, reviews, keywords,
90 days of metrics, tasks and content. Run directly with `python -m app.seed --reset`."""

import math
import random
import re
import sys
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .db import Base, SessionLocal, engine
from .models import (
    Client, ClientContact, Competitor, ContentItem, ContentVariant, GmbAccount, Keyword, MetricDaily, PlanPayment, Review, ScoreSnapshot, SearchKeyword, SocialAccount, Task, Tenant, User,
)
from .ai import PLATFORM_FORMAT
from .config import settings
from .security import ensure_default_roles, hash_password
from .upgrade import add_missing_columns
from .sentiment import detect_sentiment

DEMO_PASSWORD = "demo1234"
# Demo mobile numbers for OTP sign-in (with SMS_PROVIDER=console the code is shown in the demo app / server log)
DEMO_PHONES = {"admin": "+919000000001", "account_manager": "+919000000002", "seo": "+919000000003", "content": "+919000000004",
               "designer": "+919000000005", "client": "+919876543210"}

USERS = [
    ("Aarav Mehta", "admin@greenmedia.in", "admin"),
    ("Priya Nair", "priya@greenmedia.in", "account_manager"),
    ("Rohit Verma", "rohit@greenmedia.in", "seo"),
    ("Sneha Iyer", "sneha@greenmedia.in", "content"),
    ("Kabir Shah", "kabir@greenmedia.in", "designer"),
    ("Dr. Anjali Rao", "anjali@smiledental.in", "client"),
]

BUSINESSES = [
    ("Smile Dental Studio", "Dental Clinic", "Pune"), ("Spice Route Kitchen", "Restaurant", "Bengaluru"),
    ("FitNation Gym", "Fitness", "Mumbai"), ("UrbanNest Realty", "Real Estate", "Hyderabad"),
    ("GlowUp Salon & Spa", "Beauty", "Delhi"), ("BrightKids Academy", "Education", "Chennai"),
    ("AutoCare Pro", "Automotive", "Ahmedabad"), ("Sunrise Eye Hospital", "Healthcare", "Jaipur"),
    ("The Coffee Collective", "Cafe", "Kochi"), ("LegalEase Associates", "Legal", "Kolkata"),
    ("PetPals Veterinary", "Veterinary", "Indore"), ("CraftWood Interiors", "Interior Design", "Surat"),
    ("Heritage Stay Homestay", "Hospitality", "Udaipur"), ("QuickFix Electricals", "Home Services", "Nagpur"),
    ("Zen Yoga Shala", "Wellness", "Rishikesh"), ("MediPlus Pharmacy", "Pharmacy", "Lucknow"),
    ("StyleStreet Boutique", "Retail", "Chandigarh"), ("CloudNine IVF Centre", "Healthcare", "Pune"),
    ("GreenLeaf Organics", "Grocery", "Mysuru"), ("PixelPerfect Studio", "Photography", "Goa"),
    ("SafeHands Physiotherapy", "Healthcare", "Nashik"), ("BookWorm Library Cafe", "Cafe", "Bhopal"),
    ("SkyHigh Travels", "Travel", "Vadodara"), ("IronCore Constructions", "Construction", "Coimbatore"),
]

FIRST = ["Rahul", "Neha", "Vikram", "Ananya", "Arjun", "Meera", "Karan", "Isha", "Dev", "Pooja", "Sanjay", "Tara", "Farhan", "Lakshmi", "John", "Simran"]
LAST = ["Sharma", "Patel", "Reddy", "Gupta", "Khan", "Das", "Joshi", "Menon", "Singh", "Kapoor", "Fernandes", "Bose"]

REVIEW_TEXT = [
    (5, "Absolutely wonderful experience. The staff were friendly and very professional. Highly recommend!", "en"),
    (5, "Best in the city! Quick service and great value for money.", "en"),
    (4, "Good service overall, a little wait time but worth it.", "en"),
    (5, "बहुत अच्छी सेवा, स्टाफ बहुत मददगार है।", "hi"),
    (3, "Service was okay. Nothing special, pricing could be clearer.", "en"),
    (2, "Waited over 40 minutes even with an appointment. Not happy with the delay.", "en"),
    (1, "Very rude behaviour at the front desk and nobody called me back. Terrible experience.", "en"),
    (4, "Clean place, polite team. Parking is a bit difficult.", "en"),
    (5, "They solved my problem in one visit. Thank you so much!", "en"),
    (2, "The quality has dropped compared to last year. Disappointed.", "en"),
]

# What customers type on Google before the profile shows up (Business Profile "search keywords")
SEARCHES = ["{i} near me", "{i} in {c}", "best {i} in {c}", "{i}", "{n}", "top {i} near me", "{c} {i}", "{i} open now",
            "affordable {i} near me", "{i} near me open today", "{i} reviews", "good {i} in {c}", "{i} contact number", "{i} timings"]
AREAS = ["Station Road", "Main Market", "MG Road", "Sector 17", "Link Road", "Gandhi Nagar", "Ring Road", "Civil Lines"]
RIVAL_PREFIX = ["Royal", "City", "Prime", "Sunrise", "Elite", "Urban", "Shree", "Galaxy", "Classic", "Metro", "Lotus", "Apex"]
KEYWORDS = ["{i} near me", "best {i} in {c}", "{i} {c}", "affordable {i}", "top rated {i}", "{i} open now"]
PLANS = ["Starter", "Growth", "Pro", "Agency"]


def seed_insights(db: Session, c: Client) -> None:
    """Sample search keywords, competitors and a review link for one demo client. Uses its own random stream
    so the rest of the demo data stays identical to earlier versions."""
    r = random.Random(c.id * 7919)
    today = date.today()
    end = today.replace(day=1) - timedelta(days=1)
    start = (end.replace(day=1) - timedelta(days=62)).replace(day=1)
    ind, city = c.industry.lower(), c.city.lower()
    top = r.randint(120, 420)
    for k, tpl in enumerate(SEARCHES):
        n = round(top * (0.82 ** k) * (0.85 + r.random() * 0.3))
        db.add(SearchKeyword(tenant_id=c.tenant_id, client_id=c.id, keyword=tpl.format(i=ind, c=city, n=c.company_name.lower()),
                             impressions=max(n, 15), below_threshold=n < 15, period_start=start, period_end=end, is_sample=True))
    for k, name in enumerate(r.sample(RIVAL_PREFIX, 7)):
        km = round(0.4 + r.random() * 4.4, 1) if k < 3 else round(5.5 + r.random() * 9, 1)  # 3 local, 4 in the surrounding area
        db.add(Competitor(tenant_id=c.tenant_id, client_id=c.id, name=f"{name} {c.industry.title()}", rating=round(3.7 + r.random() * 1.2, 1),
                          review_count=r.randint(25, 1100), address=f"Shop {r.randint(1, 60)}, {r.choice(AREAS)}, {c.city}", distance_km=km,
                          is_sample=True))
    value = r.randint(40, 60)  # two weeks of daily scores for the "Growth in Marketing Score" chart
    for d in range(14, 0, -1):
        value = max(20, min(95, value + r.choice([-2, -1, 0, 1, 1, 2, 3])))
        db.add(ScoreSnapshot(tenant_id=c.tenant_id, client_id=c.id, date=today - timedelta(days=d), value=value))
    if c.gmb and not c.gmb.review_uri:
        c.gmb.review_uri = f"https://search.google.com/local/writereview?placeid=demo-{c.id}"


def seed_plans(db: Session, clients: list[Client], when: date) -> None:
    """Sample My Plan purchases so the web Payments page and log-in pop-up show every case: plans running (green),
    one ending within days and one that has expired (red), and a failed attempt. Smile Dental and GlowUp keep no
    plan: the app's My Plan screens start from "not activated"."""
    from .plans import PLAN, add_months
    cases = [  # (plan, days since it started, payment status)
        ("pro_12", 200, "paid"), ("pro_24", 40, "paid"), ("social_monthly", 27, "paid"), ("pro_12", 377, "paid"),
        ("social_monthly", 3, "paid"), ("pro_36", 2, "failed"),
    ]
    for c, (key, ago, status) in zip(clients, cases):
        start = when - timedelta(days=ago)
        end = add_months(start, PLAN[key]["months"]) - timedelta(days=1)
        paid_at = datetime.combine(start, datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=11)
        db.add(PlanPayment(tenant_id=c.tenant_id, client_id=c.id, plan_key=key, amount=PLAN[key]["amount"], list_amount=PLAN[key]["amount"],
                           status=status, provider="demo", payment_ref=f"demo_pay_{c.id}" if status == "paid" else "",
                           period_start=start if status == "paid" else None, period_end=end if status == "paid" else None,
                           created_at=paid_at, paid_at=paid_at if status == "paid" else None))
        if status == "paid":
            c.plan_key, c.plan_until = key, end


def demo_google_profile(c: Client) -> dict:
    """Manage Google Profile sample: a description, the category and the hours from the owner's recording
    (Mon–Sat 10 AM–7 PM, Sunday 9 AM–5 PM). No randomness, so the rest of the demo data stays the same."""
    day = {"state": "open", "open": "10:00", "close": "19:00"}
    return {
        "description": f"{c.company_name} is a trusted {c.industry.lower()} in {c.city}. We look after every customer personally, "
                       "with experienced staff, clear prices and a welcoming place to visit.",
        "primary_category": {"name": c.industry, "id": ""}, "additional_categories": [],
        "hours": {**{d: dict(day) for d in ("MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY")},
                  "SUNDAY": {"state": "open", "open": "09:00", "close": "17:00"}},
    }


def seed(db: Session) -> None:
    r = random.Random(42)
    now = datetime.now(timezone.utc)
    today = date.today()

    tenant = Tenant(name="Green Media Technology")
    db.add(tenant)
    db.flush()
    ensure_default_roles(db, tenant.id)

    pw = hash_password(DEMO_PASSWORD)
    users = {role: User(tenant_id=tenant.id, name=n, email=e, password_hash=pw, role=role, phone=DEMO_PHONES[role]) for n, e, role in USERS}
    db.add_all(users.values())
    db.flush()
    managers = [users["account_manager"].id, users["admin"].id]

    for i, (name, industry, city) in enumerate(BUSINESSES):
        slug = re.sub(r"[^a-z0-9]+", "", name.lower())
        plan = PLANS[i % 4]
        services = ["GMB Management", "Review Management"]
        if plan != "Starter":
            services.append("Social Media")
        if plan in ("Pro", "Agency"):
            services += ["SEO", "Monthly Reports"]
        c = Client(
            tenant_id=tenant.id, company_name=name, website=f"https://www.{slug}.in", industry=industry, city=city,
            status="onboarding" if i == 5 else "paused" if i == 13 else "active", plan=plan, services=services,
            account_manager_id=managers[i % 2],
            brand_voice={
                "tone": r.choice(["Warm and professional", "Friendly and upbeat", "Premium and concise", "Caring and reassuring"]),
                "preferred_phrases": ["Thank you for choosing us", f"your trusted {industry.lower()} in {city}"],
                "prohibited_claims": ["guaranteed results", "best in the world", "cheapest"],
                "cta_style": r.choice(["Call us", "Book online", "Visit us today", "WhatsApp us"]),
                "languages": ["en", "hi"],
                "escalation_rule": "Ratings of 2 or less go to the account manager before any reply is published.",
            },
            auto_publish={},
        )
        db.add(c)
        db.flush()
        db.add(ClientContact(tenant_id=tenant.id, client_id=c.id, name=f"{r.choice(FIRST)} {r.choice(LAST)}", email=f"owner@{slug}.in", phone=f"+91 9{r.randint(100000000, 999999999)}", designation="Owner"))
        db.add(GmbAccount(tenant_id=tenant.id, client_id=c.id, location_id=f"locations/{r.randint(10**9, 9 * 10**9)}", status="disconnected" if i == 5 else "connected",
                          last_sync=None if i == 5 else now, rating=round(3.6 + r.random() * 1.3, 1), review_count=r.randint(40, 900),
                          profile=demo_google_profile(c)))
        for p in ["facebook", "instagram", "linkedin"][: 1 if plan == "Starter" else 3]:
            db.add(SocialAccount(tenant_id=tenant.id, client_id=c.id, platform=p, handle=f"@{slug}", status="expired" if (i == 7 and p == "instagram") else "connected"))

        for k in range(r.randint(3, 7)):
            rating, text, lang = r.choice(REVIEW_TEXT)
            age = r.randint(0, 20)
            replied = age > 6 and r.random() > 0.3
            db.add(Review(
                tenant_id=tenant.id, client_id=c.id, external_review_id=f"demo_{c.id}_{k}", author=f"{r.choice(FIRST)} {r.choice(LAST)[0]}.",
                rating=rating, text=text, language=lang, sentiment=detect_sentiment(text, rating), created_at=now - timedelta(days=age),
                reply_status="published" if replied else "new", reply=f"Thank you for your feedback, we truly appreciate it! — {name}" if replied else None,
                published_at=now - timedelta(days=age - 1) if replied else None,
                approved_at=now - timedelta(days=age - 1) if replied else None, approved_by=users["account_manager"].id if replied else None,
            ))

        ind = industry.lower()
        for k, tpl in enumerate(KEYWORDS[: r.randint(3, 6)]):
            prev = r.randint(3, 40)
            db.add(Keyword(tenant_id=tenant.id, client_id=c.id, keyword=tpl.format(i=ind, c=city.lower()), target_url=c.website + (f"/{ind.replace(' ', '-')}" if k else ""),
                           location=city, previous_rank=prev, current_rank=max(1, prev + r.randint(-8, 5)), volume=r.randint(90, 6000)))

        scale = 0.5 + r.random() * 2
        for d in range(90):
            day = today - timedelta(days=89 - d)
            trend = 1 + d / 300
            wk = [1, 1.05, 1.1, 1.05, 1.2, 0.9, 0.8][day.weekday()]
            v = lambda base: round(base * scale * trend * wk * (0.8 + r.random() * 0.4))  # noqa: E731
            db.add(MetricDaily(tenant_id=tenant.id, client_id=c.id, date=day, gmb_views=v(180), gmb_calls=v(6), gmb_directions=v(9), web_clicks=v(14),
                               organic_sessions=v(120), social_reach=v(900), engagement=v(60), leads=v(3)))
        if i < 3:
            # a year more for the first businesses, so the app's 6 / 12-month report charts have history; its own random
            # stream keeps everything seeded after it unchanged
            rh = random.Random(1000 + i)
            for d in range(90, 395):
                day = today - timedelta(days=d)
                season = 0.75 + 0.2 * math.sin(d / 58)
                wk = [1, 1.05, 1.1, 1.05, 1.2, 0.9, 0.8][day.weekday()]
                v = lambda base: round(base * scale * season * wk * (0.8 + rh.random() * 0.4))  # noqa: E731
                db.add(MetricDaily(tenant_id=tenant.id, client_id=c.id, date=day, gmb_views=v(180), gmb_calls=v(6), gmb_directions=v(9),
                                   web_clicks=v(14), organic_sessions=v(120), social_reach=v(900), engagement=v(60), leads=v(3)))
            # weekly Business Score points (Mondays before this week) for the "Growth in Score" chart
            monday = today - timedelta(days=today.weekday())
            for w in range(3, 55):  # the last two weeks get daily points elsewhere in the seed
                db.add(ScoreSnapshot(tenant_id=tenant.id, client_id=c.id, date=monday - timedelta(weeks=w),
                                     value=max(20, min(95, round(62 - w * 0.35 + 6 * math.sin(w / 5) + rh.randint(-3, 3))))))

        if i < 12:
            titles = [("Publish weekly GMB offer post", "content"), ("Fix missing meta descriptions", "seo"), ("Design Diwali campaign creative", "designer"),
                      ("Respond to negative review escalation", "account_manager"), ("Update service pages with FAQs", "seo"), ("Prepare monthly report", "account_manager")]
            title, role = r.choice(titles)
            db.add(Task(tenant_id=tenant.id, client_id=c.id, assigned_to=users[role].id, title=title, priority=r.choice(["low", "medium", "high"]),
                        due_date=today + timedelta(days=r.randint(-2, 10)), status=r.choice(["todo", "in_progress", "review", "done"])))

        if i < 8:
            topic = r.choice(["Festive season offer", "Meet our team", "Customer success story", "New service launch", "Weekend special"])
            when = (now + timedelta(days=r.randint(1, 12))).replace(hour=10 + r.randint(0, 8), minute=0, second=0, microsecond=0)
            cta = c.brand_voice["cta_style"]
            item = ContentItem(tenant_id=tenant.id, client_id=c.id, topic=topic, content_type=r.choice(["post", "offer", "update"]),
                               master_copy=f"Something special is coming to {name} in {city}! {cta} to know more.",
                               hashtags=[f"#{city}", f"#{industry.replace(' ', '')}", "#LocalBusiness"],
                               status=r.choice(["draft", "in_review", "scheduled", "scheduled", "published"]), scheduled_at=when, created_by=users["content"].id)
            for p in ["gmb"] + ["facebook", "instagram", "linkedin"][: 1 if plan == "Starter" else 3]:
                item.variants.append(ContentVariant(platform=p, copy=f"Something special is coming to {name}! {cta}.", format=PLATFORM_FORMAT[p]))
            if item.status in ("scheduled", "published"):
                item.approved_at, item.approved_by = now, users["account_manager"].id
            if item.status == "published":  # went out in the past, on every platform
                item.scheduled_at = item.published_at = when - timedelta(days=14)
                item.attempts = 1
                for v in item.variants:
                    v.status, v.published_at, v.external_post_id = "published", item.published_at, f"{v.platform}_demo{c.id}"
            db.add(item)

    db.flush()
    for c in db.scalars(select(Client)):
        seed_insights(db, c)
    smile = db.scalar(select(Client).where(Client.company_name == "Smile Dental Studio"))
    users["client"].client_id = smile.id
    # The same owner also runs a salon: one phone number, two businesses → the app's "Select profile" screen
    glowup = db.scalar(select(Client).where(Client.company_name == "GlowUp Salon & Spa"))
    db.add(User(tenant_id=tenant.id, name="Dr. Anjali Rao", email="anjali@glowupsalon.in", password_hash=pw, role="client",
                client_id=glowup.id, phone=DEMO_PHONES["client"]))
    seed_plans(db, [c for c in db.scalars(select(Client).order_by(Client.id)) if c.id not in (smile.id, glowup.id)], date.today())
    db.commit()


def init_db(seed_if_empty: bool = True) -> None:
    Base.metadata.create_all(engine)
    add_missing_columns(engine)  # older databases: add columns introduced since they were created
    with SessionLocal() as db:  # databases from before the roles table: give every tenant the built-in roles
        for tid in db.scalars(select(Tenant.id)):
            ensure_default_roles(db, tid)
        db.commit()
    if seed_if_empty:
        with SessionLocal() as db:  # demo databases from before the owner home screen: (re)fill its sample data
            for c in db.scalars(select(Client)):
                if not settings.seed_demo or (c.gmb and c.gmb.is_live):
                    continue
                if db.scalar(select(func.count()).select_from(ScoreSnapshot).where(ScoreSnapshot.client_id == c.id)):
                    continue
                real = db.scalar(select(func.count()).select_from(Competitor).where(Competitor.client_id == c.id, Competitor.is_sample.is_(False)))
                if real or db.scalar(select(func.count()).select_from(SearchKeyword).where(SearchKeyword.client_id == c.id,
                                                                                         SearchKeyword.is_sample.is_(False))):
                    continue  # the agency already entered real data for this client
                db.execute(delete(Competitor).where(Competitor.client_id == c.id))
                db.execute(delete(SearchKeyword).where(SearchKeyword.client_id == c.id))
                seed_insights(db, c)
            db.commit()
        with SessionLocal() as db:
            if not db.scalar(select(func.count()).select_from(Tenant)):
                seed(db)


if __name__ == "__main__":
    if "--reset" in sys.argv:
        Base.metadata.drop_all(engine)
    init_db()
    print(f"Seeded. Sign in with any demo user and password '{DEMO_PASSWORD}'.")
