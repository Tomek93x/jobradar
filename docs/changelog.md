# Changelog

Krótkie podsumowania etapów planu rozwoju (najnowsze na górze). Szczegóły w historii commitów.

## Scrapery portali na produkcji, oferty tylko dla właściciela

- **No Fluff Jobs i Just Join IT na serwerze:** blokada `JOBRADAR_ENVIRONMENT=local` zdjęta po
  próbnym Jobie w klastrze (3 oferty z każdego portalu, bez blokady); portal działa, gdy jest
  w `JOBRADAR_FETCH_SOURCES`, co najwyżej co 6 h. No Fluff Jobs czyta tylko oferty z Pythonem.
- **Oferty z portali prywatne:** widzi i dopasowuje je tylko właściciel (`users.is_owner`,
  logowanie tokenem admina na `/owner/login`, stałe CV); demo, goście i `GET /offers` widzą
  tylko API i demo. Panel źródeł pokazuje im portale jako „prywatne”.
- **Ponowienia z backoffem:** błędy sieci i 5xx ponawiane 2 razy (10 s, 20 s); 403/429 nigdy.
  Awaria jednego źródła to uruchomienie „błąd”, pozostałe działają dalej.

## Just Join IT przez listy kategorii

- **Just Join IT działa lokalnie:** adapter czyta listy kategorii (`python`, `data`, `devops`,
  `ai`) zamiast sitemapu, którego host odpowiada 403; adresy ofert z `ItemList` w danych
  Next.js, oferty z JSON-LD. Sprawdzone na żywo 2026-12-17: 18 nowych ofert, bez blokady.
- **RocketJobs niepotrzebny:** jego kategoria IT przekierowuje na Just Join IT, więc źródło jest
  oznaczone jako niedostępne z tym powodem.
- **Nowy test:** klasy scraperów same odmawiają pracy w produkcji, także z pominięciem rejestru.

## Demo produkcyjne: prawdziwe oferty i teksty dla odwiedzających

- **Przełącznik „Tylko prawdziwe”** w publicznym demo pojawia się dopiero, gdy jakaś prawdziwa
  oferta ma embedding (jedno zapytanie `EXISTS`, tylko w widoku „Wszystkie”); domyślnie
  „Wszystkie (z demo)”.
- **Bez poleceń CLI i ścieżek z repo w produkcji:** podpowiedzi `jobradar …`, `.env`
  i `JOBRADAR_ENVIRONMENT` tylko lokalnie; odwiedzający widzi zwykły tekst.
- **Arbeitnow:** opcja `JOBRADAR_ARBEITNOW_REMOTE_EUROPE` (w produkcji włączona) dodaje zdalne
  oferty IT z Europy z lokalizacją „Zdalnie (UE)”; oferty zdalne tylko z USA itp. odpadają.
- **Adzuna gotowa:** włączona w produkcji; dopóki nie ma kluczy, cykliczne pobieranie ją
  pomija bez wpisu w historii przebiegów.

## Wdrożenie produkcyjne (tomaszherman.eu)

- **Serwer** (Contabo, Ubuntu 24.04): ufw (z zewnątrz tylko 22, 80, 443), fail2ban,
  automatyczne aktualizacje bezpieczeństwa, SSH tylko kluczem (root bez hasła). Skrypty
  w `deploy/server/`.
- **Decyzja:** zamiast osobnego użytkownika `deploy` używany jest istniejący `admin` (sudo,
  klucz), bo właściciel wyłączył już roota; drugi użytkownik z tymi samymi uprawnieniami nic
  by nie dawał.
- **k3s 1.37** z szyfrowaniem Secrets na dysku, cert-manager, wspólny `ClusterIssuer`.
- **Układ pod wiele aplikacji** (`deploy/infra/`): jeden Postgres z pgvector i jeden Redis
  z hasłem w przestrzeni `infra`; baza i rola na aplikację (`create-app-db`, hasło przez
  stdin, rozszerzenia zakłada superużytkownik).
- **JobRadar** na https://jobradar.tomaszherman.eu (`deploy/helm/values-prod.yaml`): wspólna
  baza i Redis, tylko Arbeitnow, scrapery zablokowane (sprawdzone na serwerze), seed demo
  i embeddingi Gemini w Jobie migracji.
- **Portfolio** na https://tomaszherman.eu (`deploy/portfolio/`): statyczna strona w nginx bez
  roota, jasny i ciemny motyw.
- **Kopie zapasowe:** codziennie `pg_dump` każdej bazy i role, 7 dni; pobranie przez `scp`
  i odtworzenie sprawdzone.
- **Sekrety:** `.env.prod` i `.env.infra` (w `.gitignore`) trafiają do klastra przez stdin SSH,
  bez wyświetlania.

## Podsumowanie: README i lista dla właściciela

- **README:** sekcje „Demo”, „Co umie”, diagram architektury (Mermaid), galeria 12 zrzutów
  (9 widoków desktop i 3 na telefon), „Decyzje techniczne”.
- **Zrzuty:** `scripts/screenshots.py` pokazuje tylko dane demo (bez pobranych ofert
  i prawdziwych CV), tworzy wpisy w trackerze na potrzeby zrzutu i usuwa je na końcu,
  a na każdej stronie sprawdza przepełnienie w poziomie.
- **Poprawka (znaleziona przez ten skrypt):** na telefonie menu po zalogowaniu poszerzało
  stronę o 51 px. Teraz zawija się pod logo.
- **`docs/todo-owner.md`:** uporządkowana lista z checkboxami: publiczne demo (VPS, domena,
  GHCR, sekrety, klucz Gemini, e-mail Let's Encrypt, kopie zapasowe), decyzje, ewaluacja
  na prawdziwym CV i opcje lokalne.

## Etap 9: przygotowanie wdrożenia

- **Dockerfile produkcyjny:**
  - wieloetapowy, z warstwą zależności oddzieloną od kodu;
  - użytkownik bez roota ze stałym UID 10001 (dla `runAsNonRoot`);
  - `--proxy-headers`, zaufane proxy z `FORWARDED_ALLOW_IPS`; `HEALTHCHECK`.
- **Gotowość:** `/ready` sprawdza bazę, a `jobradar wait-for-db [--migrated]` czeka na bazę
  i na schemat w wersji head (init containers).
- **Metryki API na osobnym porcie** (`JOBRADAR_API_METRICS_PORT`): Ingress z prefiksem `/`
  wystawiłby `/metrics` publicznie, a tak publiczny port zwraca 404.
- **Chart Helm `deploy/helm/jobradar`:**
  - api, worker (Recreate), migracje jako Job na rewizję (nie hook: przy pierwszej
    instalacji hook ruszyłby przed Postgresem);
  - Postgres z pgvector, Redis;
  - Ingress Traefik z TLS z cert-managera i opcjonalnym ClusterIssuer Let's Encrypt;
  - Secret tylko przez `existingSecret` (`secrets.create` do testów lokalnych);
  - opcjonalnie Prometheus (wykrywanie podów, RBAC tylko w namespace) i Grafana
    z dashboardem;
  - `securityContext`: bez roota, system plików tylko do odczytu, `drop ALL`.
- **Test na k3d** (k3s 1.35, Helm 4.3, cert-manager z self-signed issuerem):
  - instalacja i upgrade działają;
  - przez HTTPS `/health` i `/ready` dają 200, a `/metrics` 404;
  - cookie ma flagę `Secure`, linki zaczynają się od `https://`;
  - Prometheus widzi api i worker jako `up`.
- **CI:** job `chart` z `helm lint` i kubeconform.
- **`docs/deploy.md`:** VPS z Ubuntu, domena i DNS, zabezpieczenie serwera, k3s, Helm,
  cert-manager, obraz z GHCR, sekrety, instalacja, sprawdzenie, aktualizacje i rollback,
  kopie zapasowe, monitoring, rozwiązywanie problemów, test na k3d.
- **Poprawka:** generator dashboardu zapisuje LF (wcześniej plik powstał z CRLF na
  Windows) i aktualizuje kopię w chartcie, a test pilnuje, żeby obie były zgodne.

## Etap 8: ewaluacja dopasowania

- **Narzędzie „Ocena trafności”:** etykiety pasuje / częściowo / nie pasuje (HTMX),
  tabela `relevance_labels`. Pula do oceny łączy obie metody i jest ułożona neutralnie.
  W produkcji konto demo jest tylko do odczytu, bo jest współdzielone.
- **`jobradar eval`:** nDCG@10 i P@5 dla embeddingów, hybrydy i embeddingów z oceną LLM.
  - Listy skondensowane (etykiety niepełne) z odsetkiem ocenionych w top 10.
  - `--assess` dociąga brakujące oceny LLM i przy wyczerpanym limicie liczy na zapisanych.
  - `--output` wpisuje tabelę do `docs/evaluation.md` między znaczniki.
- **Etykiety demo:** 50 etykiet dla CV demo (kryteria w pliku), ładowane przez seed bez
  nadpisywania zmian zrobionych w aplikacji.
- **Wynik:** embeddingi nDCG@10 0,909, hybryda 0,782, embeddingi + LLM 0,884. Lista
  dopasowań zostaje przy embeddingach, pełny tekst przy wyszukiwarce, a LLM jako
  wyjaśnienie.
- **Poprawka:** ewaluacja ładuje firmę oferty z wyprzedzeniem, bo leniwe ładowanie
  w async wywracało polecenie. Test na pustej mapie tożsamości teraz to łapie.

## Etap 7: wyszukiwarka hybrydowa

- **Pełny tekst:** kolumna generowana `search_vector` (tytuł, tagi, opis; wagi A/B/C)
  z indeksem GIN. Plan zapytania potwierdza użycie indeksu.
- **Polski bez słownika:** konfiguracja `jobradar_simple` (`simple` + `unaccent`)
  i dopasowanie prefiksów z lekkim przycięciem końcówek. Do tego konfiguracja `english`
  ze stemmingiem.
- **Fuzja:** Reciprocal Rank Fusion (k = 60) z wyszukiwaniem wektorowym, w jednym
  zapytaniu SQL.
- **Na stronie:** pole wyszukiwania na „Wszystkie oferty” (filtry nadal działają) i przy
  każdym wyniku pozycja na obu listach.
- **Odporność:** embedding zapytania ma cache LRU. Gdy API embeddingów nie odpowiada,
  działa sam pełny tekst.
- **Decyzja:** nie instalujemy słownika ispell dla polskiego. Wymagałby własnego obrazu
  Postgresa, a przy ofertach pisanych w większości po angielsku i części semantycznej
  zysk byłby niewielki.

## Etap 6: przygotowanie do rozmowy

- **Pytania na rozmowę:** na stronie oferty LLM generuje 10 prawdopodobnych pytań
  technicznych z uzasadnieniem i wskazówkami. Bierze pod uwagę wymagania oferty i braki
  w CV.
- **Jak ocena AI:** zadanie w workerze (`prepare_interview`), polling HTMX, limit dzienny
  rezerwowany z góry i zwalniany przy błędzie, deterministyczne `job_id`, cache
  w `interview_preps` po hashu wejścia, metryki LLM pod `kind="interview"`.
- **Fallback bez klucza:** `JOBRADAR_LLM_PROVIDER=fake` daje deterministyczne pytania
  (testy, lokalnie).
- **Poprawka braków:** tagi ofert spoza słownika (np. „API”, „Gerrit”) uznajemy za obecne
  w CV, jeśli CV zawiera je jako całe słowo. Wcześniej „API” było „brakiem” w CV backend
  developera. Dotyczy też strony „Braki w CV”.
- **Sprawdzone na żywo:** Gemini wygenerował 10 pytań dla prawdziwej oferty.

## Etap 5: braki w CV i statystyki rynku

- **Ekstrakcja technologii:**
  - słownik z synonimami i listą „nie-technologii”;
  - LLM tylko dla tagów spoza słownika, partiami i z limitem;
  - wynik w cache (`tech_aliases`), a skutek w `job_offers.skills`.
- **Korekty po teście na żywych danych:** polskie „jest” liczone było jako framework Jest,
  stąd wykluczenia z wyszukiwania w tekście i nowa pozycja „AI/ML”. Naprawiony też błąd
  `None` zapisywanego jako JSON null zamiast SQL NULL (`none_as_null`).
- **Strona „Braki w CV”:** technologie z 50 najlepiej dopasowanych ofert, których nie ma
  w CV, z procentem ofert. Przełącznik prawdziwe / wszystkie.
- **Strona „Rynek”:**
  - kwartyle widełek (PLN, kurs NBP) per poziom, technologia, miasto i tryb pracy;
  - trend tygodniowy ze średnią kroczącą i zmianą tydzień do tygodnia;
  - funkcje okna `rank`, `avg over rows`, `lag`;
  - stała liczba zapytań, sprawdzona testem; wartości kwartyli sprawdzone względem
    `statistics.quantiles`;
  - wykresy Chart.js z widokiem tabeli.
- **Stopka:** „oferty demo i ich firmy są fikcyjne”, bo lokalnie są też prawdziwe oferty.

## Etap 4: codzienny raport

- **Zadanie cykliczne** raz dziennie, raz na użytkownika i dzień. Zbiera nowe oferty powyżej
  progu dopasowania (jedno zapytanie po wszystkich CV użytkownika; każda oferta raz, przy
  najlepszym CV) i przypomnienia o follow-upie z trackera.
- **Próg** to ustawienie użytkownika na stronie `/app/reports`; domyślny pochodzi z `.env`.
- **Kanały:** e-mail (SMTP ze STARTTLS) i Telegram (Bot API). Wysyłka tylko przy
  skonfigurowanych danych i niepustym raporcie. Błąd kanału jest zapisany przy raporcie,
  bez tokenu.
- **Tryb zastępczy bez danych dostępowych:** raport w bazie (strona `/app/reports`) i plik
  HTML w `reports/`. Przycisk „Wygeneruj teraz” działa bez wysyłki.
- **Drobna poprawka:** równe widełki pokazują się jako jedna kwota, a nie zakres
  „21 000–21 000”.

## Etap 3: tracker aplikacji

- **Tablica kanban** `/app/tracker` z pięcioma statusami: zapisana, wysłane CV, rozmowa,
  oferta, odmowa. Karty przenosi się przeciąganiem (HTMX) albo strzałkami, które działają
  bez JavaScriptu. Przeciąganie sprawdzone w Chrome (Playwright).
- **Karta wpisu:** notatki (limit 5000 znaków), zmiana statusu, historia z datami.
- **Przycisk „+ Do trackera”** na liście ofert i przy dopasowaniu. Zapisana oferta pokazuje
  swój status.
- **Przypomnienie o follow-upie** po 7 dniach bez zmiany statusu, tylko dla ofert czekających
  na pracodawcę (wysłane CV, rozmowa). „Zapisana” czeka na Ciebie, a oferta i odmowa są
  końcowe. Przycisk „Wysłany” liczy 7 dni od nowa.
- **Tabele** `applications` i `application_events`. Usunięcie gościa (RODO) kasuje kaskadowo
  jego tracker.

## Etap 2: monitoring

- **Metryki Prometheus:** czas odpowiedzi endpointów, liczba i czas zadań workera,
  wywołania LLM i embeddingów, tokeny, szacowany koszt oraz wyniki pobierania ofert per
  źródło. API wystawia `/metrics` (opcjonalnie za tokenem), worker własny port 9101.
- **Instrumentacja przez wrappery** (`InstrumentedScorer`, `InstrumentedEmbeddingProvider`,
  `@instrument_job`), bez zmian w kodzie dostawców.
- **Etykieta zadania to `task`:** `job` jest zajęte przez Prometheusa.
- **Logi JSON z `request_id`** (nagłówek `X-Request-ID`). Middleware loguje każde zapytanie
  z czasem, a dostęp uvicorna jest wyłączony, żeby wpisy się nie dublowały.
- **Profil `monitoring` w Compose:** Prometheus i Grafana z dashboardem provisionowanym
  z repo. Konfiguracja Prometheusa jest montowana jako katalog, bo pojedynczy plik nie
  montuje się niezawodnie w Docker Desktop.

## Etap 1: CI

- **Workflow GitHub Actions** z trzema zadaniami:
  - lint (ruff, format, mypy);
  - testy z pokryciem na Postgresie z pgvector jako service;
  - build obrazu Dockera, publikowanego do GHCR po zielonych testach na `main`.
- **Odznaki CI i pokrycia** w README. Badge pokrycia generuje
  `python-coverage-comment-action` na osobnej gałęzi danych, bez zewnętrznych kont
  (Codecov itp.). Pokrycie lokalnie: 94% (z gałęziami).

## Etap 0: porządki

- **Niestabilny test naprawiony u źródła.** Pełny zestaw testów uruchomiony wielokrotnie
  z zapisem nazw padających testów. Raz na kilkanaście przebiegów padał
  `test_cv_page_lists_matches_with_readable_scale`: na liście dopasowań brakowało oferty.
  Przyczyna leżała w indeksie HNSW (pgvector). Wyszukiwanie przybliżone bierze ok. 40
  kandydatów i dopiero na nich stosuje `WHERE`, więc martwe wiersze po wycofanych
  transakcjach testów wypychały z wyników żywe oferty. Czy Postgres użyje indeksu, zależało
  od statystyk z ANALYZE uruchamianego przez autovacuum, stąd losowość.
- **Ten sam błąd był w aplikacji.** Przy „tylko prawdziwe oferty” 50 ofert demo zajmowało
  kandydatów indeksu, a wygasłe oferty robiły to samo. Indeks usunięty, wyszukiwanie jest
  dokładne. Przy tej skali (tysiące ofert) trwa milisekundy. Przetestowano też
  `hnsw.iterative_scan`: nadal gubił wyniki. Test regresyjny `tests/test_matching_exact.py`
  wymusza plan z indeksem.
- **Widełki w PLN po kursie średnim NBP.** Worker pobiera tabelę A raz dziennie, zapisuje ją
  w tabeli `exchange_rates` i przy awarii NBP zostaje przy ostatnim kursie. Filtr „widełki od”
  i nowe sortowanie „najwyższe widełki” liczą w PLN. Strony pokazują oryginał
  i przeliczenie. Nowe polecenie: `jobradar rates`.
