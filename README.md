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
- [ ] Seed ofert, embeddingi, wyszukiwanie wektorowe
- [ ] Ocena dopasowania przez LLM
- [ ] Frontend HTMX + konto demo
- [ ] Wdrożenie: k3s + Helm na VPS

## Uruchomienie lokalne

### Przez Docker Compose
```bash
docker compose up --build
docker compose exec api jobradar seed   # dane demo (idempotentnie)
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

## Model danych
| Tabela | Opis |
|---|---|
| `users` | użytkownicy (flaga `is_demo` dla konta demo) |
| `cvs` | CV użytkownika: treść + embedding (`vector(1024)`) |
| `companies` | firmy publikujące oferty |
| `job_offers` | oferty: opis, tryb pracy, widełki, embedding z indeksem HNSW (cosine) |
| `match_results` | wynik dopasowania CV ↔ oferta: podobieństwo wektorowe + ocena i uzasadnienie LLM |
