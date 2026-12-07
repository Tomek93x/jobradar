"""User-supplied CV text: validation, normalisation and text extraction from PDF."""

import io
import re
import unicodedata

from pypdf import PdfReader
from pypdf.errors import PdfReadError

MAX_PDF_BYTES = 2 * 1024 * 1024
MAX_PDF_PAGES = 10
MIN_CV_CHARS = 200
MAX_CV_CHARS = 15_000

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SPACES = re.compile(r"[ \t\xa0]+")  # including no-break space
_BLANK_LINES = re.compile(r"\n{3,}")


class CvInputError(ValueError):
    """The input cannot be used as a CV; the message is shown to the user (in Polish)."""


def normalize_cv_text(text: str) -> str:
    """Clean up pasted or extracted text and enforce the length limits."""
    text = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")
    text = _CONTROL.sub("", text)
    lines = (_SPACES.sub(" ", line).strip() for line in text.split("\n"))
    text = _BLANK_LINES.sub("\n\n", "\n".join(lines)).strip()
    if len(text) < MIN_CV_CHARS:
        raise CvInputError(
            f"CV jest za krótkie ({len(text)} znaków). Potrzeba co najmniej {MIN_CV_CHARS} znaków, "
            "żeby dopasowanie miało sens."
        )
    if len(text) > MAX_CV_CHARS:
        raise CvInputError(
            f"CV jest za długie ({len(text)} znaków, limit {MAX_CV_CHARS}). "
            "Skróć je, np. do ostatnich stanowisk i umiejętności."
        )
    return text


def extract_pdf_text(data: bytes) -> str:
    """Text layer of a PDF, normalised. Blocking (CPU-bound): call it in a worker thread."""
    if len(data) > MAX_PDF_BYTES:
        raise CvInputError(f"Plik jest za duży (limit {MAX_PDF_BYTES // (1024 * 1024)} MB).")
    if not data.startswith(b"%PDF-"):
        raise CvInputError("To nie jest plik PDF.")
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise CvInputError("PDF jest zabezpieczony hasłem. Wgraj wersję bez zabezpieczeń.")
        if len(reader.pages) > MAX_PDF_PAGES:
            raise CvInputError(f"PDF ma za dużo stron (limit {MAX_PDF_PAGES}).")
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    except CvInputError:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError, OSError) as exc:
        raise CvInputError("Nie udało się odczytać pliku PDF. Spróbuj wkleić tekst CV.") from exc
    if not text.strip():
        raise CvInputError(
            "W PDF nie ma warstwy tekstowej (to pewnie skan). Wklej tekst CV ręcznie."
        )
    return normalize_cv_text(text)


def cv_title(text: str) -> str:
    """Short title for a guest CV: its first non-empty line, trimmed."""
    first = next((line for line in text.split("\n") if line.strip()), "Moje CV")
    return first[:80].rstrip() if len(first) <= 80 else first[:77].rstrip() + "…"
