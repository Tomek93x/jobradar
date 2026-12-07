# JobRadar

Projekt portfolio: aplikacja webowa, która **dopasowuje oferty pracy do CV** za pomocą
embeddingów (PostgreSQL + pgvector) i **ocenia dopasowanie przez LLM**.

## Jak to działa
1. Użytkownik wgrywa CV, a aplikacja tworzy jego embedding.
2. pgvector wyszukuje oferty najbardziej podobne semantycznie do CV.
3. LLM ocenia najlepsze dopasowania (wynik + uzasadnienie), a docelowo pomaga napisać list motywacyjny.

Demo działa na **przygotowanej bazie ofert** (seed), bez scrapowania na żywo.
Konto demo pozwala zalogować się **jednym kliknięciem**.

## Stack
FastAPI (async) · SQLAlchemy 2.0 + Alembic · PostgreSQL + pgvector · Redis + arq ·
Jinja2 + HTMX · pytest · ruff · mypy · Docker Compose · docelowo k3s + Helm na VPS.

## Status
- [x] Szkielet projektu, `GET /health`, Docker Compose (api + postgres + redis)
- [x] Modele bazy danych + migracje Alembic
- [x] API ofert (CRUD): `GET/POST /offers`, `GET/PATCH/DELETE /offers/{id}`
- [x] Seed ofert (`jobradar seed`)
- [x] Embeddingi: dostawca Gemini lub offline `fake`, liczone w tle przez worker arq
- [x] Wyszukiwanie wektorowe: `GET /cvs/{cv_id}/matches?limit=N` (top N ofert, cosine, HNSW)
- [ ] Ocena dopasowania przez LLM
- [ ] Frontend HTMX + konto demo
- [ ] Wdrożenie: k3s + Helm na VPS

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
pytest
ruff check . && ruff format --check .
mypy src tests migrations
```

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

## Dopasowanie ofert do CV
`GET /cvs/{cv_id}/matches?limit=10` zwraca oferty posortowane malejąco po podobieństwie
cosinusowym (`similarity` w zakresie -1..1) razem z danymi firmy. Endpoint wykonuje dokładnie
dwa zapytania SQL niezależnie od `limit`:
- stan embeddingu CV;
- jedno zapytanie po oferty z dołączonymi firmami, z wektorem CV pobieranym w podzapytaniu
  i obsługiwane przez indeks HNSW.

Pilnuje tego test `test_matches_query_count_is_constant`.
Jeśli wektor CV nie jest jeszcze policzony, endpoint zwraca `409` i zleca jego obliczenie.

## Model danych
| Tabela | Opis |
|---|---|
| `users` | użytkownicy (flaga `is_demo` dla konta demo) |
| `cvs` | CV użytkownika: treść + embedding (`vector(1024)`) |
| `companies` | firmy publikujące oferty |
| `job_offers` | oferty: opis, tryb pracy, widełki, embedding z indeksem HNSW (cosine) |
| `match_results` | wynik dopasowania CV ↔ oferta: podobieństwo wektorowe + ocena i uzasadnienie LLM |
