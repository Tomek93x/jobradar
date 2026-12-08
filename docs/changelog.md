# Changelog

Krótkie podsumowania etapów planu rozwoju (najnowsze na górze). Szczegóły w historii commitów.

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
