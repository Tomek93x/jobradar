import io

import pytest
from pypdf import PdfReader

from jobradar.cv_input import (
    MAX_CV_CHARS,
    MAX_PDF_BYTES,
    MAX_PDF_PAGES,
    MIN_CV_CHARS,
    CvInputError,
    cv_title,
    extract_pdf_text,
    normalize_cv_text,
)
from tests.pdf_factory import make_pdf, pdf_with_content

CV_LINES = [
    "Jan Kowalski - Python Developer",
    "Experience: 3 years of Python, FastAPI, PostgreSQL and Docker.",
    "Built async REST APIs and background jobs with Celery and Redis.",
    "Skills: SQLAlchemy, pytest, CI/CD, Kubernetes basics, AWS.",
    "Education: MSc Computer Science, Warsaw University of Technology.",
]


def test_normalize_cleans_whitespace_and_control_characters() -> None:
    raw = "  Jan\tKowalski \x00\r\n\r\n\r\n\r\nPython " + "x" * MIN_CV_CHARS + "  \r\n"
    text = normalize_cv_text(raw)
    assert text.startswith("Jan Kowalski\n\nPython x")
    assert "\x00" not in text and "\r" not in text and not text.endswith(" ")


def test_normalize_enforces_length_limits() -> None:
    with pytest.raises(CvInputError, match="za krótkie"):
        normalize_cv_text("Python developer")
    with pytest.raises(CvInputError, match="za długie"):
        normalize_cv_text("a" * (MAX_CV_CHARS + 1))
    assert len(normalize_cv_text("a" * MAX_CV_CHARS)) == MAX_CV_CHARS


def test_extract_pdf_text() -> None:
    text = extract_pdf_text(make_pdf(CV_LINES))
    assert "Jan Kowalski - Python Developer" in text
    assert "FastAPI, PostgreSQL and Docker" in text


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"hello, not a pdf" * 20, "To nie jest plik PDF"),
        (b"%PDF-1.4\n" + b"0" * MAX_PDF_BYTES, "za duży"),
        (b"%PDF-1.4\ngarbage without objects", "Nie udało się odczytać"),
        (make_pdf([]), "warstwy tekstowej"),
        (make_pdf(CV_LINES, pages=MAX_PDF_PAGES + 1), "za dużo stron"),
        (make_pdf(["Too short CV"]), "za krótkie"),
    ],
)
def test_extract_pdf_rejects_bad_input(data: bytes, message: str) -> None:
    with pytest.raises(CvInputError, match=message):
        extract_pdf_text(data)


def test_cv_title_uses_first_line() -> None:
    assert cv_title("\nJan Kowalski\nPython") == "Jan Kowalski"
    assert len(cv_title("x" * 200)) == 78 and cv_title("x" * 200).endswith("…")


# Structure copied from a real ReportLab CV (centred name 22 pt, then a 12 pt line only 16 pt
# lower, each placed with its own `cm`), with a made-up person.
REPORTLAB_HEADER = """
q 1 0 0 1 48.5 781.5 cm q
BT 1 0 0 1 0 4 Tm 165 0 Td /F2 22 Tf 26 TL (JAN KOWALSKI) Tj T* -165 0 Td ET
Q Q
q 1 0 0 1 48.5 766.5 cm q
BT 1 0 0 1 0 3 Tm 183 0 Td /F3 12 Tf 15 TL (Python Backend Developer) Tj T* -183 0 Td ET
Q Q
q 1 0 0 1 48.5 752.3 cm
BT 1 0 0 1 0 2.4 Tm 18 0 Td /F3 8.8 Tf 11.2 TL (+48 000 000 000 | jan@example.com) Tj ET
Q
BT /F1 9 Tf 1 0 0 1 48.5 730 Tm (Experience: E=mc) Tj 1 0 0 1 120 733 Tm /F1 6 Tf (2) Tj
/F1 9 Tf 1 0 0 1 124 730 Tm ( and FastAPI, Django, PostgreSQL.) Tj ET
"""


def test_pdf_lines_placed_close_below_a_big_heading_are_not_glued() -> None:
    pdf = pdf_with_content(REPORTLAB_HEADER + body_ops(), pages=1)
    raw = PdfReader(io.BytesIO(pdf)).pages[0].extract_text()
    assert "JAN KOWALSKIPython" in raw  # pypdf alone glues them: the reported bug

    text = extract_pdf_text(pdf)

    assert text.startswith("JAN KOWALSKI\nPython Backend Developer\n+48 000 000 000 | jan@")
    assert "Experience: E=mc2 and FastAPI, Django, PostgreSQL." in text  # superscript stays
    assert cv_title(text) == "JAN KOWALSKI"


def body_ops() -> str:
    """Enough ordinary lines to pass MIN_CV_CHARS."""
    lines = [f"Line {i}: built REST APIs in Python with tests and code review." for i in range(6)]
    shown = " ".join(f"({line}) '" for line in lines)
    return f"BT /F1 10 Tf 12 TL 48.5 700 Td {shown} ET"
