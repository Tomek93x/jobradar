import pytest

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
from tests.pdf_factory import make_pdf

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
