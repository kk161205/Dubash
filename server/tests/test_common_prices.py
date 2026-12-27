import pytest

from dubash.suppliers import common

ROWS = """item,words,sizes,job,low,high,cheapest,source,date
mixer grinder 750 watt,mixer grinder 750|mixie 750,,buy,2500,3500,1700,https://example.com,2026-12-28
mixer grinder,mixer grinder|mixie,500 600,buy,2000,3500,1400,https://example.com,2026-12-28
tap repair,tap,,repair,200,400,150,https://example.com,2026-12-28
"""


@pytest.fixture(autouse=True)
def table(tmp_path, monkeypatch):
    path = tmp_path / "prices.csv"
    path.write_text(ROWS, encoding="utf-8")
    monkeypatch.setattr(common, "TABLE", path)
    common.rows.cache_clear()
    yield
    common.rows.cache_clear()


@pytest.mark.parametrize(
    ("item", "low"),
    [
        ("mixer grinder", 2000),
        ("A new Mixer Grinder", 2000),
        ("750W mixer grinder", 2500),
        ("one 750 watt mixer grinder", 2500),
        ("mixie", 2000),
        ("a white mixer grinder with three jars", 2000),
        ("500 watt mixer grinder", 2000),
    ],
)
def test_the_same_thing_has_the_same_price_in_other_words(item, low):
    assert common.find("buy", item).low == low


def test_a_detail_picks_the_closer_row():
    assert common.find("buy", "mixer grinder", ["750 watt"]).low == 2500


@pytest.mark.parametrize(
    "item",
    [
        "used mixer grinder",
        "1000 watt mixer grinder",
        "grinder",
        "chair",
        "mixer grinder jar",
        "cover for a mixer grinder",
        "a set of mixer grinders",
    ],
)
def test_the_model_is_asked_when_the_table_may_be_wrong(item):
    assert common.find("buy", item) is None


def test_a_repair_is_not_a_purchase():
    assert common.find("buy", "tap") is None
    assert common.find("repair", "tap repair").high == 400


def test_every_row_of_the_real_table_makes_sense(monkeypatch):
    monkeypatch.undo()
    common.rows.cache_clear()
    for row in common.rows():
        assert row.job in ("buy", "repair"), row
        assert 0 < row.cheapest <= row.low <= row.high, row
        assert all(row.choices), row


@pytest.mark.parametrize(
    ("job", "item", "row"),
    [
        ("buy", "iPhone 16", "iPhone 16"),
        ("buy", "iPhone 16 128GB", "iPhone 16"),
        ("buy", "iPhone 16 Pro", None),
        ("buy", "iPhone 16e", None),
        ("buy", "iPhone 16 cover", None),
        ("buy", "refurbished iPhone 15", None),
        ("buy", "plastic chairs without arms", "plastic chair"),
        ("buy", "1 litre steel water bottles", "steel water bottle"),
        ("buy", "7 kg washing machine", "washing machine"),
        ("buy", "washing machine stand", None),
        ("buy", "laptop bags", None),
        ("buy", "cement mixer", None),
        ("buy", "dozen towels", None),
        ("buy", "1.5 ton split AC", "split air conditioner"),
        ("buy", "cotton t-shirts", "t-shirt"),
        ("repair", "leaking tap in the kitchen", "tap repair (labour)"),
        ("repair", "geyser repair", "geyser repair"),
        ("repair", "ceiling fan", "ceiling fan repair (labour)"),
    ],
)
def test_the_real_table_is_used_only_where_it_fits(monkeypatch, job, item, row):
    monkeypatch.undo()
    common.rows.cache_clear()
    found = common.find(job, item)
    assert (found and found.item) == row


@pytest.mark.parametrize(
    ("job", "item"),
    [("buy", one) for one in ("BLDC ceiling fan", "deep fridge", "window AC", "bucket of paint")]
    + [("repair", one) for one in ("AC repair", "AC gas refill", "laptop fan")],
)
def test_another_kind_of_thing_has_no_row(monkeypatch, job, item):
    monkeypatch.undo()
    common.rows.cache_clear()
    assert common.find(job, item) is None
