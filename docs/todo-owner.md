# Do zrobienia przez właściciela

Rzeczy, których nie da się zrobić bez Ciebie (klucze, konta, zakupy, decyzje). Aplikacja
działa bez nich w trybie zastępczym, opisanym przy każdym punkcie. Kolejność to sugerowana
kolejność działania.

## 1. Publiczne demo (najważniejsze)

- [ ] **VPS:** Ubuntu 24.04, min. 2 vCPU / 4 GB RAM / 40 GB dysku (np. Hetzner CX22).
  Dostęp przez klucz SSH. Kroki 2–3 w `docs/deploy.md`.
- [ ] **Domena:** kup domenę albo użyj subdomeny już posiadanej; ustaw rekord A (i opcjonalnie
  AAAA) na IP serwera. Krok 1 w `docs/deploy.md`.
- [ ] **Obraz w GHCR:** domyślnie pakiet jest prywatny. W GitHub: Packages, `jobradar`,
  Package settings, Change visibility: Public. *Tryb zastępczy:* `imagePullSecret`
  z tokenem `read:packages` (opisany w `docs/deploy.md`).
- [ ] **Sekrety w klastrze:** wygeneruj `JOBRADAR_SESSION_SECRET`, hasło Postgresa,
  `JOBRADAR_ADMIN_API_TOKEN` i (opcjonalnie) `JOBRADAR_METRICS_TOKEN`, a potem utwórz
  Secret `jobradar-secrets` poleceniem z kroku 7 `docs/deploy.md`. Nigdy nie wpisuj ich
  do `values.yaml` ani do repo.
- [ ] **Klucz Gemini dla produkcji:** najlepiej osobny klucz (Google AI Studio) z limitem,
  wpisany do Secretu jako `JOBRADAR_GEMINI_API_KEY`. *Tryb zastępczy:* bez klucza ustaw
  dostawców `fake` (demo działa, ale oceny i embeddingi są sztuczne).
- [ ] **E-mail dla Let's Encrypt:** podaj go w `certManager.email` przy `helm install`
  (krok 8). Na ten adres przychodzą ostrzeżenia o wygasających certyfikatach.
- [ ] **Instalacja:** `helm upgrade --install` według kroku 8 (Job migracji sam ładuje dane
  demo i liczy embeddingi), potem sprawdzenie z kroku 9.
- [ ] **Adres w README:** wpisz publiczny adres w sekcji „Demo” README.
- [ ] **Kopie zapasowe bazy:** dodaj codzienny `pg_dump` do crona serwera (krok 11
  `docs/deploy.md`) i raz sprawdź odtworzenie.

*Tryb zastępczy całej sekcji:* chart jest przetestowany na lokalnym k3d (opis na końcu
`docs/deploy.md`), a aplikacja działa lokalnie przez `docker compose up --build`.

## 2. Decyzje

- [ ] **Remotive w produkcji.** Regulamin API Remotive wymaga podania źródła, ogranicza
  zapytania do kilku dziennie i zabrania agregatorów. Lokalnie źródło działa co 6 h.
  Zdecyduj, czy ma być w publicznym demo (szczegóły: `docs/sources.md`).
  *Tryb zastępczy:* w produkcji `JOBRADAR_FETCH_SOURCES` bez `remotive`.
- [ ] **Adzuna (opcjonalnie):** załóż konto deweloperskie i wpisz `JOBRADAR_ADZUNA_APP_ID`
  oraz `JOBRADAR_ADZUNA_APP_KEY`. *Tryb zastępczy:* źródło jest pomijane.
- [ ] **Monitoring w klastrze (opcjonalnie):** `monitoring.enabled=true`
  i klucz `GRAFANA_ADMIN_PASSWORD` w Secrecie;
  dostęp przez `kubectl port-forward` (krok 12 `docs/deploy.md`).

## 3. Ewaluacja na prawdziwych danych

- [ ] **Etykiety dla Twojego CV.** Otwórz swoje CV, kliknij „Ocena trafności →” i oceń oferty
  z puli (najlepiej w zakresie „Tylko prawdziwe oferty”). Potem
  `jobradar eval --assess --output docs/evaluation.md` i zaktualizuj sekcję „Wnioski”.
  *Tryb zastępczy:* wyniki w `docs/evaluation.md` są liczone na fikcyjnym CV demo
  i 50 ofertach demo z przygotowanymi etykietami.
- [ ] **Pełne oceny LLM w ewaluacji.** Darmowy limit Gemini skończył się podczas pierwszego
  przebiegu (16 z 20 ocen w top 20). Po odnowieniu limitu uruchom ponownie
  `jobradar eval --assess --output docs/evaluation.md`. *Tryb zastępczy:* oferty bez oceny
  zostają w kolejności embeddingów (opisane w dokumencie).

## 4. Lokalnie, opcjonalnie

- [ ] **Raport e-mailem.** W `.env`: `JOBRADAR_SMTP_HOST`, `_PORT`, `_USER`, `_PASSWORD`,
  `JOBRADAR_REPORT_EMAIL_FROM` i `_TO`. Dla Gmaila: `smtp.gmail.com`, port 587, hasło
  *aplikacji* (Konto Google, Bezpieczeństwo, Weryfikacja dwuetapowa, Hasła aplikacji).
  *Tryb zastępczy:* raport na `/app/reports` i w plikach `reports/*.html`.
- [ ] **Raport na Telegramie.** Bot u @BotFather (`/newbot`), token do
  `JOBRADAR_TELEGRAM_BOT_TOKEN`; napisz do bota, otwórz
  `https://api.telegram.org/bot<TOKEN>/getUpdates` i przepisz `chat.id` do
  `JOBRADAR_TELEGRAM_CHAT_ID`. *Tryb zastępczy:* jak wyżej.
- [ ] **CV wgrane przed poprawką PDF (fd1ced1):** mają sklejony pierwszy wiersz w tytule;
  wgraj je ponownie. *Tryb zastępczy:* nic się nie psuje, tytuł jest tylko brzydszy.
- [ ] **`JOBRADAR_METRICS_TOKEN` poza Kubernetesem:** w klastrze `/metrics` nie wychodzi
  przez Ingress, ale przy wystawieniu samego docker compose za reverse proxy token jest
  konieczny.
