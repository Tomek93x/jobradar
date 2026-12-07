# CLAUDE.md — zasady pracy w projekcie JobRadar

## Cel projektu
JobRadar to projekt portfolio: aplikacja webowa dopasowująca oferty pracy do CV użytkownika.

- **Dopasowanie semantyczne:** embeddingi ofert i CV w PostgreSQL z pgvector
  (wyszukiwanie po podobieństwie cosinusowym).
- **Ocena przez LLM:** dla najlepszych kandydatów LLM wystawia ocenę dopasowania z uzasadnieniem
  (a w dalszej kolejności generuje list motywacyjny).
- **Dane demo:** aplikacja działa na przygotowanej bazie ofert ładowanej skryptem seed.
  Scrapowania na żywo nie robimy.
- **Frontend:** renderowany po stronie serwera (Jinja2 + HTMX), bez osobnej aplikacji SPA.
- **Konto demo:** logowanie jednym kliknięciem, żeby rekruter mógł od razu przetestować aplikację.
- **Wdrożenie docelowe:** VPS z k3s (Helm), aplikacja pod publicznym adresem.

## Stack
- Python 3.12+, FastAPI (async), Pydantic v2 + pydantic-settings
- SQLAlchemy 2.0 (async) + Alembic, PostgreSQL z pgvector
- Redis + arq (zadania w tle: embeddingi, ocena LLM)
- Jinja2 + HTMX (frontend)
- pytest (+ pytest-asyncio, httpx), ruff (lint + format), mypy (strict)
- Docker Compose lokalnie; później Helm i k3s na VPS
- Środowisko dewelopera: Windows + Git Bash + Docker Desktop

## Zasady pracy
1. **Pełna samodzielność.** Nie zadajesz pytań właścicielowi repo. Sam podejmujesz rozsądne
   decyzje, a każdą istotną decyzję (z krótkim uzasadnieniem) zapisujesz w podsumowaniu kroku.
2. **Małe kroki.** Jedna zmiana = jedna spójna rzecz, łatwa do przejrzenia. Nie wyprzedzaj
   planu i nie dodawaj funkcji, o które nikt nie prosił.
3. **Testy do każdej funkcji.** Każda nowa funkcja / endpoint / zadanie ma test w `tests/`.
   Przed zakończeniem kroku: `pytest`, `ruff check .`, `ruff format --check .`, `mypy src tests migrations`.
4. **Commity i push.** Po każdym zakończonym kroku, gdy testy, ruff i mypy przechodzą, zrób commit
   w konwencji Conventional Commits (po angielsku), np. `type(scope): description`
   (feat, fix, refactor, test, docs, chore, build, ci), a potem `git push`.
   Małe, logiczne commity. Nigdy nie commituj plików .env ani sekretów.
   Bez linii atrybucji (`Co-Authored-By`, `Generated with Claude Code`) w treści commitów.
5. **Podsumowanie po każdym kroku.** Krótko: co zostało zrobione i dlaczego, podjęte decyzje,
   wynik testów/lintów, ewentualne otwarte kwestie.

## Konwencje kodu
- Kod aplikacji w `src/jobradar/` (layout `src/`), testy w `tests/`.
- Typowanie wszędzie; mypy w trybie strict.
- I/O asynchroniczne (FastAPI, SQLAlchemy async, arq).
- Konfiguracja wyłącznie przez zmienne środowiskowe (`jobradar.config.Settings`), bez sekretów w repo.
- Zmiany schematu tylko przez migracje Alembic; test `test_migrations_match_models` pilnuje,
  żeby modele i migracje były zgodne.
- Ścieżki i komendy muszą działać w Git Bash na Windows oraz w kontenerach Linux.

## Przydatne komendy
```bash
python -m venv .venv && source .venv/Scripts/activate   # Git Bash na Windows
pip install -e ".[dev]"
docker compose up -d postgres redis                     # Postgres :5433, Redis :6380
alembic upgrade head
alembic revision --autogenerate -m "opis"              # nowa migracja (przejrzyj ją!)
pytest                                                  # wymaga Postgresa z compose
ruff check . && ruff format --check .
mypy src tests migrations
docker compose up --build
```
