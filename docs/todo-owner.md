# Do zrobienia przez właściciela

Rzeczy, których nie da się zrobić bez Ciebie (klucze, konta, zakupy, decyzje). Aplikacja
działa bez nich w trybie zastępczym, opisanym przy każdym punkcie.

## Otwarte

- **Remotive w produkcji: decyzja.** Regulamin API Remotive wymaga podania źródła, ogranicza
  zapytania do kilku dziennie i zabrania agregatorów. Lokalnie źródło jest używane co 6 h.
  Przed włączeniem w publicznym demo zdecyduj, czy chcesz je tam mieć
  (szczegóły: `docs/sources.md`).
  *Tryb zastępczy:* w produkcji ustaw `JOBRADAR_FETCH_SOURCES` bez `remotive`.
- **CV wgrane przed poprawką PDF (fd1ced1):** mają sklejony pierwszy wiersz w tytule.
  Wgraj je ponownie. *Tryb zastępczy:* nic się nie psuje, tytuł jest tylko brzydszy.
