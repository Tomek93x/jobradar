# JobRadar

[![CI](https://github.com/Tomek93x/jobradar/actions/workflows/ci.yml/badge.svg)](https://github.com/Tomek93x/jobradar/actions/workflows/ci.yml)
[![Coverage](https://raw.githubusercontent.com/Tomek93x/jobradar/python-coverage-comment-action-data/badge.svg)](https://htmlpreview.github.io/?https://github.com/Tomek93x/jobradar/blob/python-coverage-comment-action-data/htmlcov/index.html)

Projekt portfolio: aplikacja webowa, która **dopasowuje oferty pracy do CV** za pomocą
embeddingów (PostgreSQL + pgvector) i **ocenia dopasowanie przez LLM**.

## Demo
**https://jobradar.tomaszherman.eu**: przycisk „Wypróbuj demo” loguje jednym kliknięciem na
konto z fikcyjnym CV i 50 fikcyjnymi ofertami (dopasowania, ocena AI, wyszukiwarka, rynek,
tracker). Można też wkleić własne CV; jest usuwane po 24 h.

Działa na VPS z k3s (Helm, Let's Encrypt), ze wspólnym Postgresem i Redisem dla kolejnych
projektów; opis w [docs/deploy.md](docs/deploy.md#wdrożenie-produkcyjne-tomaszhermaneu).
W produkcji oferty pochodzą z seeda i oficjalnego API (Arbeitnow), scrapery są wyłączone.
Lokalnie: `docker compose up --build` i http://localhost:8000.

## Co umie
- **Dopasowanie CV do ofert:** embeddingi CV i ofert w PostgreSQL z pgvector, ranking po
  podobieństwie cosinusowym.
- **Ocena AI:** LLM (Gemini) wystawia wynik 0–100 z mocnymi stronami, brakami i uzasadnieniem.
  Działa w tle (arq), z cache po hashu wejścia i dziennym limitem.
- **Wyszukiwarka hybrydowa:** pełny tekst Postgresa i wektory połączone przez Reciprocal
  Rank Fusion w jednym zapytaniu SQL.
- **Braki w CV i rynek:** technologie, których CV nie wymienia, a oferty wymagają, oraz
  kwartyle widełek per poziom, technologia, miasto i tryb pracy (kursy NBP).
- **Przygotowanie do rozmowy:** 10 pytań technicznych do oferty, z naciskiem na braki CV.
- **Tracker aplikacji:** kanban z historią, notatkami i przypomnieniami o follow-upie,
  codzienny raport (strona, e-mail, Telegram).
- **Ewaluacja:** ręczne etykiety trafności i `jobradar eval` (nDCG@10, P@5) dla trzech metod
  rankingu. Wyniki: [docs/evaluation.md](docs/evaluation.md).
- **Prawdziwe oferty:** oficjalne API (Arbeitnow, Remotive, Adzuna) oraz scrapery portali
  z poszanowaniem robots.txt, których oferty widzi tylko właściciel
  ([docs/sources.md](docs/sources.md)).
- **Wdrożenie:** obraz bez roota, chart Helm dla k3s z TLS, metryki Prometheus i dashboard
  Grafany.

## Zrzuty ekranu
| Strona startowa | Dopasowane oferty | Oferta z oceną AI |
|---|---|---|
| ![Strona startowa](docs/screenshots/landing-desktop.png) | ![Dopasowania](docs/screenshots/matches-desktop.png) | ![Ocena AI](docs/screenshots/offer-desktop.png) |

| Wyszukiwarka hybrydowa | Rynek | Tracker |
|---|---|---|
| ![Wyszukiwarka: przy wynikach pozycja w rankingu słów i znaczenia](docs/screenshots/search-desktop.png) | ![Rynek: kwartyle widełek](docs/screenshots/market-desktop.png) | ![Tracker aplikacji](docs/screenshots/tracker-desktop.png) |

| Pytania na rozmowę | Braki w CV | Ocena trafności (etykiety) |
|---|---|---|
| ![Pytania na rozmowę](docs/screenshots/interview-desktop.png) | ![Braki w CV](docs/screenshots/gaps-desktop.png) | ![Etykiety trafności](docs/screenshots/labels-desktop.png) |

Na telefonie (390 px):

<p>
  <img src="docs/screenshots/landing-mobile.png" alt="Strona startowa na telefonie" width="230">
  <img src="docs/screenshots/matches-mobile.png" alt="Dopasowania na telefonie" width="230">
  <img src="docs/screenshots/offer-mobile.png" alt="Ocena AI na telefonie" width="230">
</p>

Zrzuty robi `scripts/screenshots.py` (Playwright z zainstalowanym Chrome:
`pip install -e ".[screenshots]"`, potem `python scripts/screenshots.py` przy działającej
aplikacji z danymi seed). Skrypt pokazuje tylko dane demo, sprząta po sobie wpisy w trackerze
i na każdej stronie sprawdza, że na telefonie nic nie wystaje w poziomie.

## Architektura
```mermaid
flowchart LR
    user([Przeglądarka<br/>Jinja2 + HTMX])

    subgraph cluster["k3s (Helm) / docker compose"]
        ingress[Traefik Ingress<br/>TLS cert-manager]
        api[API<br/>FastAPI + uvicorn]
        worker[Worker arq<br/>zadania w tle i cykliczne]
        migrate[[Job migracji<br/>alembic upgrade head]]
        pg[(PostgreSQL<br/>pgvector + tsvector)]
        redis[(Redis<br/>kolejka arq)]
        prom[Prometheus + Grafana<br/>opcjonalnie]
    end

    subgraph external["Usługi zewnętrzne"]
        gemini[Gemini<br/>embeddingi i LLM]
        apis[API ofert<br/>Arbeitnow, Remotive, Adzuna]
        nbp[NBP<br/>kursy walut]
        notify[SMTP / Telegram]
        portals[Portale z ofertami<br/>oferty tylko dla właściciela]
    end

    user -->|HTTPS| ingress --> api
    api -->|SQL, k-NN, RRF| pg
    api -->|zleca zadania| redis
    redis --> worker
    worker --> pg
    migrate --> pg
    api -->|embedding zapytania| gemini
    worker -->|embeddingi, oceny, pytania| gemini
    worker --> apis
    worker --> nbp
    worker -->|codzienny raport| notify
    worker -.->|co 6 h, robots.txt| portals
    prom -.->|/metrics na porcie wewnętrznym| api
    prom -.-> worker
```

- **API** renderuje strony (Jinja2 + HTMX) i wystawia REST (`/docs`). Nie czeka na LLM:
  ocena AI i pytania na rozmowę to zadania arq, a strona odpytuje o wynik fragmentami HTMX.
- **Worker** liczy embeddingi, oceny i pytania, a cyklicznie: pobiera oferty, kursy NBP,
  technologie z ofert, codzienny raport i usuwa dane gości po 24 h.
- **PostgreSQL** trzyma wszystko, także wektory (pgvector), indeks pełnotekstowy i cache
  odpowiedzi LLM. Redis służy tylko jako kolejka.
- **Przepływ dopasowania:** CV → embedding (worker) → k-NN po ofertach (jedno zapytanie SQL)
  → na żądanie ocena LLM top ofert → wynik zapisany w `match_results` jako cache.

## Stack
Python 3.12 · FastAPI (async) · SQLAlchemy 2 + Alembic · PostgreSQL 17 + pgvector · Redis + arq ·
Jinja2 + HTMX + Pico CSS · Gemini · pytest · ruff · mypy (strict) · Docker · Helm + k3s ·
Prometheus + Grafana · GitHub Actions.

## Status
Wszystkie zaplanowane etapy są zrobione; historia z decyzjami w
[docs/changelog.md](docs/changelog.md). Rzeczy wymagające właściciela (VPS, domena, klucze)
są w [docs/todo-owner.md](docs/todo-owner.md).
Pytania, które można zadać o ten projekt, z odpowiedziami opartymi na kodzie:
[docs/interview.md](docs/interview.md).

## Uruchomienie lokalne

### Przez Docker Compose
```bash
docker compose up --build
docker compose exec api jobradar seed   # dane demo (idempotentnie)
docker compose exec api jobradar embed  # zleca workerowi policzenie brakujących embeddingów
curl http://localhost:8000/health   # {"status":"ok"}
```
Dokumentacja API: http://localhost:8000/docs

### Lokalnie (Git Bash, Windows)
```bash
python -m venv .venv
source .venv/Scripts/activate
pip install -e ".[dev]"
cp .env.example .env
docker compose up -d postgres redis   # Postgres na :5433, Redis na :6380
alembic upgrade head
jobradar seed                         # 8 firm, 50 ofert, użytkownik demo z CV
jobradar embed --sync                 # embeddingi bez workera (albo: arq jobradar.worker.WorkerSettings)
uvicorn jobradar.main:app --reload
```

Porty hosta to 5433 i 6380, żeby nie kolidować z innymi lokalnymi instancjami;
można je zmienić zmiennymi `JOBRADAR_POSTGRES_HOST_PORT` i `JOBRADAR_REDIS_HOST_PORT`.

### Testy i jakość kodu
Testy bazodanowe potrzebują Postgresa z Compose. Przy każdym uruchomieniu tworzą od zera bazę
`jobradar_test` i migrują ją Alembikiem (inny adres: `JOBRADAR_TEST_DATABASE_URL`).
```bash
docker compose up -d postgres
pytest                     # z pokryciem: pytest --cov
ruff check . && ruff format --check .
mypy src tests migrations
```

**CI (GitHub Actions, `.github/workflows/ci.yml`):**
- **lint:** ruff i mypy;
- **testy:** Postgres z pgvector jako service, pokrycie kodu (odznaka i komentarz w PR
  z akcji `python-coverage-comment-action`, dane na gałęzi
  `python-coverage-comment-action-data`);
- **obraz Dockera:** budowany przy każdym PR, a po zielonym lint i testach na `main`
  wypychany do GHCR jako `ghcr.io/tomek93x/jobradar:latest` i `:sha-…`.

## Tracker aplikacji
`/app/tracker` to tablica kanban z pięcioma kolumnami: zapisana, wysłane CV, rozmowa, oferta,
odmowa.
- **Zapisywanie:** przycisk „+ Do trackera” przy ofertach na liście i na stronie dopasowania.
- **Przenoszenie kart:** przeciąganiem (HTML5 drag and drop i `htmx.ajax`) albo strzałkami.
  Strzałki to zwykłe formularze, więc działają też bez JavaScriptu.
- **Karta wpisu:** notatki, zmiana statusu, historia (utworzenie, zmiany statusu, notatki,
  follow-upy z datami) i usuwanie.
- **Follow-up:** gdy oferta czeka na pracodawcę („wysłane CV” albo „rozmowa”) 7 dni bez
  zmiany statusu, tablica pokazuje przypomnienie. Przycisk „Wysłany” zapisuje follow-up
  i liczy 7 dni od nowa. Funkcja `follow_ups_due` zasila też codzienny raport.
- **Dane:** tabele `applications` (wpis per użytkownik i oferta, unikalny) oraz
  `application_events` (historia). Usunięcie gościa usuwa też jego tracker (kaskada).

## Technologie, braki w CV i rynek
- **Ekstrakcja technologii** (`jobradar/skills/`):
  - słownik ok. 150 technologii z synonimami („Postgres” = PostgreSQL, „k8s” = Kubernetes),
    z listą tagów, które technologiami nie są (języki obce, B2B, Agile);
  - niejednoznaczne słowa („Go”, „R”, polskie „jest”) są rozpoznawane tylko jako tagi,
    nigdy z wolnego tekstu;
  - tagi nieznane słownikowi trafiają do LLM partiami, z limitem na uruchomienie;
    odpowiedź (także „to nie technologia”) jest cache'owana w tabeli `tech_aliases`, więc
    o ten sam tag model nie jest pytany drugi raz;
  - wynik trafia do `job_offers.skills`; worker uzupełnia nowe i zmienione oferty co
    godzinę, a ręcznie robi to `jobradar skills [--reset]`.
- **Braki w CV** (`/app/cvs/{id}/gaps`, link przy dopasowaniach): technologie najczęstsze
  w 50 ofertach najbliższych CV, których CV nie wymienia, z procentem ofert. Jedno zapytanie:
  CTE z najbliższymi ofertami i `jsonb_array_elements_text`.
- **Rynek** (`/app/market`): kwartyle widełek (miesięcznie, PLN, środek zakresu) per poziom,
  technologia, miasto i tryb pracy oraz trend tygodniowy.
  - SQL: `percentile_cont` (agregaty), a w funkcjach okna `rank()` (najczęstsze
    technologie), średnia krocząca z 4 tygodni (`AVG … ROWS 3 PRECEDING`) i `lag()` (zmiana
    tydzień do tygodnia).
  - Strona wykonuje stałą liczbę zapytań (7), co sprawdza test.
  - Wykresy: Chart.js z lokalnej kopii. Paleta jest sprawdzona walidatorem kontrastu
    i daltonizmu, a każdy wykres ma widok tabeli.

## Ewaluacja dopasowania
- **Etykiety:** narzędzie „Ocena trafności” (link przy dopasowaniach CV) do ręcznego
  oznaczania par CV–oferta: *pasuje*, *częściowo*, *nie pasuje*. Pula łączy obie metody
  i jest ułożona neutralnie (ślepa ocena).
- **Polecenie:** `jobradar eval` liczy nDCG@10 i P@5 dla trzech metod: same embeddingi,
  hybryda (RRF z pełnym tekstem) oraz embeddingi z przestawieniem top 20 przez ocenę LLM.
  - Etykiety są niepełne, więc metryki liczone są na listach skondensowanych, z odsetkiem
    ocenionych ofert w top 10.
  - Wyniki, metodologia i wnioski są w [docs/evaluation.md](docs/evaluation.md).
- **Etykiety demo:** fikcyjne CV demo ma etykiety dla 50 ofert demo, ładowane przez
  `jobradar seed`, więc pomiar da się odtworzyć jednym poleceniem.

## Wyszukiwarka hybrydowa
Pole „Szukaj” na stronie „Wszystkie oferty” łączy dwa rankingi (`repositories/search.py`):
- **Pełnotekstowy:** kolumna generowana `job_offers.search_vector` (tsvector) z indeksem
  GIN, ranking `ts_rank_cd` z wagami: tytuł A, tagi technologii B, opis C.
  - Konfiguracja `english` odmienia angielskie słowa („developers” → „develop”).
  - Postgres nie ma słownika polskiego, dlatego działa własna konfiguracja
    `jobradar_simple`, czyli `simple` za filtrem `unaccent` („zrodla” znajduje „źródła”).
    Odmianę polską przybliża dopasowanie prefiksu: słowa od 7 liter tracą dwie ostatnie
    litery, więc „programisty” znajduje „programista”.
  - Słowa zapytania łączy AND.
- **Semantyczny:** odległość cosinusowa embeddingu zapytania od embeddingów ofert.
  Embedding zapytania ma cache LRU w procesie API. Gdy usługa embeddingów nie działa,
  wyszukiwanie przechodzi na sam tekst.
- **Fuzja Reciprocal Rank Fusion:** `score = Σ 1/(60 + pozycja)` po obu listach (każda
  sięga 100 ofert). RRF nie wymaga kalibrowania wyników z dwóch różnych skal.
  - Całość to jedno zapytanie: dwa CTE z `row_number()` i `FULL OUTER JOIN`.
  - Filtry strony (źródło, poziom, widełki…) działają też przy wyszukiwaniu.
  - Przy wyniku widać, skąd się wziął („słowa #2”, „znaczenie #1”).

## Przygotowanie do rozmowy
- Przycisk na stronie oferty: model generuje 10 prawdopodobnych pytań technicznych, każde
  z tematem, uzasadnieniem („dlaczego to padnie”) i krótkimi wskazówkami do odpowiedzi.
- Do promptu trafiają wymagania oferty, CV i braki CV względem oferty. Braki liczy słownik
  technologii, a tagi spoza słownika są szukane w CV jako całe słowa.
- Działa tak samo jak ocena AI:
  - generowanie w workerze arq, a strona odpytuje o wynik przez HTMX;
  - limit jest rezerwowany przed zadaniem i zwalniany przy błędzie;
  - deterministyczne `job_id` sprawia, że podwójne kliknięcie nie kosztuje drugi raz;
  - wynik trafia do cache w tabeli `interview_preps` pod hashem wejścia (wersja promptu,
    model, teksty, braki). Zmiana CV albo oferty unieważnia pytania.
- Odpowiedź modelu jest walidowana przez Pydantic (dokładnie 10 pytań, limity długości).

## Codzienny raport
Worker raz dziennie (`JOBRADAR_REPORT_HOUR_UTC`, domyślnie 6:00 UTC) przygotowuje raport dla
każdego zarejestrowanego użytkownika z CV (bez gości).
- **Zawartość:** nowe oferty od poprzedniego raportu (najwyżej 7 dni wstecz) dopasowane
  do któregokolwiek CV co najmniej na próg oraz przypomnienia o follow-upie z trackera.
  Próg ustawia się na stronie `/app/reports`, a domyślny to `JOBRADAR_REPORT_MIN_MATCH`.
- **Kanały:** e-mail (SMTP, `JOBRADAR_SMTP_*`, `JOBRADAR_REPORT_EMAIL_*`) i Telegram (bot,
  `JOBRADAR_TELEGRAM_*`). Dane dostępowe są tylko w `.env`. Pusty raport nie jest wysyłany.
  Błąd jednego kanału nie blokuje drugiego i jest zapisywany przy raporcie, bez tokenu.
- **Bez kanałów:** raport i tak jest zapisywany. Trafia do bazy (widać go na `/app/reports`)
  i jako plik HTML do `reports/` (w Compose katalog jest zamontowany na hoście). Przycisk
  „Wygeneruj teraz” tworzy dzisiejszy raport bez wysyłki.

## Wdrożenie (Kubernetes)
- **Obraz produkcyjny:** wieloetapowy `Dockerfile`. Zależności są w osobnej warstwie,
  w obrazie końcowym jest tylko virtualenv, kod i migracje. Proces działa jako użytkownik
  bez uprawnień (UID 10001), a uvicorn ma `--proxy-headers`.
- **Chart Helm** w `deploy/helm/jobradar`:
  - api, worker i migracje jako Job dla każdej rewizji wydania;
  - PostgreSQL z pgvector (StatefulSet + PVC) i Redis;
  - Ingress z TLS przez cert-managera (Let's Encrypt), opcjonalnie Prometheus i Grafana
    z tym samym dashboardem co w compose.
- **Bezpieczne starty:** api i worker czekają w init container
  (`jobradar wait-for-db --migrated`), aż migracja doprowadzi schemat do wersji, której
  oczekuje ich kod. Sondy: `/health` (liveness) i `/ready` (baza odpowiada).
- **Bezpieczeństwo:**
  - sekrety tylko w obiekcie Secret tworzonym przez `kubectl`, nigdy w repozytorium;
  - kontenery bez roota, z systemem plików tylko do odczytu i bez uprawnień
    (`capabilities: drop ALL`);
  - metryki API na osobnym, wewnętrznym porcie, więc `/metrics` nie wychodzi przez Ingress;
  - scrapery portali zablokowane poza trybem `local`, demo działa na danych seed
    i źródłach z API.
- **CI:** `helm lint` i walidacja wyrenderowanych manifestów przez kubeconform.
- **Instrukcja:** [docs/deploy.md](docs/deploy.md), od czystego VPS z Ubuntu (domena, DNS,
  k3s, cert-manager, sekrety, kopie zapasowe) z opisem testu na lokalnym k3d.

## Monitoring
- **Metryki Prometheus:** API wystawia `/metrics` (w Kubernetesie na osobnym, wewnętrznym
  porcie), a worker (osobny proces) port `9101`.
  Mierzone są:
  - czas odpowiedzi per szablon trasy i status (`jobradar_http_request_duration_seconds`);
  - liczba i czas zadań workera per wynik (`jobradar_worker_jobs_total{task,status}`);
  - wywołania LLM i embeddingów, tokeny oraz szacowany koszt w USD (ceny z
    `JOBRADAR_LLM_PRICE_*`);
  - wyniki pobierania ofert per źródło (uruchomienia, nowe, zmienione, wygasłe oferty,
    zapytania).

  W produkcji ustaw `JOBRADAR_METRICS_TOKEN`; Prometheus wysyła go wtedy jako bearer token.
- **Logi:** JSON, jeden obiekt na linię. Każdy wpis w trakcie zapytania ma `request_id`,
  odsyłany też w nagłówku `X-Request-ID`; bezpieczny identyfikator od klienta jest
  przejmowany. Do czytania na oko: `JOBRADAR_LOG_FORMAT=text`.
- **Prometheus i Grafana:** `docker compose --profile monitoring up -d`. Prometheus działa na
  :9090, a Grafana na :3000 z gotowym dashboardem „JobRadar” (podgląd bez logowania; admin:
  `JOBRADAR_GRAFANA_PASSWORD`, domyślnie `admin`). Dashboard generuje
  `scripts/build_dashboard.py`, a test pilnuje, żeby plik był aktualny i używał tylko
  istniejących metryk.

## Embeddingi
- Dostawca wybierany zmienną `JOBRADAR_EMBEDDING_PROVIDER`:
  - `fake` (domyślny) to deterministyczne wektory liczone lokalnie (hashing trick). Nie potrzebuje
    klucza, więc demo i testy działają offline.
  - `gemini` to `gemini-embedding-001` przez REST API. Wymaga `JOBRADAR_GEMINI_API_KEY`
    w lokalnym pliku `.env` (nigdy w repo).
- Wektory mają 1024 wymiary i są normalizowane (L2).
- Po zmianie dostawcy albo modelu: `jobradar embed --reset` czyści wszystkie wektory i liczy je od nowa.
- Test na żywo z prawdziwym Gemini (domyślnie pomijany):
  `JOBRADAR_GEMINI_LIVE_TEST=1 pytest tests/test_gemini_live.py`.
- Worker arq (`embed_offers`, `embed_cvs`) uzupełnia brakujące wektory partiami.
  Utworzenie oferty albo zmiana jej treści przez API automatycznie zleca jej przeliczenie.

## Własne CV (gość)
„Sprawdź własne CV” (`/cv/new`) przyjmuje wklejony tekst albo PDF z warstwą tekstową.
Tekst z PDF wyciąga `pypdf`. Limity: 2 MB, 10 stron, od 200 do 15 000 znaków.

- **Konto gościa:** odwiedzający dostaje tymczasowe konto (`users.expires_at`), a sesja loguje
  się na nie. Dzięki temu sprawdzanie właściciela, dopasowania, worker embeddingów i „Oceń AI”
  działają tak samo jak dla CV demo. Kolejne wgranie zastępuje CV i usuwa jego oceny.
- **Limity na IP:** gość ma limit ocen AI na adres IP, tak jak demo. Wgrania CV też są
  limitowane na IP (`JOBRADAR_GUEST_CV_DAILY_LIMIT_PER_IP`, domyślnie 5 na dobę), bo każde
  kosztuje embedding w Gemini. Zużycie limitu zostaje po usunięciu CV (`ON DELETE SET NULL`),
  więc usunięcie i ponowne wgranie nie odnawia limitu.
- **RODO:** zadanie cykliczne arq `purge_guests` (co 15 min i przy starcie workera) usuwa gości
  po 24 h razem z CV, dopasowaniami i ocenami. Usuwa też wiersze limitów z adresami IP starsze
  niż okno 24 h, bo adres IP to dane osobowe. Przycisk „Usuń moje CV teraz” i wylogowanie gościa
  usuwają dane od razu. Formularz i strona CV informują, że tekst trafia do Google Gemini,
  a wysłanie wymaga zaznaczenia zgody.

## Prawdziwe oferty (źródła)
Poza fikcyjnym seedem aplikacja umie pobierać prawdziwe oferty. Zasady i stan każdego źródła
opisuje [`docs/sources.md`](docs/sources.md).

- **Scrapery portali:** działają lokalnie i na serwerze, ale wyłącznie do prywatnego użytku:
  ich oferty widzi i dopasowuje tylko konto właściciela (`/owner/login`, token admina).
  Obsługiwane są No Fluff Jobs (oferty z Pythonem) i Just Join IT (listy kategorii, potem
  JSON-LD ofert); kategoria IT RocketJobs przekierowuje na Just Join IT. Pracuj.pl, theprotocol.it i Bulldogjob są niedostępne, bo odpowiadają
  wyzwaniem Cloudflare.
- **Oficjalne API:** Arbeitnow, Remotive i Adzuna (z kluczem); ich oferty są publiczne.
- **Zasady ruchu:** uczciwy User-Agent z kontaktem, robots.txt czytany przy każdym
  uruchomieniu (własny parser zgodny z RFC 9309), brak cookies, przerwa 5 s, limit zapytań na
  uruchomienie, portal co najwyżej co 6 h, ponowienia z backoffem przy błędach 5xx i sieci.
  Blokada (403, 429, CAPTCHA) wyłącza źródło do północy.
- **Uruchamianie:** worker co godzinę uruchamia źródła z `JOBRADAR_FETCH_SOURCES`. Ręcznie:
  `jobradar fetch --list` albo `jobradar fetch --source nofluffjobs`.
- **Deduplikacja:** ta sama oferta na kilku portalach to jeden rekord z kilkoma linkami.
  Zmienione oferty dostają nowy embedding, a nieaktualne wygasają.
- **Prywatność treści:** pełne opisy pobranych ofert służą tylko do embeddingów i nie są
  pokazywane w UI ani w API. Strona oferty linkuje do oryginału.
- **Panel:** `/app/sources` pokazuje stan źródeł, liczniki i historię uruchomień.
- **Wszystkie oferty:** `/app/offers` to lista aktywnych ofert od najnowszych z filtrami
  (źródło, technologia, poziom, tryb pracy, widełki, data dodania) i linkami do oryginałów.
  Sortowanie: od najnowszych albo po najwyższych widełkach.
- **Widełki w PLN:** kwoty w obcych walutach są przeliczane po kursie średnim NBP (tabela A).
  Kursy pobiera worker raz dziennie (i przy starcie), zapisuje w tabeli `exchange_rates`
  i nie pyta NBP ponownie tego samego dnia. Gdy NBP nie odpowiada, zostaje ostatni zapisany
  kurs. Filtr „widełki od” i sortowanie porównują kwoty w PLN, a strona pokazuje oryginał
  i przeliczenie („≈ 17 753–26 629 PLN”). Ręcznie: `jobradar rates`. Brak waluty oznacza PLN;
  waluta bez kursu nie jest zgadywana (oferta odpada z filtra widełek i trafia na koniec
  sortowania).
- **Dopasowania:** przełącznik „tylko prawdziwe oferty / wszystkie”. Lokalnie domyślnie
  prawdziwe, bo oferty demo są pisane pod typowe profile i zajmowałyby całą czołówkę.

## Autoryzacja
- **Logowanie:** przycisk „Wypróbuj demo” loguje jednym kliknięciem na konto demo. Sesja jest
  w podpisanym ciasteczku (HttpOnly, SameSite=Lax, opcjonalnie Secure), bez haseł.
- **Dopasowania i oceny** (`/cvs/{id}/…` oraz strony `/app/…`) są dostępne tylko dla
  zalogowanego właściciela CV. Cudze CV zwraca `404`, brak sesji zwraca `401` (API) albo
  przekierowanie (strony).
- **Zapis ofert** (`POST/PATCH/DELETE /offers`) wymaga tokena administratora
  (`Authorization: Bearer $JOBRADAR_ADMIN_API_TOKEN`). Sesja demo jest tylko do odczytu, a odczyt
  ofert jest publiczny.

## Dopasowanie ofert do CV
`GET /cvs/{cv_id}/matches?limit=10` zwraca oferty posortowane malejąco po podobieństwie
cosinusowym (`similarity` w zakresie -1..1) razem z danymi firmy. Endpoint wykonuje stałą
liczbę zapytań SQL (4) niezależnie od `limit`:
- użytkownik z sesji;
- sprawdzenie, czy CV należy do niego;
- stan embeddingu CV;
- jedno zapytanie po oferty z dołączonymi firmami, z wektorem CV pobieranym w podzapytaniu.

Wyszukiwanie jest dokładne (bez indeksu HNSW). Indeks przybliżony bierze ok. 40 najbliższych
kandydatów (`hnsw.ef_search`) i dopiero na nich stosuje `WHERE`. Gdy wśród nich były oferty
wygasłe, demo (przy „tylko prawdziwe”) albo martwe wiersze po wycofanych transakcjach,
aktywne oferty po cichu znikały z wyników. Przy kilku tysiącach ofert pełny skan trwa
milisekundy; indeks (z `hnsw.iterative_scan`) warto wrócić dopiero przy setkach tysięcy.
Pilnuje tego `tests/test_matching_exact.py`, a stałą liczbę zapytań test
`test_matches_query_count_is_constant`.
Jeśli wektor CV nie jest jeszcze policzony, endpoint zwraca `409` i zleca jego obliczenie.

## Ocena dopasowania przez LLM
`POST /cvs/{cv_id}/matches/assessments?limit=5` (maks. 10) bierze top N ofert z wyszukiwania
wektorowego. Dla każdej LLM zwraca wynik 0–100, mocne strony, braki w CV i krótkie uzasadnienie.
Oferty są zwracane od najwyższej oceny, a wyniki zapisują się w `match_results`.

- **Dostawca:** `JOBRADAR_LLM_PROVIDER=gemini` używa `gemini-2.5-flash` z wymuszonym schematem JSON
  i wyłączonym „thinking” (odpowiedź w około 1,5 s zamiast 8 s). Domyślny `fake` działa offline.
- **Prompt** (`match-v2`): instrukcje są po angielsku, ale odpowiedź zawsze po polsku, bo taki
  jest język interfejsu, nawet dla ofert po angielsku. Punkty to krótkie frazy rzeczownikowe
  (do 12 słów), bez formy osobowej i rodzaju gramatycznego, a uzasadnienie ma do 40 słów.
  Prompt zabrania anglicyzmów („gap”), urzędowych wypełniaczy i powtórzeń. Zmiana wersji
  promptu unieważnia cache.
- **Cache:** kluczem jest hash wersji promptu, modelu, tekstu CV i tekstu oferty. Powtórne
  zapytanie nie wywołuje LLM. Zmiana CV, oferty, modelu albo promptu unieważnia tylko te pary,
  których dotyczy.
- **Limit:** nowe wywołania LLM w oknie 24 h. Zwykłe konto ma limit na użytkownika
  (`JOBRADAR_LLM_DAILY_LIMIT_PER_USER`, domyślnie 30). Wspólne konto demo ma limit na adres IP
  (`JOBRADAR_LLM_DAILY_LIMIT_PER_IP`, domyślnie 20), żeby jeden odwiedzający nie wyczerpał
  dema innym. Wyniki z cache są darmowe. Po przekroczeniu limitu endpoint
  zwraca `429` i nie wykonuje żadnego wywołania. Wywołania, które się nie powiodły, nie są liczone.
  Rezerwacja limitu odbywa się pod blokadą doradczą Postgresa (`pg_advisory_xact_lock`) na
  kluczu limitu, więc równoległe żądania nie przekroczą limitu. Sprawdza to
  `tests/test_concurrency.py` na osobnych połączeniach z prawdziwymi commitami: bez blokady
  test wykrywa przekroczenie.
- **Błędy:** 429 i 5xx od dostawcy są ponawiane (do 3 prób). Częściowa awaria zwraca oferty
  bez oceny, a całkowita kończy się kodem `503`.

### Przycisk „Oceń AI” w interfejsie
Na stronie oferty ocena działa w tle, bez blokowania żądania HTTP:
1. `POST /app/cvs/{cv}/offers/{offer}/assessment` sprawdza cache. Jeśli oceny nie ma, rezerwuje
   jedno wywołanie z limitu i zleca zadanie arq `assess_match`. Identyfikator zadania jest
   deterministyczny (CV, oferta, hash wejścia), więc podwójne kliknięcie nie uruchamia
   drugiego zadania ani nie pobiera drugiej opłaty z limitu.
2. Odpowiedź to fragment HTML ze spinnerem, który co 2 s odpytuje `GET …/assessment?job=…`
   (HTMX). Gdy wynik jest w bazie, serwer zwraca ocenę i odpytywanie się kończy.
3. Jeśli zadanie się nie powiedzie albo kolejka jest niedostępna, rezerwacja wraca do limitu,
   a użytkownik widzi komunikat z przyciskiem „Spróbuj ponownie”. Po około 2 minutach
   odpytywanie się poddaje.

## Model danych
| Tabela | Opis |
|---|---|
| `users` | użytkownicy (flaga `is_demo` dla konta demo) |
| `cvs` | CV użytkownika: treść + embedding (`vector(1024)`) |
| `companies` | firmy publikujące oferty |
| `job_offers` | oferty: opis, tryb pracy, widełki, embedding (wyszukiwanie dokładne, cosine) |
| `match_results` | wynik dopasowania CV ↔ oferta: podobieństwo wektorowe + ocena LLM (wynik, mocne strony, braki, uzasadnienie, model, klucz cache) |
| `exchange_rates` | kursy średnie NBP (tabela A) per waluta i dzień, do przeliczania widełek na PLN |
| `applications` | tracker: oferta zapisana przez użytkownika, status, notatki, data zmiany statusu i follow-upu |
| `application_events` | historia wpisu w trackerze (utworzenie, zmiany statusu, notatki, follow-upy) |
| `daily_reports` | codzienne raporty: dzień, próg, liczba ofert i przypomnień, kanały wysyłki, treść HTML |
| `tech_aliases` | cache odpowiedzi LLM: nieznany tag oferty → kanoniczna technologia (albo „nie technologia”) |
| `relevance_labels` | ręczne etykiety trafności par CV–oferta (0/1/2) dla `jobradar eval` |
| `interview_preps` | pytania na rozmowę dla pary CV–oferta (cache po hashu wejścia) |
| `llm_usage` | każde wywołanie LLM: użytkownik, model, tokeny, czas (limit dzienny, koszty) |

## Decyzje techniczne
- **Dokładne k-NN zamiast HNSW.** Indeks przybliżony filtruje dopiero po pobraniu ok. 40
  kandydatów, więc przy filtrach (aktywne, tylko prawdziwe) oferty potrafiły znikać z wyników.
  Przy tysiącach ofert pełny skan trwa milisekundy; indeks ma sens przy setkach tysięcy.
- **Reciprocal Rank Fusion w wyszukiwarce.** Wynik `ts_rank_cd` i odległość cosinusowa mają
  różne skale; RRF łączy pozycje, a nie wyniki, więc niczego nie trzeba kalibrować. Całość to
  jedno zapytanie SQL, bez drugiego silnika wyszukiwania (Elasticsearch byłby przesadą).
- **Bez słownika polskiego.** Postgres go nie ma, a instalacja słownika ispell komplikuje obraz
  i chart. Własna konfiguracja `simple` + `unaccent` i dopasowanie prefiksu pokrywają typową
  odmianę, a resztę łapie część semantyczna.
- **Ewaluacja na listach skondensowanych.** Etykiety są niepełne; liczenie nieocenionych ofert
  jako nietrafionych karałoby metodę, która znajduje rzeczy spoza puli. Raport podaje więc
  też odsetek ocenionych ofert w top 10, żeby było widać, na ilu danych stoi wynik.
- **LLM w tle, z cache i limitem.** Ocena trwa sekundy i kosztuje, więc idzie przez arq.
  Deterministyczne `job_id` blokuje podwójne kliknięcia, cache po hashu (prompt, model, teksty)
  sprawia, że ta sama para nie kosztuje drugi raz, a limit jest rezerwowany pod blokadą
  doradczą Postgresa, żeby równoległe żądania go nie przekroczyły.
- **Fikcyjny dostawca jako domyślny.** `fake` dla embeddingów i LLM daje deterministyczne
  wyniki offline, więc testy, CI i pierwsze uruchomienie nie potrzebują klucza.
- **Migracje jako Job, nie hook Helma.** Hook `pre-install` ruszyłby przed Postgresem z tego
  samego wydania. Job ma nazwę z numerem rewizji, a api i worker czekają w init containerze,
  aż schemat osiągnie wersję, której oczekuje ich kod (`jobradar wait-for-db --migrated`).
- **Metryki na osobnym porcie.** Ingress z prefiksem `/` wystawiłby `/metrics` publicznie;
  osobny port widzi tylko Prometheus wewnątrz klastra.
- **Widełki w PLN po kursie NBP.** Filtr i sortowanie porównują kwoty w jednej walucie; kurs
  jest zapisywany w bazie raz dziennie, a waluta bez kursu nie jest zgadywana.
- **Oferty z portali tylko dla właściciela.** Scrapery działają z robots.txt, uczciwym
  User-Agentem i zatrzymaniem przy blokadzie, a ich oferty filtruje jedna reguła
  (`jobradar.visibility`, pilnują jej testy): widzi je tylko konto właściciela. Publiczne demo
  korzysta z seeda i oficjalnych API, a pełne opisy ofert nigdy nie są pokazywane.
- **HTMX zamiast SPA.** Jeden proces, jeden język, strony renderowane na serwerze; interakcje
  (ocena AI, tracker, etykiety) to fragmenty HTML; tracker działa też bez JavaScriptu.
- **Wspólne konto demo i gość na 24 h.** Rekruter loguje się jednym kliknięciem, nie może
  zmieniać ofert, limit LLM dla demo jest liczony na IP, a dane gościa (CV, adresy IP w limitach) usuwa zadanie
  cykliczne po dobie.
