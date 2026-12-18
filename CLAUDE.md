# CLAUDE.md — zasady pracy w projekcie JobRadar

## Cel projektu
JobRadar to projekt portfolio: aplikacja webowa dopasowująca oferty pracy do CV użytkownika.

- **Dopasowanie semantyczne:** embeddingi ofert i CV w PostgreSQL z pgvector
  (wyszukiwanie po podobieństwie cosinusowym).
- **Ocena przez LLM:** dla najlepszych kandydatów LLM wystawia ocenę dopasowania z uzasadnieniem
  (a w dalszej kolejności generuje list motywacyjny).
- **Dane demo:** publiczne demo działa na przygotowanej bazie ofert ładowanej skryptem seed.
- **Prawdziwe oferty:** oficjalne API (oferty publiczne) oraz scrapery portali No Fluff Jobs
  i Just Join IT, które działają lokalnie i na produkcji, ale wyłącznie do prywatnego użytku
  właściciela: ich oferty widzi i dopasowuje tylko konto właściciela (decyzja z 2026-12-18).
  Zasady poniżej; stan źródeł w `docs/sources.md`.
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

## Zasady pobierania ofert (obowiązkowe)
1. **robots.txt:** przed wdrożeniem adaptera sprawdź robots.txt portalu. Jeśli zabrania dostępu
   do stron ofert, adapter jest niedostępny, a powód trafia do `docs/sources.md`. Każde
   uruchomienie na bieżąco pobiera robots.txt i respektuje go dla każdego adresu.
2. **Bez logowania, kont i cookies sesyjnych.** Klient HTTP nie przechowuje cookies.
3. **Bez obchodzenia zabezpieczeń:** żadnego omijania CAPTCHA ani Cloudflare, żadnej rotacji
   proxy, żadnego podszywania się pod przeglądarkę. Uczciwy User-Agent z kontaktem
   z `.env` (`JOBRADAR_FETCH_CONTACT`); bez kontaktu scrapery się nie uruchamiają.
4. **Stop przy blokadzie:** odpowiedź 403, 429 albo strona z CAPTCHA/wyzwaniem natychmiast
   zatrzymuje adapter, wyłącza go do następnego dnia i loguje powód.
5. **Ruch jak u człowieka:** 1 zapytanie na kilka sekund na portal, limit stron na
   uruchomienie, portal nie częściej niż co kilka godzin, tylko oferty IT z Polski.
6. **Minimum danych:** tytuł, firma, lokalizacja, tryb pracy, widełki, waluta, technologie,
   poziom, data, link do oryginału. Pełny opis tylko do embeddingów, nigdy nie jest pokazywany
   (ani w UI, ani w API, także właścicielowi).
7. **Prywatność ofert z portali:** portal działa tylko, gdy jest na liście
   `JOBRADAR_FETCH_SOURCES`. Jego oferty są widoczne i dopasowywane wyłącznie dla właściciela
   (`User.is_owner`, logowanie tokenem admina na `/owner/login`) albo lokalnie; inni użytkownicy
   i API publiczne widzą tylko oferty z oficjalnych API i demo (`jobradar.visibility`, pilnują
   tego testy w `tests/test_private_offers.py`). Testy i CI nie wykonują prawdziwych zapytań:
   tylko nagrane, zanonimizowane odpowiedzi w `tests/fixtures/sources/`.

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
