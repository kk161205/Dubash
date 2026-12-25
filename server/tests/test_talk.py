from datetime import date

from dubash.desk.brief import build_brief
from dubash.suppliers.cards import load_card
from dubash.talk import make_example, report


def test_example_task_is_ready_to_use(db, capsys):
    conversation = make_example(db, load_card("supplier_1"), date(2026, 12, 25))
    brief = build_brief(db, conversation)
    assert (brief.item, brief.quantity, brief.needed_by) == ("chairs", 50, "1 January 2027")
    report(db, conversation)
    assert "State: live" in capsys.readouterr().out
