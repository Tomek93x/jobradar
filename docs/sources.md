# Źródła ofert pracy

Oferty z oficjalnych API (Arbeitnow, Adzuna) są publiczne. Oferty pobierane scraperami
portali (No Fluff Jobs, Just Join IT) służą **wyłącznie prywatnemu użytkowi** właściciela
repozytorium: od 2026-12-18 scrapery działają także na produkcji, ale ich oferty widzi
i dopasowuje tylko konto właściciela (patrz „Oferty z portali są prywatne” niżej). Publiczne
demo pokazuje oferty z API i fikcyjną bazę z seeda. Obowiązkowe zasady są w `CLAUDE.md`
(sekcja „Zasady pobierania ofert”).

## Stan źródeł (sprawdzono 2026-12-08)
Sprawdzenia wykonano pojedynczymi zapytaniami z przerwą 5 s, z uczciwym User-Agentem, bez
cookies i bez logowania.

### Portale (scrapery; oferty prywatne, tylko dla właściciela)
| Źródło | robots.txt (strony ofert) | Próba | Stan adaptera |
|---|---|---|---|
| **No Fluff Jobs** | `/pl/job/*` i listy kategorii dozwolone; `/api/`, `/posting/` zabronione | 200, oferta zawiera JSON-LD `JobPosting` | **działa**: lista `/pl/Python?page=2` (pierwsze 40 ofert z Pythonem, od 2026-12-18 tylko ta) → strony ofert → JSON-LD |
| **Just Join IT** | listy `/job-offers/...` i strony ofert dozwolone; `/api/`, `/oferty-pracy/*,*` i całe `api.justjoin.it` zabronione | 2026-12-17: listy kategorii 200, oferta zawiera JSON-LD `JobPosting` | **działa** (od 2026-12-17): listy kategorii `python`, `data`, `devops`, `ai` → strony ofert → JSON-LD. Sitemap nie jest używany (patrz niżej) |
| **RocketJobs** | jak Just Join IT (ta sama platforma) | 2026-12-17: kategoria IT przekierowuje na justjoin.it | **niepotrzebny**: oferty IT z RocketJobs to oferty Just Join IT; reszta portalu to oferty spoza IT |
| **Pracuj.pl** | `Allow: /` (`Content-Signal: search=yes, ai-train=no`) | 403 i wyzwanie Cloudflare dla uczciwego klienta | **niedostępny**: dostęp wymagałby obejścia Cloudflare |
| **theprotocol.it** | `Allow: /` (jak Pracuj.pl) | 403 i wyzwanie Cloudflare | **niedostępny**: jak wyżej |
| **Bulldogjob** | `/companies/jobs/*` dozwolone | 403 i wyzwanie Cloudflare już na sitemapie | **niedostępny**: jak wyżej |
| LinkedIn | — | — | pominięty na życzenie właściciela |

### Oficjalne API (oferty publiczne)
| Źródło | Dostęp | Stan adaptera |
|---|---|---|
| **Arbeitnow** | publiczne API `GET /api/job-board-api`; robots.txt pozwala na wszystko | **działa** (filtr: oferty IT z Polski; z `JOBRADAR_ARBEITNOW_REMOTE_EUROPE=true`, włączonym w produkcji, także zdalne z Europy, z lokalizacją „Zdalnie (UE)”) |
| **Remotive** | publiczne API `GET /api/remote-jobs`; robots.txt zabrania `/api/*` | **działa** (filtr: kategorie IT, kandydaci z Polski/Europy/świata); co najwyżej co 6 h |
| **Adzuna (PL)** | API z kluczem (`app_id`, `app_key`); `api.adzuna.com/robots.txt` to `Disallow: /` | **działa po podaniu kluczy** w `.env`; bez nich cykliczne pobieranie go pomija (bez wpisu w historii); w produkcji już włączony w `JOBRADAR_FETCH_SOURCES` |

**Decyzja o robots.txt przy API.** Zasada z `CLAUDE.md` dotyczy stron ofert, czyli
crawlowania. Remotive i Adzuna udostępniają dokumentowane API dla klientów programowych
(Adzuna dopiero po rejestracji i z kluczem), a ich robots.txt adresuje roboty indeksujące.
Dlatego adaptery API przestrzegają warunków API (limity, atrybucja przez link do oryginału),
a nie robots.txt. Jeśli wolisz podejście ostrzejsze, wyłącz je w `.env`
(`JOBRADAR_FETCH_SOURCES`).

**Weryfikacja na żywo (2026-12-08, za zgodą właściciela).** Pierwsze uruchomienie
`jobradar fetch --source NAZWA`:

| Źródło | Zapytania | Nowe oferty | Uwagi |
|---|---|---|---|
| No Fluff Jobs | 20 (limit) | 18 | robots.txt + lista `backend` + 18 ofert; limit zapytań zatrzymał przebieg zgodnie z planem, kolejne godziny pobierają kolejne oferty |
| Arbeitnow | 3 | 2 | 3 strony po 300 ofert, prawie wszystkie z Niemiec; 2 otwarte na Polskę |
| Remotive | 1 | 9 → po poprawce 4 | API **ignoruje** `?category=`, zwraca 15 ofert wszystkich kategorii |
| Adzuna | – | – | brak kluczy w `.env` |

Co pokazały prawdziwe odpowiedzi (nagrane, zanonimizowane w `tests/fixtures/sources/`):
- **No Fluff Jobs** w JSON-LD podaje jedną wartość wynagrodzenia (np. 130 PLN/h), nie widełki,
  więc minimum = maksimum. To zgodne z danymi, nie błąd.
- **Remotive** zwracał też oferty dla copywriterów, sprzedawców i asystentów biurowych.
  Adapter filtruje teraz po polu `category` (Software Development, DevOps / Sysadmin, Data and
  Analytics, QA, Information Technology).
- **Remotive** w odpowiedzi zastrzega: link do oryginału, Remotive podane jako źródło, nie więcej
  niż ok. 4 zapytania dziennie, zakaz przekazywania ofert do agregatorów i zbierania na nich
  adresów e-mail. JobRadar linkuje do oryginału z nazwą źródła i pyta najwyżej co 6 h. Przed
  pokazywaniem tych ofert w publicznym demo warto przeczytać ich regulamin.
- **Arbeitnow** prosi o link zwrotny i niekomercyjne użycie; JobRadar linkuje do oryginału.

**Just Join IT i RocketJobs, pierwsze uruchomienie (2026-12-08):** oba adaptery zatrzymały się
po 3 zapytaniach:
1. `robots.txt` portalu (200);
2. sitemap `active-jobs.xml`: przekierowanie na `public.justjoin.com` (wspólny host obu portali);
3. `robots.txt` hosta `public.justjoin.com`: **403**.

Zgodnie z zasadami 403 oznacza blokadę: adapter natychmiast się zatrzymał, źródło jest wyłączone
do północy, a sitemap nie został pobrany. Nie pobrano żadnej strony oferty, więc parser stron
ofert nadal jest niezweryfikowany na żywo.

**Przeróbka Just Join IT (2026-12-17, za zgodą właściciela).** Adapter czyta listy kategorii
`justjoin.it/job-offers/all-locations/<kategoria>`, które robots.txt dopuszcza (robots.txt bez
zmian od 2026-12-08). Każda lista zawiera w danych Next.js listę `ItemList` z adresami
`https://justjoin.it/job-offer/<slug>`; adapter wyciąga tylko te adresy, więc nie zależy od
znaczników strony. Weryfikacja na żywo, krok po kroku:
1. robots.txt obu portali: 200, bez zmian;
2. lista `python`: 200, 50 ofert; lista IT RocketJobs przekierowała na justjoin.it;
3. jedna strona oferty: `JobPosting` bez pól skills i poziomu; poziom z tytułu, stawka godzinowa
   przeliczona na miesięczną; technologie uzupełnia ekstrakcja umiejętności co godzinę;
4. pełny przebieg `jobradar fetch --source justjoinit`: 20 zapytań (limit), 18 nowych ofert,
   0 błędów, bez blokady.

Na jednym przebiegu: robots.txt + 4 listy + do 15 nowych ofert; znane oferty są tylko
potwierdzane, bez pobierania strony. Uwaga: część firm (np. EPAM) publikuje tę samą ofertę
osobno dla kilku miast; to osobne adresy i osobne rekordy.

**Scrapery na produkcji (2026-12-18, decyzja właściciela).** Curl z serwera do No Fluff Jobs,
Just Join IT i RocketJobs zwracał 200. Próbny Job w klastrze (obraz `sha-6dcbb0d`, ten sam
ConfigMap i Secret co worker, limit 6 zapytań na portal, bez zapisu do bazy):

| Źródło | Zapytania | Oferty | Wynik |
|---|---|---|---|
| No Fluff Jobs | 5 | 3 | robots.txt + lista + 3 oferty, bez blokady |
| Just Join IT | 5 | 3 | robots.txt + lista + 3 oferty, bez blokady |

Po próbie: blokada `JOBRADAR_ENVIRONMENT=local` zdjęta, oba portale dopisane do
`JOBRADAR_FETCH_SOURCES` w `deploy/helm/values-prod.yaml`. No Fluff Jobs czyta od tego dnia
tylko oferty z Pythonem (jak kategorie Just Join IT), nie wszystkie kategorie IT. RocketJobs
zostaje „pokryte przez Just Join IT”. Scrapery to zwykłe zapytania HTTP (httpx) i JSON-LD,
bez przeglądarki: obraz nie potrzebuje Playwrighta, wystarczają dotychczasowe limity workera.

**Regulaminy.** robots.txt nie zastępuje regulaminu serwisu, a regulaminów nie analizowano.
Korzystasz z tych danych na własną odpowiedzialność, wyłącznie prywatnie: oferty z portali nie
są pokazywane nikomu poza właścicielem.

## Oferty z portali są prywatne
- **Kto widzi:** konto właściciela (`users.is_owner`) oraz każdy na komputerze właściciela
  (`JOBRADAR_ENVIRONMENT=local`). Właściciel loguje się na `/owner/login` tokenem
  `JOBRADAR_ADMIN_API_TOKEN` (z Secretu); konto powstaje przy pierwszym logowaniu, a wgrane
  przez nie CV jest stałe (nie wygasa jak CV gościa).
- **Kto nie widzi:** konto demo, goście i anonimowe API. Oferty z portali nie pojawiają się
  w dopasowaniach, liście ofert i wyszukiwarce, filtrach, rynku, brakach w CV, ocenie
  trafności, raporcie dziennym ani w `GET /offers`; strona oferty, ocena AI i tracker
  odpowiadają 404. Reguła jest w jednym miejscu: `jobradar.visibility`.
- **Panel źródeł:** właściciel widzi pełne statystyki i historię; pozostali widzą portale ze
  statusem „prywatne”, bez liczników i bez ich uruchomień w historii.
- **Ograniczenie:** widoczność zależy od źródła rekordu. Gdy ta sama oferta przyjdzie najpierw
  z API, a potem z portalu, rekord zostaje publiczny (z linkiem do portalu); w odwrotnej
  kolejności zostaje prywatny.

## Jak działa pobieranie
- **Klient HTTP:** uczciwy User-Agent z kontaktem, bez cookies, robots.txt sprawdzany przy
  każdym uruchomieniu, co najmniej `JOBRADAR_FETCH_DELAY_SECONDS` (domyślnie 5 s) między
  zapytaniami do portalu, limit `JOBRADAR_FETCH_MAX_REQUESTS` (domyślnie 20) na uruchomienie.
- **Ponowienia:** błąd sieci albo odpowiedź 500/502/503/504 jest ponawiana
  `JOBRADAR_FETCH_RETRIES` razy (domyślnie 2), po `JOBRADAR_FETCH_BACKOFF_SECONDS` (10 s),
  potem 20 s. Każda próba liczy się do limitu zapytań. 403 i 429 nigdy nie są ponawiane.
- **Błąd źródła:** gdy mimo ponowień źródło zawiedzie, uruchomienie dostaje status „błąd”
  z powodem w panelu źródeł, a pozostałe źródła działają dalej.
- **Blokada:** 403, 429 albo strona z CAPTCHA/wyzwaniem zatrzymuje źródło i wyłącza je do
  północy (czasu polskiego). Powód trafia do historii uruchomień i logów.
- **Dane:** tytuł, firma, lokalizacja, tryb pracy, widełki, waluta, technologie, poziom,
  data, linki do oryginałów. Opis jest zapisywany tylko do embeddingów i nie jest pokazywany
  w UI ani zwracany przez API.
- **Uruchamianie:** zadanie arq `fetch_offers` co godzinę (minuta 5) uruchamia po kolei źródła
  z `JOBRADAR_FETCH_SOURCES`. Portale co najwyżej co 6 h (`PORTAL_INTERVAL`), Remotive co 6 h,
  pozostałe API co godzinę; źródło, na które jeszcze za wcześnie, jest pomijane bez wpisu
  w historii. Ręcznie: `jobradar fetch --list` pokazuje stan źródeł,
  a `jobradar fetch --source nofluffjobs` uruchamia jedno. `--force` pomija minimalny odstęp
  między uruchomieniami, ale nigdy nie pomija blokady po 403/429/CAPTCHA.
- **Zapis:**
  - znany link odświeża `last_seen_at`; zmiana treści nadpisuje ofertę i zleca nowy embedding;
  - ta sama oferta z innego portalu (ten sam odcisk firma + tytuł + miasto, bez formy prawnej
    i polskich znaków) dostaje tylko kolejny link w `offer_links`;
  - nowa oferta to nowy rekord.
- **Odświeżanie:** znane oferty potwierdzone w ostatnich 24 h nie są pobierane ponownie, tylko
  oznaczane jako nadal widoczne. Dzięki temu limit zapytań idzie na nowe oferty.
- **Wygasanie:** oferta, której nie widać na żadnym portalu od 3 dni albo której minął
  `validThrough`, dostaje `expired_at` i wypada z dopasowań. Gdy pojawi się znowu, wraca.
- **Historia:** każde uruchomienie, także pominięte, trafia do `fetch_runs` ze statusem
  (`ok`, `stopped`, `error`, `skipped`), powodem i licznikami (zapytania, widziane, nowe,
  zmienione, podlinkowane, wygasłe, błędy).
