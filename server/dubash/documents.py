"""The only place that calls Sarvam Document AI. It reads a photo or PDF of a bill or quote."""

import html
import io
import re
import time
from collections.abc import Callable

from pypdf import PdfReader
from sarvamai import SarvamAI

from .credits import CreditGuard, document_paise

MAX_BYTES = 5 * 1024 * 1024
MAX_PAGES = 3
MAX_TEXT = 6000
WAIT_SECONDS = 60
LOOK_EVERY_SECONDS = 1.5
DONE = ("completed", "partially_completed")
FAILED = ("failed", "rejected")


class DocumentProblem(Exception):
    """The document cannot be used. The text is shown to the user."""


def look_at(content: bytes) -> tuple[str, int]:
    """The real type and the number of pages, from the content and not from the name."""
    if len(content) > MAX_BYTES:
        raise DocumentProblem("The file is larger than 5 MB.")
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", 1
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", 1
    if not content.startswith(b"%PDF-"):
        raise DocumentProblem("Use a photo (JPG or PNG) or a PDF.")
    try:
        pages = len(PdfReader(io.BytesIO(content)).pages)
    except Exception as error:
        raise DocumentProblem("This PDF does not open. It may have a password.") from error
    if not 1 <= pages <= MAX_PAGES:
        raise DocumentProblem(f"Use a PDF with at most {MAX_PAGES} pages.")
    return "application/pdf", pages


def plain(text: str) -> str:
    """Tables come back as HTML. Keep one line for each row."""
    text = re.sub(r"</t[dh]>\s*<t[dh][^>]*>", " | ", text)
    text = re.sub(r"</tr>|<br\s*/?>", "\n", text)
    return html.unescape(re.sub(r"<[^<>]*>", "", text)).strip()


class SarvamDocuments:
    def __init__(
        self,
        client: SarvamAI,
        guard: CreditGuard,
        wait: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client = client
        self._guard = guard
        self._wait = wait

    def read(self, content: bytes) -> str:
        kind, pages = look_at(content)
        name = {"image/jpeg": "paper.jpg", "image/png": "paper.png"}.get(kind, "paper.pdf")
        with self._guard.paid_request("document-ai", document_paise(pages), f"{pages} pages"):
            job = self._client.doc_ai.parse(
                file=[(name, content, kind)], output_format="md", content_type="mixed"
            )
        for _ in range(int(WAIT_SECONDS / LOOK_EVERY_SECONDS)):
            status = self._client.doc_ai.get_status(job.job_id).status
            if status in DONE:
                break
            if status in FAILED:
                raise DocumentProblem("Sarvam could not read this. Try a sharper photo.")
            self._wait(LOOK_EVERY_SECONDS)
        else:
            raise DocumentProblem("Reading took too long. Try again, or type the request.")
        found = self._client.doc_ai.get_results(job.job_id)
        blocks = [
            plain(block.text or "")
            for document in found.documents
            for page in document.pages or []
            for block in sorted(page.blocks or [], key=lambda one: one.reading_order or 0)
        ]
        text = "\n".join(filter(None, blocks))[:MAX_TEXT]
        if not text:
            raise DocumentProblem("No words were found on it. Try a sharper photo.")
        return text
