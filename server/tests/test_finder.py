"""Finding suppliers on the web. The search and the model are replaced by fakes."""

# ruff: noqa: F401, F811 (`web` is a fixture)

import json
import urllib.error

import pytest
from pydantic import SecretStr
from test_tasks import web

from dubash.finder.suppliers import find_suppliers, pieces_of
from dubash.finder.web import Page, SearchFailed, WebSearch

PAGE = Page(
    "https://www.example.in/jaipur/chairs",
    "Plastic chair dealers in Jaipur",
    "Sharma Furniture, MI Road, Jaipur. Rated 4.4. Call 98290-12345. "
    "Gupta Traders, Pune, 0141 2345678. Order 1234567890, 01/01/2026, GST 08ABCDE1234F1Z5.",
)


class Pages:
    def __init__(self, *pages):
        self.found, self.asked = pages, []

    def pages(self, words):
        self.asked.append(words)
        return list(self.found)


class Reads:
    def __init__(self, *suppliers):
        self.suppliers = suppliers

    def answer(self, messages, **options):
        self.messages = messages
        return json.dumps({"suppliers": self.suppliers})


def said(piece, name, **more):
    return {
        "piece": piece,
        "name": name,
        "area": None,
        "fits": True,
        "near": True,
        "known_for": None,
        **more,
    }


@pytest.mark.parametrize(
    ("text", "phones"),
    [
        ("Call 9829012345 now", ["+919829012345"]),
        ("+91 98290 12345 / +91-98290-54321", ["+919829012345", "+919829054321"]),
        ("Ph: 0141-2345678", ["+911412345678"]),
        ("098290 12345", ["+919829012345"]),
        ("9829012345, 9829012345", ["+919829012345"]),
        ("Order 1234567890 of 2026-12-26 10:00", []),
        ("9999999999", []),
        ("id=9829012345678", []),
        ("98290xxxxx", []),
        ("1800 123 4567", []),
    ],
)
def test_only_phone_numbers_are_taken(text, phones):
    assert [piece.phone for piece in pieces_of([Page("https://a.in", "", text)])] == phones


def test_each_supplier_has_a_number_that_was_printed_and_its_source():
    llm = Reads(said(1, "Sharma Furniture", area="MI Road", known_for="Rated 4.4"))
    search = Pages(PAGE)
    (found,) = find_suppliers(search, llm, "plastic chairs", "Jaipur")
    assert found.as_json() == {
        "name": "Sharma Furniture",
        "phone": "+919829012345",
        "area": "MI Road",
        "known_for": "Rated 4.4",
        "source": "https://www.example.in/jaipur/chairs",
        "site": "example.in",
    }
    assert "Jaipur" in search.asked[0] and ">>>98290-12345<<<" in llm.messages[1]["content"]


def test_what_the_model_makes_up_is_left_out():
    llm = Reads(
        said(1, "Invented Chairs"),
        said(9, "Sharma Furniture"),
        said(2, "Gupta Traders", near=False),
        said(1, "Sharma Furniture", fits=False),
    )
    assert find_suppliers(Pages(PAGE), llm, "plastic chairs", "Jaipur") == []


def test_no_numbers_means_no_model_and_no_cost():
    assert find_suppliers(Pages(Page("https://a.in", "", "none")), None, "chairs", "Pune") == []


def test_the_search_sends_no_account_and_explains_its_limit():
    sent = []

    def ask(body, key):
        sent.append((body, key))
        return {"results": [{"url": "https://a.in", "title": "A", "content": "b"}]}

    assert WebSearch(ask=ask).pages("chairs")[0].title == "A"
    assert sent[0][1] is None and sent[0][0]["country"] == "india"
    WebSearch(SecretStr("k"), ask).pages("chairs")
    assert sent[1][1].get_secret_value() == "k"

    def full(body, key):
        raise urllib.error.HTTPError("https://a.in", 429, "", {}, None)

    with pytest.raises(SearchFailed, match="limit"):
        WebSearch(ask=full).pages("chairs")


def test_the_website_finds_suppliers(web):
    web.app.state.search = Pages(PAGE)
    web.app.state.llm = Reads(said(1, "Sharma Furniture"))
    wanted = {"item": "plastic chairs", "place": "Jaipur"}
    assert web.post("/api/suppliers", json=wanted).json()[0]["phone"] == "+919829012345"

    class Down:
        def pages(self, words):
            raise SearchFailed("The web search did not work.")

    web.app.state.search = Down()
    reply = web.post("/api/suppliers", json=wanted)
    assert reply.status_code == 502 and "did not work" in reply.json()["detail"]


def test_a_directory_is_not_a_supplier():
    page = Page("https://www.dial4trade.com/x", "Dial4Trade", "Dial4Trade. Call 98290-12345.")
    llm = Reads(said(1, "Dial4Trade"))
    assert find_suppliers(Pages(page), llm, "plastic chairs", "Jaipur") == []


def test_the_whole_town_is_searched_when_an_area_has_few():
    llm = Reads(said(1, "Sharma Furniture"))
    search = Pages(PAGE)
    found = find_suppliers(search, llm, "plastic chairs", "Malviya Nagar, Jaipur")
    assert [one.name for one in found] == ["Sharma Furniture"]
    assert "Malviya Nagar" in search.asked[0] and "Malviya Nagar" not in search.asked[-1]
    assert "Jaipur" in search.asked[-1]
