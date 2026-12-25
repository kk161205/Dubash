"""The words that must come first: Dubash is an AI, and the conversation is recorded."""

import re
import sqlite3

SAYS_AI = re.compile(r"\bAI\b|ए\.?\s?आई|एआई|artificial|assistant|असिस्टेंट", re.IGNORECASE)
# Even a slow voice says this many words in a second.
SLOW_WORDS_PER_SECOND = 2.2


def gives_notice(texts: list[str]) -> bool:
    """Someone who hears these words knows that it is an AI and that it records."""
    said = " ".join(texts)
    return bool(SAYS_AI.search(said) and re.search(r"record|रिकॉर्ड|रिकार्ड", said, re.IGNORECASE))


def notice_words(greeting: str) -> list[str]:
    """The first sentence of the greeting holds the whole notice."""
    return re.split(r"(?<=[।.?!])\s", greeting)[0].split()


def notice_ms(greeting: str) -> int:
    """How long the greeting must play until the notice has surely been said."""
    return int(len(notice_words(greeting)) / SLOW_WORDS_PER_SECOND * 1000)


def set_notice(db: sqlite3.Connection, conversation: str, heard: bool) -> None:
    """While the notice is missing, every tool reply orders Dubash to say it."""
    if heard:
        db.execute("DELETE FROM missed_notices WHERE conversation_id = ?", (conversation,))
    else:
        db.execute("INSERT OR IGNORE INTO missed_notices VALUES (?)", (conversation,))


def missed_notice(db: sqlite3.Connection, conversation: str) -> bool:
    query = "SELECT 1 FROM missed_notices WHERE conversation_id = ?"
    return db.execute(query, (conversation,)).fetchone() is not None
