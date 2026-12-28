"""Replies of real shops: read, compared among themselves and answered, but never by itself."""

# ruff: noqa: F401, F811 (`web` is a fixture)

import json

import pytest
from test_tasks import CARD, web

from dubash.clock import to_text

NOTHING = dict.fromkeys(
    (
        "price_rupees total_rupees quantity delivery_date gst gst_percent gst_bill delivery"
        " delivery_rupees warranty_months brand"
    ).split()
)


@pytest.fixture
def shops(web, db):
    """A job with two real shops from the web."""
    page = "https://shop.example"
    found = [
        {"name": "Sri Chairs", "phone": "+919845012345", "area": "Jaipur", "source": page},
        {"name": "Royal", "phone": "+917971405450", "area": "Jaipur", "source": page},
    ]
    task = web.post("/api/tasks", json={**CARD, "shops": found}).json()["id"]
    ids = [row["id"] for row in db.execute("SELECT id FROM shops ORDER BY position")]
    return task, ids


def reads(web, **values):
    web.llm.answer = lambda messages, **options: json.dumps({**NOTHING, **values})


def test_a_reply_becomes_a_quote_and_a_next_message(web, db, shops):
    task, [first, second] = shops
    reads(web, price_rupees=620, gst="extra")
    [quote] = web.post(f"/api/shops/{first}/reply", json={"text": "620 + GST per pc"}).json()
    assert quote["price_paise"] == 62000 and quote["all_in_paise"] == 73160
    assert "if delivery is included" in quote["next_message"]
    assert quote["next_whatsapp"].startswith("https://wa.me/919845012345?text=Thank")
    reads(web, delivery="included", delivery_date="2026-12-30")
    words = "delivery free, 30 december tak"
    [quote] = web.post(f"/api/shops/{first}/reply", json={"text": words}).json()
    assert quote["price_paise"] == 62000 and quote["terms"]["delivery"] == "included"
    assert "one single order" in quote["next_message"] and "last price" in quote["next_message"]
    # Another real shop is cheaper, which is a true reason.
    reads(web, price_rupees=600, gst="included", delivery="included", delivery_date="2026-12-29")
    words = "600 with gst and delivery, 29 dec"
    quotes = web.post(f"/api/shops/{second}/reply", json={"text": words}).json()
    assert [one["shop"] for one in quotes] == ["Royal", "Sri Chairs"]
    assert "Another shop gave me ₹600" in quotes[1]["next_message"]
    assert "Royal" not in quotes[1]["next_message"] and quotes[0]["next_whatsapp"] is None
    # The highest price is in no message, and the practice offers do not know of the quotes.
    # An id is random, and can hold these three digits by chance.
    shown = json.dumps([{**quote, "shop_id": ""} for quote in quotes])
    assert "700" not in shown
    shown = web.get(f"/api/tasks/{task}").json()
    assert shown["real_quotes"] == quotes and shown["good_offers"] == []
    assert "600 rupees" not in shown["enquiry"]


def test_an_amount_that_the_shop_did_not_write_is_not_kept(web, shops):
    _, [first, _] = shops
    reads(web, price_rupees=500, warranty_months=12, gst_bill="yes", delivery="included")
    reply = web.post(f"/api/shops/{first}/reply", json={"text": "Yes available, call me"})
    assert reply.status_code == 422 and "no price" in reply.json()["detail"]


def test_a_total_and_a_short_stock(web, shops):
    _, [first, _] = shops
    reads(web, total_rupees=30000, quantity=30, delivery_date="2026-12-29")
    text = {"text": "Total 30000, only 30 pcs in stock, 29 dec"}
    [quote] = web.post(f"/api/shops/{first}/reply", json=text).json()
    assert quote["price_paise"] == 60000 and quote["missing"][0] == "has only 30 of 50"
    assert "before I pay" in quote["go_ahead"]


def test_what_the_model_misses_is_read_by_code(web, shops):
    """From two live jobs: no price, no day, and "does not deliver" for free delivery."""
    _, [first, _] = shops
    reads(web, gst="extra", delivery="none")
    words = "Sir 580 per piece, GST extra 18%, delivery free, 30 December tak mil jayega"
    [quote] = web.post(f"/api/shops/{first}/reply", json={"text": words}).json()
    assert quote["price_paise"] == 58000 and quote["all_in_paise"] == 68440
    assert quote["terms"]["delivery"] == "included" and quote["delivery_date"] == "2026-12-30"
