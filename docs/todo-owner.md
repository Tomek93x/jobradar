# Do zrobienia przez właściciela

Rzeczy, których nie da się zrobić bez Ciebie (klucze, konta, zakupy, decyzje). Aplikacja
działa bez nich w trybie zastępczym, opisanym przy każdym punkcie.

## Otwarte

- **Wdrożenie publiczne:** kup VPS (Ubuntu 24.04, 2 vCPU / 4 GB RAM) i domenę albo
  subdomenę, ustaw rekord A na IP serwera, a potem przejdź `docs/deploy.md` krok po kroku
  (k3s, cert-manager, sekrety, Helm). *Tryb zastępczy:* chart przetestowany lokalnie na k3d
  (opis na końcu `docs/deploy.md`), aplikacja działa lokalnie przez docker compose.
- **Adres demo w README:** po wdrożeniu wpisz adres w sekcji „Demo” README.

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
- **`JOBRADAR_METRICS_TOKEN`:** w Kubernetesie metryki są tylko na wewnętrznym porcie podów,
  a `/metrics` przez Ingress zwraca 404, więc token jest dodatkowym zabezpieczeniem (jest
  w poleceniu z `docs/deploy.md`, krok 7). Przy innym sposobie wystawienia (np. sam docker
  compose za reverse proxy) ustaw go koniecznie.

- **Remotive w produkcji: decyzja.** Regulamin API Remotive wymaga podania źródła, ogranicza
  zapytania do kilku dziennie i zabrania agregatorów. Lokalnie źródło jest używane co 6 h.
  Przed włączeniem w publicznym demo zdecyduj, czy chcesz je tam mieć
  (szczegóły: `docs/sources.md`).
  *Tryb zastępczy:* w produkcji ustaw `JOBRADAR_FETCH_SOURCES` bez `remotive`.
- **Ewaluacja na Twoim CV.** Otwórz swoje CV, kliknij „Ocena trafności →” i oceń ofertę po
  ofercie (najlepiej wszystkie z puli, w zakresie „Tylko prawdziwe oferty”). Potem uruchom
  `jobradar eval --assess --output docs/evaluation.md` i zaktualizuj sekcję „Wnioski”.
  *Tryb zastępczy:* wyniki w `docs/evaluation.md` liczone są na fikcyjnym CV demo
  i 50 ofertach demo z etykietami przygotowanymi przy tym etapie.
- **Pełne oceny LLM w ewaluacji.** Darmowy limit Gemini skończył się podczas pierwszego
  przebiegu (16 z 20 ocen w top 20). Po odnowieniu limitu uruchom ponownie
  `jobradar eval --assess --output docs/evaluation.md`. *Tryb zastępczy:* oferty bez oceny
  zostają w kolejności embeddingów (opisane w dokumencie).
- **CV wgrane przed poprawką PDF (fd1ced1):** mają sklejony pierwszy wiersz w tytule.
  Wgraj je ponownie. *Tryb zastępczy:* nic się nie psuje, tytuł jest tylko brzydszy.
