# Ewaluacja dopasowania

Jak dobrze JobRadar układa oferty dla CV? Liczymy to na ręcznych etykietach trafności, nie
na wrażeniu.

## Jak powstają etykiety
- **Narzędzie:** „Ocena trafności” (`/app/cvs/{id}/labels`, link przy dopasowaniach CV).
  Każdą ofertę oceniamy jako *pasuje* (2), *częściowo* (1) albo *nie pasuje* (0).
- **Pula do oceny:** 15 najlepszych ofert z embeddingów, 15 z wyszukiwania hybrydowego
  i wszystkie oceniane wcześniej.
- **Ślepa ocena:** pula jest ułożona po id, bez wyników i pozycji, żeby ocena nie
  sugerowała się rankingiem.
- **Demo CV:** etykiety dla 50 ofert demo są w `src/jobradar/seed/data/eval_labels.json`
  (kryteria w pliku) i ładuje je `jobradar seed`. Nadano je przed pierwszym uruchomieniem
  ewaluacji. Oferty demo i CV są fikcyjne, więc to zestaw do odtworzenia wyników, a nie
  pomiar na prawdziwym rynku.
- **Konto demo:** w produkcji współdzieli je każdy odwiedzający, więc tam etykiety są
  tylko do odczytu. Lokalnie i dla własnego CV (konto gościa) można je zmieniać.

## Metody
| Metoda | Ranking |
|---|---|
| Same embeddingi | podobieństwo cosinusowe wektorów CV i oferty (lista dopasowań w aplikacji) |
| Hybryda | RRF (k = 60) embeddingów i pełnego tekstu: tsquery z technologii CV połączonych OR |
| Embeddingi + ocena LLM | 20 najlepszych z embeddingów przestawionych wg oceny LLM (0–100); reszta bez zmian |

## Metryki
- **nDCG@10:** zysk 2^g − 1 (g = 2/1/0), dyskonto log2. Ranking idealny to wszystkie
  etykiety danego CV posortowane malejąco.
- **P@5:** odsetek ofert *pasuje* albo *częściowo* wśród pierwszych pięciu.
- **Etykiety są niepełne,** dlatego metryki liczymy na listach skondensowanych
  (Sakai, 2007). Z każdego rankingu usuwamy oferty bez etykiety i dopiero potem tniemy
  na k.
- **„Ocenione w top 10”** pokazuje, ile surowej dziesiątki ma etykietę. Niski odsetek
  oznacza, że metoda wynosi wysoko oferty, których nikt nie ocenił, a wynik
  skondensowany mówi o niej mniej.
- **Średnia makro** po CV, które mają choć jedną trafną etykietę.
- **Ocena LLM** brana jest tylko wtedy, gdy jest aktualna (ten sam model i te same teksty
  CV i oferty, zgodny hash wejścia). Oferty bez oceny zostają w kolejności embeddingów,
  za ocenionymi.

Uruchomienie (`--assess` najpierw ocenia brakujące pary z top 20 przez LLM; pary
w cache są darmowe, a gdy limit API się skończy, liczy się na zapisanych ocenach):

```bash
jobradar seed                 # oferty, CV i etykiety demo
jobradar embed --sync
jobradar eval --assess --output docs/evaluation.md
```

## Wyniki

<!-- eval:start -->
Wygenerowano: 2026-12-09 · CV: 1 · etykiet: 50

| Metoda | nDCG@10 | P@5 | Ocenione w top 10 |
|---|---:|---:|---:|
| Same embeddingi | 0.909 | 1.00 | 100% |
| Hybryda (pełny tekst + embeddingi, RRF) | 0.782 | 1.00 | 60% |
| Embeddingi + ocena LLM (top 20) | 0.884 | 1.00 | 100% |

| CV | Etykiet (trafnych) | Ocen LLM w top 20 |
|---|---:|---:|
| Python Backend Developer – CV | 50 (24) | 16 |
<!-- eval:end -->

### Wnioski
- **Embeddingi same w sobie są mocne:** top 5 to same trafne oferty, a nDCG@10 wynosi
  ok. 0,91. Lista dopasowań w aplikacji zostaje więc przy embeddingach.
- **Hybryda wypada gorzej przy dopasowaniu CV.** Zapytanie OR z kilkunastu technologii CV
  wynosi oferty z wieloma wspólnymi słowami („Python”, „SQL”, „Docker”), także
  z inżynierii danych, której CV nie celuje. Do tego 40% jej dziesiątki to nieocenione
  prawdziwe oferty. Pełny tekst zostaje więc tam, gdzie pomaga: w wyszukiwarce, przy
  krótkich zapytaniach („kubernetes”, „programista python”).
- **Przestawienie przez LLM nie poprawiło nDCG w tym zestawie.** Zmienia kolejność ofert
  już trafnych (np. wyżej stawia senior, choć CV to mid), co przy etykietach 2/1 lekko
  obniża wynik. Ocena LLM jest więc w aplikacji wyjaśnieniem dopasowania (mocne strony,
  braki), a nie podstawą sortowania.
- **Wyniki są wstępne:** jedno CV i 50 fikcyjnych ofert, w tym przebiegu część ocen LLM
  w top 20 (limit darmowego API). Pomiar na prawdziwym CV i prawdziwych ofertach to
  zadanie w `docs/todo-owner.md`.
