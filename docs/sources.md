# Źródła ofert pracy

Pobieranie prawdziwych ofert służy **wyłącznie prywatnemu, lokalnemu użytkowi** właściciela
repozytorium. Publiczne demo działa na fikcyjnej bazie z seeda. Obowiązkowe zasady są
w `CLAUDE.md` (sekcja „Zasady pobierania ofert”).

## Stan źródeł (sprawdzono 2026-12-08)
Sprawdzenia wykonano pojedynczymi zapytaniami z przerwą 5 s, z uczciwym User-Agentem, bez
cookies i bez logowania.

### Portale (scrapery, tylko `JOBRADAR_ENVIRONMENT=local`)
| Źródło | robots.txt (strony ofert) | Próba | Stan adaptera |
|---|---|---|---|
| **No Fluff Jobs** | `/pl/job/*` i listy kategorii dozwolone; `/api/`, `/posting/` zabronione | 200, oferta zawiera JSON-LD `JobPosting` | **działa**: listy kategorii IT → strony ofert → JSON-LD |
| **Just Join IT** | strony ofert dozwolone; `/api/` i całe `api.justjoin.it` zabronione | sitemap `active-jobs.xml` to indeks z `part0.xml`; stron ofert nie zweryfikowano | **blokada 403 przy pierwszym uruchomieniu (2026-12-08)**: sitemap przekierowuje na `public.justjoin.com`, które odpowiada 403 już na `robots.txt`; adapter zatrzymał się po 3 zapytaniach. Domyślnie wyłączony |
| **RocketJobs** | jak Just Join IT (ta sama platforma) | jak wyżej; portal głównie z ofertami nie-IT | **blokada 403 przy pierwszym uruchomieniu (2026-12-08)**: sitemap przekierowuje na `public.justjoin.com`, które odpowiada 403 już na `robots.txt`; adapter zatrzymał się po 3 zapytaniach. Domyślnie wyłączony |
| **Pracuj.pl** | `Allow: /` (`Content-Signal: search=yes, ai-train=no`) | 403 i wyzwanie Cloudflare dla uczciwego klienta | **niedostępny**: dostęp wymagałby obejścia Cloudflare |
| **theprotocol.it** | `Allow: /` (jak Pracuj.pl) | 403 i wyzwanie Cloudflare | **niedostępny**: jak wyżej |
| **Bulldogjob** | `/companies/jobs/*` dozwolone | 403 i wyzwanie Cloudflare już na sitemapie | **niedostępny**: jak wyżej |
| LinkedIn | — | — | pominięty na życzenie właściciela |

### Oficjalne API (dozwolone także w produkcji)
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

Możliwa poprawka to szukanie ofert na listach `justjoin.it/job-offers/...`, które robots.txt
dopuszcza, zamiast w sitemapie. Wymaga to nowych zapytań do portalu, który właśnie odmówił
dostępu, więc nie testowano jej tego samego dnia. Oba źródła są domyślnie wyłączone; włącz je
w `JOBRADAR_FETCH_SOURCES` dopiero po takiej zmianie i jej ręcznej weryfikacji.

**Regulaminy.** robots.txt nie zastępuje regulaminu serwisu, a regulaminów nie analizowano.
Korzystasz z tych danych na własną odpowiedzialność, prywatnie i lokalnie.

## Jak działa pobieranie
- **Klient HTTP:** uczciwy User-Agent z kontaktem, bez cookies, robots.txt sprawdzany przy
  każdym uruchomieniu, co najmniej `JOBRADAR_FETCH_DELAY_SECONDS` (domyślnie 5 s) między
  zapytaniami do portalu, limit stron na uruchomienie.
- **Blokada:** 403, 429 albo strona z CAPTCHA/wyzwaniem zatrzymuje źródło i wyłącza je do
  północy (czasu polskiego). Powód trafia do historii uruchomień i logów.
- **Dane:** tytuł, firma, lokalizacja, tryb pracy, widełki, waluta, technologie, poziom,
  data, linki do oryginałów. Opis jest zapisywany tylko do embeddingów i nie jest pokazywany
  w UI ani zwracany przez API.
- **Uruchamianie:** zadanie arq `fetch_offers` co godzinę (minuta 5) uruchamia po kolei źródła
  z `JOBRADAR_FETCH_SOURCES`. Ręcznie: `jobradar fetch --list` pokazuje stan źródeł,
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
