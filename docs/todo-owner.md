# Do zrobienia przez właściciela

Rzeczy, których nie da się zrobić bez Ciebie (klucze, konta, zakupy, decyzje). Aplikacja
działa bez nich w trybie zastępczym, opisanym przy każdym punkcie. Kolejność to sugerowana
kolejność działania.

## 1. Publiczne demo

Zrobione 10.12.2026: VPS Contabo z k3s, https://jobradar.tomaszherman.eu i strona portfolio na
https://tomaszherman.eu (szczegóły: `docs/deploy.md`, sekcja „Wdrożenie produkcyjne”).
Zostało:

- [ ] **Kopia sekretów:** `.env.prod` i `.env.infra` są tylko na Twoim komputerze. Zapisz je
  w menedżerze haseł; bez nich odtworzenie serwera od zera wymaga nowych haseł.
- [ ] **Kopie zapasowe poza serwerem:** serwer trzyma 7 dni kopii na tym samym dysku. Raz na
  jakiś czas pobierz je na swój komputer (`scp`, polecenie w `docs/deploy.md`) albo
  wykup backup u Contabo.
- [ ] **Limit klucza Gemini:** produkcja używa tego samego klucza co lokalnie. Ustaw limit
  w Google AI Studio albo podmień klucz w `.env.prod` na osobny (polecenie zmiany sekretów
  w `docs/deploy.md`).
- [ ] **E-mail do Let's Encrypt** to Twój Gmail: na niego przyjdą ewentualne ostrzeżenia
  o wygasających certyfikatach (cert-manager odnawia je sam).

## 2. Decyzje

- [x] **Remotive w produkcji:** wyłączony (decyzja przy wdrożeniu); w produkcji tylko
  Arbeitnow i seed demo. Włączenie: `JOBRADAR_FETCH_SOURCES` w `deploy/helm/values-prod.yaml`
  (najpierw sprawdź regulamin, `docs/sources.md`).
- [x] **Arbeitnow daje mało polskich ofert:** w produkcji bierze też zdalne oferty IT z Europy
  (oznaczone „Zdalnie (UE)”, `JOBRADAR_ARBEITNOW_REMOTE_EUROPE`).
- [ ] **Adzuna (oferty z Polski):** załóż konto na developer.adzuna.com, dopisz
  `JOBRADAR_ADZUNA_APP_ID` i `JOBRADAR_ADZUNA_APP_KEY` do `.env.prod` i daj znać: wystarczy
  wgrać Secret („Zmiana sekretów” w `docs/deploy.md`), źródło jest już włączone.
  *Tryb zastępczy:* worker pomija Adzunę.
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
