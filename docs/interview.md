# Pytania rekrutacyjne o JobRadar

20 pytań, które rekruter albo inżynier może zadać o ten projekt, z krótkimi odpowiedziami
opartymi na kodzie. Przy każdej odpowiedzi jest odnośnik do miejsca, które ją potwierdza.
Szersze uzasadnienia: README, sekcja „Decyzje techniczne”.

---

## Architektura

### 1. Jak wygląda architektura aplikacji?
- **Dwa procesy z tego samego obrazu:** API (FastAPI) i worker arq.
- **API** renderuje strony (Jinja2 + HTMX) i wystawia REST. Wszystko, co wolne albo płatne
  (embeddingi, oceny LLM, pytania na rozmowę, pobieranie ofert), zleca do kolejki w Redisie.
- **Worker** wykonuje te zadania oraz crony: oferty co godzinę, kursy NBP, raport dzienny,
  sprzątanie gości.
- **PostgreSQL** trzyma wszystko, także wektory (pgvector), indeks pełnotekstowy i cache LLM;
  Redis jest tylko kolejką.
- Kod: `main.py`, `worker.py`; diagram w README.

### 2. Dlaczego HTMX, a nie React?
- Jeden język i jeden proces; strony renderuje serwer, więc nie ma drugiego API dla SPA ani
  duplikacji walidacji.
- Interaktywność to podmiana fragmentów HTML: np. „Oceń AI” zwraca fragment ze spinnerem,
  który co 2 s odpytuje endpoint, aż w bazie pojawi się wynik (`web/`, szablony `_*.html`).
- Tracker działa też bez JavaScriptu (strzałki to zwykłe formularze).

### 3. Jak działa ocena LLM, żeby nie blokować żądań i nie płacić dwa razy?
- **W tle:** zadanie arq, a strona odpytuje o wynik.
- **Cache:** kluczem jest SHA-256 z wersji promptu, modelu, tekstu CV i tekstu oferty
  (`services/assessment.py`, `input_hash_for`). Zmiana któregokolwiek unieważnia tylko tę parę.
- **Brak podwójnych zadań:** `job_id` jest deterministyczny (CV, oferta, hash wejścia,
  `assessment_job_id`), więc podwójne kliknięcie nie tworzy drugiego zadania.
- **Ponowienia:** błędy przejściowe (429, 5xx, sieć) są ponawiane z backoffem
  (`llm/gemini.py`), a błąd zwraca rezerwację limitu.

---

## SQL i baza danych

### 4. Jak wygląda zapytanie dopasowujące oferty do CV?
- Jedno zapytanie: `ORDER BY embedding <=> (SELECT embedding FROM cvs WHERE id = …)`.
- Wektor CV jest w podzapytaniu skalarnym, więc nigdy nie trafia do Pythona.
- Firma jest dołączona przez `joinedload`, a filtry (aktywne, „tylko prawdziwe”) są w `WHERE`.
- Kod: `repositories/matching.py`, `top_offers_for_cv`.

### 5. Jak wykrywasz i zapobiegasz N+1?
- **Fixture `query_counter`** (`tests/conftest.py`) podpina się pod `before_cursor_execute`
  i zapisuje każde zapytanie SQL.
- **Testy sprawdzają stałą liczbę zapytań:** dopasowania 4 niezależnie od `limit`
  (`test_matches_query_count_is_constant`), strona „Rynek” 7
  (`test_market_page_runs_a_fixed_number_of_queries`).
- **W kodzie:** relacje ładowane jawnie (`joinedload`/`selectinload` w repozytoriach),
  a agregaty liczone w SQL, nie w pętli.
- **Async pomaga:** leniwe ładowanie w SQLAlchemy async rzuca `MissingGreenlet`, więc
  zapomniany `joinedload` kończy się błędem, a nie cichymi zapytaniami. Test dopasowań
  (`tests/test_api_matches.py`) czyści sesję przez `expunge_all()`, żeby wynik nie pochodził
  z mapy tożsamości.

### 6. Pokaż ciekawsze zapytanie SQL.
Strona „Rynek” (`repositories/market.py`):
- kwartyle widełek przez `percentile_cont(…) WITHIN GROUP`;
- `rank()` do wyboru najczęstszych technologii;
- średnia krocząca z 4 tygodni (`AVG … ROWS 3 PRECEDING`);
- `lag()` do zmiany tydzień do tygodnia.

Kwoty są przeliczane na PLN w tym samym zapytaniu: podzapytanie z najnowszymi kursami NBP
(`services/fx.py`, `latest_rates_subquery`, `pln_amount`).

### 7. Jak działa wyszukiwarka hybrydowa?
- **Pełny tekst:** generowana kolumna `tsvector` z indeksem GIN (`models/offer.py`) i wagami
  tytuł A, tagi B, opis C, ranking `ts_rank_cd`.
- **Semantyka:** odległość cosinusowa embeddingu zapytania.
- **Fuzja RRF:** `score = Σ 1/(60 + pozycja)` w jednym zapytaniu: dwa CTE z `row_number()`
  i `FULL OUTER JOIN` (`repositories/search.py`).
- **Dlaczego RRF:** łączy pozycje, nie wyniki, więc nie trzeba kalibrować dwóch różnych skal.

### 8. Postgres nie ma słownika polskiego. Co z odmianą?
- Własna konfiguracja `jobradar_simple`: `simple` za filtrem `unaccent` (migracja
  `c4fab022b862`), więc „zrodla” znajduje „źródła”.
- Odmianę przybliża dopasowanie prefiksu: słowa od 7 liter tracą 2 ostatnie, więc
  „programisty” znajduje „programista”.
- Resztę łapie część semantyczna. Słownik ispell w obrazie Postgresa skomplikowałby wdrożenie
  bez wyraźnego zysku.

### 9. Jak chronisz limit wywołań LLM przed wyścigiem?
- Rezerwacja limitu odbywa się pod `pg_advisory_xact_lock(hashtext(klucz))`
  (`services/assessment.py`): blokada na klucz użytkownika albo IP, zwalniana z transakcją.
- `tests/test_concurrency.py` uruchamia równoległe rezerwacje na osobnych połączeniach
  z prawdziwymi commitami. Bez blokady test wykrywa przekroczenie limitu, a różne IP nie
  blokują się nawzajem.

---

## pgvector i embeddingi

### 10. Dlaczego dokładne k-NN, a nie indeks HNSW?
- HNSW bierze ok. 40 najbliższych kandydatów (`hnsw.ef_search`) i dopiero na nich stosuje
  `WHERE`. Gdy czołówkę zajmowały oferty wygasłe albo demo, aktywne oferty po cichu znikały
  z wyników.
- Przy tysiącach ofert pełny skan trwa milisekundy.
- `tests/test_matching_exact.py` pilnuje, że aktywne oferty są znajdowane nawet za wieloma
  bliższymi, odfiltrowanymi.
- Do indeksu (z `hnsw.iterative_scan`) warto wrócić przy setkach tysięcy ofert.

### 11. Co się dzieje, gdy oferta zmieni się w trakcie liczenia embeddingu?
- Worker zapamiętuje `updated_at` przy odczycie tekstu i zapisuje wektor warunkowo:
  `UPDATE … WHERE id = … AND updated_at = <odczytane>` (optimistic concurrency,
  `embeddings/indexing.py`). Jeśli oferta zmieniła się w trakcie, wektor jest odrzucany,
  a oferta zostaje do przeliczenia.
- Zapis wektora nie zmienia `updated_at`, bo embedding to dane pochodne, nie zmiana treści.
- Test: `test_concurrent_edit_is_not_overwritten_with_stale_vector`
  (`tests/test_embedding_jobs.py`).

### 12. Jak testujesz bez klucza Gemini?
- Dostawca `fake` jest domyślny: deterministyczne wektory z hashing tricku i deterministyczny
  „LLM”. Testy, CI i pierwsze uruchomienie działają offline.
- Test z prawdziwym Gemini jest opcjonalny (`JOBRADAR_GEMINI_LIVE_TEST=1`).
- Po zmianie modelu `jobradar embed --reset` przelicza wszystko.

### 13. Skąd wiesz, że dopasowanie działa dobrze?
- Narzędzie do ręcznych etykiet (pasuje / częściowo / nie pasuje) i polecenie
  `jobradar eval`, które liczy nDCG@10 i P@5 dla trzech metod (`services/evaluation.py`).
- Etykiety są niepełne, więc metryki liczone są na listach skondensowanych (Sakai 2007),
  z odsetkiem ocenionych ofert w top 10.
- Wynik na danych demo: embeddingi nDCG@10 0,909, hybryda 0,782 (przy 60% ocenionych),
  embeddingi + LLM 0,884. Szczegóły i wnioski: `docs/evaluation.md`.

---

## Kubernetes i wdrożenie

### 14. Jak wygląda wdrożenie?
- VPS z k3s, chart Helm `deploy/helm/jobradar`, Traefik jako Ingress, TLS z Let's Encrypt
  przez cert-managera.
- Wspólny Postgres z pgvector i Redis w przestrzeni `infra`; każda aplikacja ma własną bazę
  i rolę (`deploy/server/create-app-db.sh`).
- Obraz budowany w CI i publikowany w GHCR jako `sha-<commit>`; wdrożenie to
  `helm upgrade --set image.tag=sha-…`. Instrukcja: `docs/deploy.md`.

### 15. Jak rozwiązałeś migracje w Kubernetesie?
- Job z numerem rewizji wydania (`migrate-job.yaml`), nie hook Helma: hook `pre-install`
  ruszyłby, zanim istnieje Postgres z tego samego wydania.
- API i worker czekają w init containerze na `jobradar wait-for-db --migrated`, czyli na
  schemat w wersji head, której oczekuje ich kod (`db/readiness.py`).
- Sondy: `/health` (liveness) i `/ready` (baza odpowiada, inaczej 503).

### 16. Jak jest zbudowany obraz Dockera?
- Wieloetapowy: zależności w osobnej warstwie (instalowane przez pakiet-zaślepkę, więc zmiana
  kodu nie przebudowuje zależności), w obrazie końcowym tylko virtualenv, kod i migracje.
- Użytkownik bez roota ze stałym UID 10001 (wymagane przez `runAsNonRoot`), system plików
  tylko do odczytu i `capabilities: drop ALL` w chartcie.
- uvicorn z `--proxy-headers`, więc za Traefikiem linki i cookie `Secure` są poprawne.

### 17. Jak monitorujesz aplikację?
- Metryki Prometheus: czasy odpowiedzi per szablon trasy, zadania workera per wynik, tokeny
  i szacowany koszt LLM, wyniki pobierania ofert (`metrics.py`).
- W klastrze metryki API są na osobnym, wewnętrznym porcie, bo Ingress z prefiksem `/`
  wystawiłby `/metrics` publicznie; publicznie `/metrics` zwraca 404.
- Logi JSON z `request_id`; dashboard Grafany generowany skryptem, a test pilnuje, że używa
  tylko istniejących metryk.

---

## Bezpieczeństwo i prywatność

### 18. Jak zabezpieczyłeś aplikację?
- **Sesja:** podpisane ciasteczko (`SessionMiddleware`), HttpOnly, `SameSite=Lax` (podstawowa
  ochrona przed CSRF), `Secure` w produkcji.
- **Właściciel danych:** cudze CV zwraca 404, nie 403, więc nie da się sprawdzić, czy istnieje.
- **Tokeny:** zapis ofert wymaga tokena administratora; tokeny są porównywane przez
  `secrets.compare_digest` (`auth.py`, `api/metrics.py`).
- **Limity:** dzienne limity LLM na użytkownika, a dla demo i gości na IP.
- **Sekrety:** tylko w zmiennych środowiskowych i obiekcie Secret w klastrze, szyfrowanym na
  dysku przez k3s; nigdy w repozytorium.
- **Serwer:** SSH tylko kluczem, ufw (22/80/443), fail2ban, automatyczne aktualizacje.

### 19. Co z RODO przy CV gości?
- Gość dostaje tymczasowe konto z `expires_at`. Zadanie cykliczne `purge_guests` co 15 minut
  usuwa po 24 h konto, CV, dopasowania i oceny (kaskada).
- Usuwa też wiersze limitów z adresami IP starsze niż 24 h, bo IP to dane osobowe.
- Przycisk „Usuń moje CV teraz” działa od razu, a formularz informuje, że tekst trafia do
  Google Gemini (wymagana zgoda).

---

## Decyzje

### 20. Jak pobierasz prawdziwe oferty i komu je pokazujesz?
- **Prywatnie:** scrapery portali działają także na serwerze, ale ich oferty widzi i dopasowuje
  tylko konto właściciela. Reguła jest w jednym miejscu (`visibility.py`): każde zapytanie
  o oferty dostaje flagę `private`, a testy w `tests/test_private_offers.py` sprawdzają, że
  demo, goście i publiczne API ich nie widzą.
- **Zasady ruchu:** robots.txt czytany przy każdym uruchomieniu (własny parser zgodny
  z RFC 9309), uczciwy User-Agent z kontaktem, brak cookies, przerwa między zapytaniami.
  403, 429 albo CAPTCHA wyłącza źródło do północy.
- **Portale z Cloudflare** są oznaczone jako niedostępne: obejście zabezpieczeń nie wchodzi
  w grę (`docs/sources.md`).
- **Publiczne demo:** oficjalne API (Arbeitnow, Adzuna) i dane demo.
- **Deduplikacja:** odcisk z firmy, tytułu i lokalizacji (`services/ingest.py`); ta sama
  oferta z kilku portali to jeden rekord z kilkoma linkami.
- **Prywatność treści:** pełne opisy służą tylko do embeddingów i nie są pokazywane w UI ani
  w API.
