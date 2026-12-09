# Changelog

Krótkie podsumowania etapów planu rozwoju (najnowsze na górze). Szczegóły w historii commitów.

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
