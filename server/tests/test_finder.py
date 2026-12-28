"""Finding suppliers on the web. The search and the model are replaced by fakes."""

# ruff: noqa: F401, F811 (`web` is a fixture)

import json
import urllib.error

import pytest
from pydantic import SecretStr
from test_tasks import web

from dubash.finder.suppliers import find_suppliers, numbers_in
from dubash.finder.web import Page, SearchFailed, WebSearch

PAGE = Page(
    "https://www.sharmafurniture.in/contact",
    "Sharma Furniture, plastic chairs in Jaipur",
    "Sharma Furniture. Rated 4.4. 12 MI Road, Jaipur 302001. Call 98290-12345. "
    "We deliver to Pune. Website by Web Makers, 98111 22334. GST 08ABCDE1234F1Z5.",
)
ADDRESS = "12 MI Road, Jaipur 302001"


class Pages:
    def __init__(self, *pages):
        self.found, self.asked = pages, []
        self.homes, self.read_too = [], []

    def pages(self, words):
        self.asked.append(words)
        return list(self.found)

    def read(self, addresses):
        self.read_too += addresses
        return [page for page in self.homes if page.address in addresses]


class Reads:
    def __init__(self, *suppliers):
        self.suppliers = suppliers

    def answer(self, messages, **options):
        self.messages = messages
        return json.dumps({"sites": self.suppliers})


def said(site="sharmafurniture.in", name="Sharma Furniture", **more):
    return {
        "site": site,
        "own_site": True,
        "name": name,
        "offers": True,
        "proof": "plastic chairs",
        "address": ADDRESS,
        "number": "A",
        "in_area": True,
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
    assert list(numbers_in(text)) == phones


def test_each_supplier_has_a_number_that_was_printed_and_its_source():
    llm = Reads(said(known_for="Rated 4.4"))
    search = Pages(PAGE)
    (found,) = find_suppliers(search, llm, "plastic chairs", "Jaipur")
    assert found.as_json() == {
        "name": "Sharma Furniture",
        "phone": "+919829012345",
        "area": ADDRESS,
        "known_for": "Rated 4.4",
        "source": "https://www.sharmafurniture.in/contact",
        "site": "sharmafurniture.in",
    }
    assert "Jaipur" in search.asked[0] and ">>>98290-12345<<<" in llm.messages[1]["content"]


@pytest.mark.parametrize(
    "wrong",
    [
        {"name": "Invented Chairs"},
        {"name": None},
        {"site": "other.in"},
        {"own_site": False},
        {"offers": False},
        {"number": "D"},
        {"number": None},
        {"address": None},
        {"address": "5 Station Road, Jaipur 302006"},
        {"address": "We deliver to Pune"},
        {"address": "12 MI Road, Jaipur 302009"},
        {"address": "14 MI Road, Jaipur 302001"},
    ],
)
def test_what_is_wrong_or_made_up_is_left_out(wrong):
    assert find_suppliers(Pages(PAGE), Reads(said(**wrong)), "plastic chairs", "Jaipur") == []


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
    web.app.state.llm = Reads(said())
    wanted = {"item": "plastic chairs", "place": "Jaipur"}
    assert web.post("/api/suppliers", json=wanted).json()[0]["phone"] == "+919829012345"

    class Down:
        def pages(self, words):
            raise SearchFailed("The web search did not work.")

    web.app.state.search = Down()
    reply = web.post("/api/suppliers", json=wanted)
    assert reply.status_code == 502 and "did not work" in reply.json()["detail"]


def test_directories_are_never_read():
    page = Page("https://dir.indiamart.com/x", "Chairs", "Sharma Furniture. 98290-12345. Jaipur")
    assert find_suppliers(Pages(page), None, "plastic chairs", "Jaipur") == []


def test_both_names_of_a_town_count_and_the_named_area_comes_first():
    far = Page("https://far.in", "Far Chairs", "Far chairs, Hebbal, Bangalore 560024. 9829012345")
    near = Page(
        "https://near.in", "Near Chairs", "Near Chairs, Indiranagar, Bengaluru 560038. 9829054321"
    )
    llm = Reads(
        said(
            "far.in",
            "Far Chairs",
            address="Hebbal, Bangalore 560024",
            in_area=False,
            proof="Far Chairs",
        ),
        said(
            "near.in", "Near Chairs", address="Indiranagar, Bengaluru 560038", proof="Near Chairs"
        ),
    )
    search = Pages(far, near)
    found = find_suppliers(search, llm, "chairs", "Indiranagar, Bengaluru")
    assert [one.name for one in found] == ["Near Chairs", "Far Chairs"]
    assert "Indiranagar" in search.asked[0] and "Indiranagar" not in search.asked[1]


def test_a_maker_is_not_a_repairer():
    llm = Reads(said())
    assert not find_suppliers(Pages(PAGE), llm, "ceiling fan", "Jaipur", repair=True)
    assert "only makes or sells" in llm.messages[0]["content"]


def test_the_number_itself_is_as_good_as_its_letter():
    llm = Reads(said(number="9829012345"))
    assert find_suppliers(Pages(PAGE), llm, "chairs", "Jaipur")[0].phone == "+919829012345"
    llm = Reads(said(number="+91 98290 99999"))
    assert find_suppliers(Pages(PAGE), llm, "chairs", "Jaipur") == []


def test_a_list_of_dealers_is_not_a_supplier():
    page = Page("https://a.in", "Top 7 dealers in Jaipur", PAGE.text)
    assert find_suppliers(Pages(page), None, "chairs", "Jaipur") == []


def test_a_broken_answer_is_asked_once_more():
    class Breaks(Reads):
        asked = 0

        def answer(self, messages, **options):
            self.asked += 1
            return super().answer(messages) if self.asked > 1 else '{"sites": [\n\n\n'

    llm = Breaks(said())
    assert len(find_suppliers(Pages(PAGE), llm, "chairs", "Jaipur")) == 1 and llm.asked == 2

    class Broken(Reads):
        def answer(self, messages, **options):
            return "no"

    with pytest.raises(SearchFailed, match="could not be read"):
        find_suppliers(Pages(PAGE), Broken(), "chairs", "Jaipur")


def test_many_sites_are_read_in_small_groups():
    pages = [Page(f"https://s{at}.in", "Chairs", f"Call 98290123{at:02}") for at in range(20)]
    asked = []

    class Counts(Reads):
        def answer(self, messages, **options):
            asked.append(messages[1]["content"].count("Title:"))
            return super().answer(messages)

    find_suppliers(Pages(*pages), Counts(), "chairs", "Jaipur")
    # The model said nothing about any of them, so each group is asked once more.
    assert sorted(asked) == [6, 6, 7, 7, 7, 7]


def test_a_changed_word_in_the_address_is_forgiven():
    llm = Reads(said(address="Shop 12, MI Road, Jaipur 302001"))
    assert len(find_suppliers(Pages(PAGE), llm, "plastic chairs", "Jaipur")) == 1


@pytest.mark.parametrize(
    ("proof", "found"),
    [("ceiling fan repair", 1), (None, 0), ("fan repair at home", 0), ("AC repair", 0)],
)
def test_the_site_itself_must_name_the_thing(proof, found):
    text = f"AC repair in Jaipur. {'We come fast. ' * 40} Also ceiling fan repair. " + PAGE.text
    page = Page("https://a.in", "Sharma Furniture AC repair", text)
    llm = Reads(said("a.in", proof=proof))
    assert len(find_suppliers(Pages(page), llm, "ceiling fan", "Jaipur", repair=True)) == found


def test_a_missing_address_is_looked_up_on_the_home_page():
    search = Pages(
        Page("https://www.a.in/chairs", "Sharma Furniture plastic chairs", "Call 9829012345"), PAGE
    )
    search.homes = [Page("https://a.in/", "", f"Sharma Furniture, {ADDRESS}")]
    found = find_suppliers(search, Reads(said("a.in")), "plastic chairs", "Jaipur")
    # The other site showed its address already, so it is not read again.
    assert search.read_too == ["https://a.in/"]
    assert [one.site for one in found] == ["a.in"]


def test_a_page_that_cannot_be_read_is_no_problem():
    def broken(*asked):
        raise TimeoutError

    assert WebSearch(ask=broken).read(["https://a.in/"]) == []
    assert WebSearch(ask=broken).read([]) == []


def test_a_skipped_site_is_asked_about_again_and_the_best_match_comes_first():
    text = "Sharma Furniture. {} 12 MI Road, Jaipur 302001. Call 98290123{}"
    pages = [
        Page("https://one.in", "Hospital chairs", text.format("Beds.", 11)),
        Page("https://two.in", "Plastic chairs", text.format("Moulded.", 22)),
    ]

    class Skips(Reads):
        asked = 0

        def answer(self, messages, **options):
            self.asked += 1
            self.suppliers = [said("one.in" if self.asked == 1 else "two.in", proof=None)]
            return super().answer(messages)

    llm = Skips()
    found = find_suppliers(Pages(*pages), llm, "plastic chairs", "Jaipur")
    assert [one.site for one in found] == ["two.in", "one.in"]
    assert "two.in" in llm.messages[1]["content"] and "one.in" not in llm.messages[1]["content"]


@pytest.mark.parametrize(("others", "found"), [(3, ["a.in", "b.in", "c.in"]), (2, ["office.in"])])
def test_shops_without_the_very_thing_only_fill_a_short_list(others, found):
    def shop(site, title, last):
        text = f"Sharma Furniture. 12 MI Road, Jaipur 302001. Call 982901231{last}"
        return Page(f"https://{site}", title, text)

    sites = ["a.in", "b.in", "c.in"][:others]
    pages = [shop("office.in", "Office chairs", 9)]
    pages += [shop(site, "Plastic chairs", at) for at, site in enumerate(sites)]
    llm = Reads(*(said(site, proof=None) for site in ["office.in", *sites]))
    shops = [one.site for one in find_suppliers(Pages(*pages), llm, "plastic chairs", "Jaipur")]
    assert shops == (found if others == 3 else sites + found)


def test_a_short_list_is_searched_once_more_with_other_words():
    other = Page(
        "https://guptachairs.in/",
        "Gupta Chairs, plastic chairs in Jaipur",
        "Gupta Chairs. 5 Station Road, Jaipur 302006. Call 98290-54321.",
    )

    class Later(Pages):
        def pages(self, words):
            super().pages(words)
            return [PAGE, other] if "showroom" in words else [PAGE]

    second = said("guptachairs.in", "Gupta Chairs", address="5 Station Road, Jaipur 302006")
    search = Later()
    found = find_suppliers(search, Reads(said(), second), "plastic chairs", "Jaipur")
    assert [one.name for one in found] == ["Sharma Furniture", "Gupta Chairs"]
    assert len(search.asked) == 4 and all("Jaipur" in words for words in search.asked)


def test_a_second_look_that_fails_keeps_the_first_shops():
    class Once(Pages):
        def pages(self, words):
            if "showroom" in words or "manufacturer" in words:
                raise SearchFailed("limit")
            return super().pages(words)

    found = find_suppliers(Once(PAGE), Reads(said()), "plastic chairs", "Jaipur")
    assert [one.name for one in found] == ["Sharma Furniture"]
