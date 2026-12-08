# Do zrobienia przez właściciela

Rzeczy, których nie da się zrobić bez Ciebie (klucze, konta, zakupy, decyzje). Aplikacja
działa bez nich w trybie zastępczym, opisanym przy każdym punkcie.

## Otwarte

- **Raport e-mailem (opcjonalnie).** W `.env` ustaw `JOBRADAR_SMTP_HOST`, `_PORT`, `_USER`,
  `_PASSWORD`, `JOBRADAR_REPORT_EMAIL_FROM` i `_TO`. Dla Gmaila: `smtp.gmail.com`, port 587,
  a hasło to *hasło aplikacji* (Konto Google, Bezpieczeństwo, Weryfikacja dwuetapowa, Hasła
  aplikacji). *Tryb zastępczy:* raport na stronie `/app/reports` i w plikach `reports/*.html`.
- **Raport na Telegramie (opcjonalnie).** Utwórz bota u @BotFather (`/newbot`) i wpisz token
  do `JOBRADAR_TELEGRAM_BOT_TOKEN`. Napisz do bota dowolną wiadomość, otwórz
  `https://api.telegram.org/bot<TOKEN>/getUpdates` i przepisz `chat.id` do
  `JOBRADAR_TELEGRAM_CHAT_ID`. *Tryb zastępczy:* jak wyżej.

- **Obraz w GHCR jest prywatny** (domyślnie dla nowych pakietów). Jeśli serwer ma go
  pobierać bez logowania, w GitHub otwórz Packages, `jobradar`, Package settings
  i ustaw Change visibility na Public.
  *Tryb zastępczy:* `imagePullSecret` z tokenem `read:packages` (opisane w `docs/deploy.md`).
- **`JOBRADAR_METRICS_TOKEN` w produkcji:** ustaw losowy token (np. `openssl rand -hex 32`)
  w sekretach. *Tryb zastępczy:* bez tokenu `/metrics` jest otwarte; lokalnie to nie
  problem, a w klastrze Ingress i tak nie wystawia `/metrics`.

- **Remotive w produkcji: decyzja.** Regulamin API Remotive wymaga podania źródła, ogranicza
  zapytania do kilku dziennie i zabrania agregatorów. Lokalnie źródło jest używane co 6 h.
  Przed włączeniem w publicznym demo zdecyduj, czy chcesz je tam mieć
  (szczegóły: `docs/sources.md`).
  *Tryb zastępczy:* w produkcji ustaw `JOBRADAR_FETCH_SOURCES` bez `remotive`.
- **CV wgrane przed poprawką PDF (fd1ced1):** mają sklejony pierwszy wiersz w tytule.
  Wgraj je ponownie. *Tryb zastępczy:* nic się nie psuje, tytuł jest tylko brzydszy.
