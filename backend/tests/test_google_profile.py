"""Manage Google Profile (mobile app): the listing's details, hours, categories, posts and AI settings."""

import json
from datetime import datetime, timedelta, timezone

from app import content_service
from app import google_profile as gprof
from app.ai_posts import TZ
from app.db import SessionLocal
from app.models import Client, ContentItem

from .conftest import login
from .test_google_client import _client_connect

WEEK = {d: {"state": "open", "open": "10:00", "close": "19:00"} for d in gprof.DAYS[:6]} | {"SUNDAY": {"state": "open", "open": "09:00", "close": "17:00"}}


def test_profile_defaults_hours_and_open_status(client, portal):
    p = client.get("/api/clients/1/google-profile", headers=portal).json()
    assert p["name"] == "Smile Dental Studio" and p["primary_category"]["name"] == "Dental Clinic" and "Smile Dental Studio" in p["description"]
    assert p["hours_summary"] == [{"days": "Mon – Sat", "hours": "10:00 AM – 7:00 PM"}, {"days": "Sunday", "hours": "9:00 AM – 5:00 PM"}]
    assert [t["key"] for t in p["photos"]] == ["ADDITIONAL", "COVER", "INTERIOR", "EXTERIOR"]
    assert set(p["post_counts"]) == {"OFFER", "ALERT", "STANDARD", "EVENT"} and p["branding"] is True
    # "Open now · closes 7:00 PM" and friends, in India time
    monday_noon = datetime(2026, 12, 7, 12, 0, tzinfo=TZ)  # a Monday
    assert gprof.open_status(WEEK, monday_noon) == {"open": True, "text": "Open now · closes 7:00 PM"}
    assert gprof.open_status(WEEK, monday_noon.replace(hour=8))["text"] == "Closed · opens 10:00 AM"
    assert gprof.open_status(WEEK, monday_noon.replace(hour=20))["text"] == "Closed · opens 10:00 AM tomorrow"
    assert gprof.open_status(WEEK | {"TUESDAY": {"state": "closed"}}, monday_noon.replace(hour=20))["text"] == "Closed · opens 10:00 AM Wednesday"
    assert gprof.open_status({**WEEK, "MONDAY": {"state": "24h"}}, monday_noon)["text"] == "Open 24 hours"
    assert gprof.hours_summary({**WEEK, "SUNDAY": {"state": "closed"}})[-1] == {"days": "Sunday", "hours": "Closed"}


def test_owner_edits_the_profile(client, portal):
    patch = lambda body: client.patch("/api/clients/1/google-profile", headers=portal, json=body)  # noqa: E731
    r = patch({"phone": "098765 43210", "description": "Family dental care in Baner.", "opening_date": "2019-04",
               "primary_category": {"name": "Dentist"},
               "additional_categories": [{"name": "Dental clinic"}, {"name": "dental clinic"}, {"name": "Dentist"}, {"name": "Orthodontist"}],
               "hours": {**WEEK, "SUNDAY": {"state": "closed"}, "SATURDAY": {"state": "24h"}},
               "website": "smile.example", "communication_phone": "+91 90000 11111", "branding": False, "reply_sign_off": "Dhanwad from our team"})
    assert r.status_code == 200, r.text
    p = r.json()
    assert (p["phone"], p["description"], p["opening_date"], p["website"]) == ("098765 43210", "Family dental care in Baner.", "2019-04", "https://smile.example")
    # duplicates and the primary category are dropped from the additional ones
    assert [c["name"] for c in p["additional_categories"]] == ["Dental clinic", "Orthodontist"]
    assert p["hours_summary"] == [{"days": "Mon – Fri", "hours": "10:00 AM – 7:00 PM"}, {"days": "Saturday", "hours": "Open 24 hours"},
                                  {"days": "Sunday", "hours": "Closed"}]
    assert p["branding"] is False and p["reply_sign_off"] == "Dhanwad from our team"
    with SessionLocal() as db:
        c = db.get(Client, 1)
        assert c.brand_voice["sign_off"] == "Dhanwad from our team"  # what AI review replies end with
        from app.preference import poster_business
        assert poster_business(c, {"name": "x"})["credit"] is False  # no "Made with Green Media" on posters
    # validation
    assert patch({"hours": {**WEEK, "MONDAY": {"state": "open", "open": "19:00", "close": "10:00"}}}).status_code == 422
    assert patch({"additional_categories": [{"name": f"Cat {i}"} for i in range(10)]}).status_code == 422
    assert patch({"opening_date": "2999-01"}).status_code == 422
    assert patch({"phone": "call me"}).status_code == 422
    assert patch({"unknown": 1}).status_code == 200  # extra keys are ignored
    seo = login(client, "kabir@greenmedia.in")
    assert client.patch("/api/clients/1/google-profile", headers=seo, json={"phone": "9876543210"}).status_code == 403


def test_live_profile_changes_reach_google(client, admin, portal, google):
    _client_connect(client, admin)
    r = client.patch("/api/clients/1/google-profile", headers=portal, json={
        "description": "Gentle dentists in Baner.", "phone": "+91 98765 43210", "hours": WEEK, "opening_date": "2018-06",
        "primary_category": {"name": "Dentist"}})
    assert r.status_code == 200, r.text
    mask, body = google.location_patches[-1]
    assert set(mask.split(",")) == {"profile.description", "phoneNumbers.primaryPhone", "regularHours", "openInfo.openingDate"}
    assert body["profile"]["description"] == "Gentle dentists in Baner." and body["openInfo"]["openingDate"] == {"year": 2018, "month": 6}
    assert body["regularHours"]["periods"][0] == {"openDay": "MONDAY", "openTime": {"hours": 10, "minutes": 0}, "closeDay": "MONDAY",
                                                  "closeTime": {"hours": 19, "minutes": 0}}
    assert "Categories are saved here" in r.json()["notes"][0]  # no Google category id: saved, not sent
    # categories picked from Google's own list (with ids) are sent
    cats = client.get("/api/clients/1/google-profile/categories?q=dent", headers=portal).json()
    assert cats["source"] == "google" and cats["items"][0] == {"name": "Dentist", "id": "categories/gcid:dentist"}
    r = client.patch("/api/clients/1/google-profile", headers=portal, json={"primary_category": cats["items"][0], "additional_categories": [cats["items"][1]]})
    assert r.json()["saved_on_google"] is True
    mask, body = google.location_patches[-1]
    assert mask == "categories" and body["categories"] == {"primaryCategory": {"name": "categories/gcid:dentist"},
                                                           "additionalCategories": [{"name": "categories/gcid:dental_clinic"}]}
    # Google refuses: nothing is saved, the reason reaches the app
    import httpx
    google.fail["https://mybusinessbusinessinformation.googleapis.com/v1/locations/222"] = httpx.Response(
        400, json={"error": {"code": 400, "message": "Invalid phone number", "status": "INVALID_ARGUMENT"}})
    r = client.patch("/api/clients/1/google-profile", headers=portal, json={"phone": "+91 11111 11111"})
    assert r.status_code == 502 and "Invalid phone number" in r.json()["detail"]
    assert client.get("/api/clients/1/google-profile", headers=portal).json()["phone"] == "+91 98765 43210"


def test_rewrite_description_and_builtin_categories(client, portal):
    r = client.post("/api/clients/1/google-profile/rewrite-description", headers=portal, json={"text": "We fix teeth"}).json()
    assert r["source"] == "template" and r["description"].startswith("We fix teeth. Smile Dental Studio is a trusted") and len(r["description"]) <= 750
    assert client.get("/api/clients/1/google-profile", headers=portal).json()["description"] != r["description"]  # not saved by itself
    items = client.get("/api/clients/1/google-profile/categories?q=dent", headers=portal).json()["items"]
    assert [i["name"] for i in items][:2] == ["Dental clinic", "Dentist"] and all(i["id"] == "" for i in items)
    assert client.get("/api/clients/1/google-profile/categories?q=d", headers=portal).json()["items"] == []


def test_posts_offer_event_approval_and_google(client, admin, portal, google):
    _client_connect(client, admin)
    post = lambda body, h=portal: client.post("/api/clients/1/google-profile/posts", headers=h, json=body)  # noqa: E731
    assert post({"type": "OFFER", "text": "20% off all whitening this month"}).status_code == 422  # needs a title
    assert post({"type": "OFFER", "title": "Whitening offer", "text": "20% off all whitening this month"}).status_code == 422  # and dates
    assert post({"type": "EVENT", "title": "Camp", "text": "Free dental camp for kids", "start": "2026-12-10", "end": "2026-12-01"}).status_code == 422
    offer = post({"type": "OFFER", "title": "20% Off whitening", "text": "20% off all whitening this month", "start": "2026-12-01",
                  "end": "2026-12-31", "coupon": "SMILE20", "terms": "New patients only"})
    assert offer.status_code == 201, offer.text
    o = offer.json()
    assert o["type"] == "OFFER" and o["status"] == "scheduled"  # the owner may approve: it goes out
    # staff without approval rights: it waits for approval
    seo = login(client, "kabir@greenmedia.in")
    assert post({"type": "STANDARD", "text": "Open this Sunday till 5 PM"}, seo).json()["status"] == "in_review"
    with SessionLocal() as db:
        db.get(ContentItem, o["id"]).scheduled_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
        assert content_service.publish_due(db)["published"] == 1
    sent = google.posts[-1]
    assert sent["topicType"] == "OFFER" and sent["event"]["title"] == "20% Off whitening"
    assert sent["event"]["schedule"] == {"startDate": {"year": 2026, "month": 12, "day": 1}, "endDate": {"year": 2026, "month": 12, "day": 31}}
    assert sent["offer"] == {"couponCode": "SMILE20", "termsConditions": "New patients only"} and "callToAction" not in sent
    p = client.get("/api/clients/1/google-profile", headers=portal).json()
    mine = next(x for x in p["posts"] if x["id"] == o["id"])
    assert mine["posted"] and mine["coupon"] == "SMILE20" and p["post_counts"]["OFFER"] == 1
    # deleting a published post takes it down on Google too
    assert client.delete(f"/api/clients/1/google-profile/posts/{o['id']}", headers=portal).status_code == 204
    assert google.deleted_posts and google.deleted_posts[-1].endswith("/localPosts/p1")
    assert all(x["id"] != o["id"] for x in client.get("/api/clients/1/google-profile", headers=portal).json()["posts"])
    assert client.delete("/api/clients/1/google-profile/posts/999999", headers=portal).status_code == 404
    assert json.dumps(sent)  # plain JSON, as Google expects
