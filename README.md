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
- [ ] Modele bazy danych + migracje Alembic
- [ ] API ofert (CRUD)
- [ ] Seed ofert, embeddingi, wyszukiwanie wektorowe
- [ ] Ocena dopasowania przez LLM
- [ ] Frontend HTMX + konto demo
- [ ] Wdrożenie: k3s + Helm na VPS

## Uruchomienie lokalne

### Przez Docker Compose
```bash
docker compose up --build
curl http://localhost:8000/health   # {"status":"ok"}
```
Dokumentacja API: http://localhost:8000/docs

### Lokalnie (Git Bash, Windows)
```bash
python -m venv .venv
source .venv/Scripts/activate
pip install -e ".[dev]"
cp .env.example .env
docker compose up -d postgres redis   # zależności w kontenerach
uvicorn jobradar.main:app --reload
```

### Testy i jakość kodu
```bash
pytest
ruff check . && ruff format --check .
mypy src tests
```
