# CLAUDE.md — zasady pracy w projekcie JobRadar

## Cel projektu
JobRadar to projekt portfolio: platforma, która scrapuje oferty pracy, tworzy embeddingi
ofert i CV (PostgreSQL + pgvector), ocenia dopasowanie przez LLM i generuje listy motywacyjne.

## Stack
- Python 3.12+, FastAPI (async), Pydantic v2 + pydantic-settings
- SQLAlchemy 2.0 (async) + Alembic, PostgreSQL z pgvector
- Redis + arq (zadania w tle)
- pytest (+ pytest-asyncio, httpx), ruff (lint + format), mypy (strict)
- Docker Compose lokalnie; później Helm i k3s
- Środowisko dewelopera: Windows + Git Bash + Docker Desktop

## Zasady pracy
1. **Małe kroki.** Jedna zmiana = jedna spójna rzecz, łatwa do przejrzenia. Nie wyprzedzaj
   planu i nie dodawaj funkcji, o które nikt nie prosił.
2. **Testy do każdej funkcji.** Każda nowa funkcja / endpoint / zadanie ma test w `tests/`.
   Przed zakończeniem kroku: `pytest`, `ruff check .`, `ruff format --check .`, `mypy src`.
3. **Commity.** Po każdym zakończonym kroku, gdy testy, ruff i mypy przechodzą, zrób commit
   w konwencji Conventional Commits (po angielsku), np. `type(scope): description`
   (feat, fix, refactor, test, docs, chore, build, ci). Małe, logiczne commity.
   Nigdy nie commituj plików .env ani sekretów. Nie rób `git push` bez prośby właściciela repo.
4. **Podsumowanie po każdym kroku.** Krótko: co zostało zrobione i dlaczego, wynik testów/lintów,
   ewentualne otwarte kwestie.

## Konwencje kodu
- Kod aplikacji w `src/jobradar/` (layout `src/`), testy w `tests/`.
- Typowanie wszędzie; mypy w trybie strict.
- I/O asynchroniczne (FastAPI, SQLAlchemy async, arq).
- Konfiguracja wyłącznie przez zmienne środowiskowe (`jobradar.config.Settings`), bez sekretów w repo.
- Ścieżki i komendy muszą działać w Git Bash na Windows oraz w kontenerach Linux.

## Przydatne komendy
```bash
python -m venv .venv && source .venv/Scripts/activate   # Git Bash na Windows
pip install -e ".[dev]"
pytest
ruff check . && ruff format --check .
mypy src
docker compose up --build
```
