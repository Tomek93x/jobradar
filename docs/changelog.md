# Changelog

Krótkie podsumowania etapów planu rozwoju (najnowsze na górze). Szczegóły w historii commitów.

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
