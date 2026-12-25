"""Reads a list of suppliers from an Excel or CSV file. Nothing in the file is run."""

import csv
import io
import re
from dataclasses import dataclass

from openpyxl import load_workbook

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 200
# A small file can unpack into a huge one, so the number of cells is limited too.
MAX_COLUMNS = 50

NAME_WORDS = ("supplier", "vendor", "name", "company", "shop", "dealer", "नाम", "दुकान")
LANGUAGE_WORDS = ("language", "lang", "bhasha", "भाषा")
LANGUAGES = {
    "hindi": "Hindi",
    "हिंदी": "Hindi",
    "हिन्दी": "Hindi",
    "hi": "Hindi",
    "english": "English",
    "अंग्रेज़ी": "English",
    "अंग्रेजी": "English",
    "en": "English",
}


class FileProblem(Exception):
    """The file cannot be used. The text is shown to the user."""


@dataclass(frozen=True)
class SupplierRow:
    name: str
    language: str | None
    row: int


def _read_excel(content: bytes) -> list[list[str]]:
    try:
        # data_only gives the values that were saved, never a formula.
        book = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as error:
        raise FileProblem("This does not open as an Excel file.") from error
    try:
        sheet = book.worksheets[0]
        rows = sheet.iter_rows(max_row=MAX_ROWS + 20, max_col=MAX_COLUMNS, values_only=True)
        return [["" if cell is None else str(cell) for cell in row] for row in rows]
    except Exception as error:
        raise FileProblem("This Excel file could not be read.") from error
    finally:
        book.close()


def _read_csv(content: bytes) -> list[list[str]]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise FileProblem("Save the CSV file as UTF-8, then try again.") from error
    try:
        return [row[:MAX_COLUMNS] for row in csv.reader(io.StringIO(text))][: MAX_ROWS + 20]
    except csv.Error as error:
        raise FileProblem("This CSV file could not be read.") from error


def _find_column(heading: list[str], words: tuple[str, ...]) -> int | None:
    for word in words:
        for index, cell in enumerate(heading):
            if word in cell.lower():
                return index
    return None


def read_suppliers(filename: str, content: bytes) -> list[SupplierRow]:
    if len(content) > MAX_BYTES:
        raise FileProblem("The file is larger than 5 MB.")
    if filename.lower().endswith(".xlsx"):
        table = _read_excel(content)
    elif filename.lower().endswith(".csv"):
        table = _read_csv(content)
    else:
        raise FileProblem("Use an .xlsx or .csv file.")
    headings = (
        row for row in range(len(table[:20])) if _find_column(table[row], NAME_WORDS) is not None
    )
    start = next(headings, None)
    if start is None:
        raise FileProblem("No column looks like supplier names. Give one the heading “Name”.")
    heading = table[start]
    name_at = _find_column(heading, NAME_WORDS)
    language_at = _find_column(heading, LANGUAGE_WORDS)
    found = []
    for number, cells in enumerate(table[start + 1 :], start=start + 2):
        name = re.sub(r"\s+", " ", cells[name_at]).strip()[:80] if name_at < len(cells) else ""
        if not name:
            continue
        language = (
            cells[language_at] if language_at is not None and language_at < len(cells) else ""
        )
        found.append(SupplierRow(name, LANGUAGES.get(language.strip().lower()), number))
    if not found:
        raise FileProblem("The file has no suppliers in it.")
    return found[:MAX_ROWS]
