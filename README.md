# JobRadar

Projekt portfolio: platforma, która **zbiera oferty pracy**, porównuje je z CV kandydata
i pomaga w aplikowaniu.

## Cel
- scrapowanie ofert pracy z wybranych serwisów,
- embeddingi ofert i CV przechowywane w PostgreSQL z **pgvector** (wyszukiwanie semantyczne),
- ocena dopasowania oferta ↔ CV przez LLM,
- generowanie spersonalizowanych listów motywacyjnych.

## Stack
FastAPI (async) · SQLAlchemy 2.0 + Alembic · PostgreSQL + pgvector · Redis + arq ·
pytest · ruff · mypy · Docker Compose (docelowo Helm + k3s).

## Status
Szkielet projektu: endpoint `GET /health`, konfiguracja, Docker Compose (api + postgres + redis).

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
mypy src
```
