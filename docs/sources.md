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
| **Just Join IT** | strony ofert dozwolone; `/api/` i całe `api.justjoin.it` zabronione | sitemap `active-jobs.xml` to indeks z `part0.xml`; stron ofert nie zweryfikowano | **wyłączony domyślnie, niezweryfikowany**: adapter sitemap + JSON-LD, czeka na pierwszą ręczną weryfikację |
| **RocketJobs** | jak Just Join IT (ta sama platforma) | jak wyżej; portal głównie z ofertami nie-IT | **wyłączony domyślnie, niezweryfikowany**: jak wyżej, z filtrem ofert IT |
| **Pracuj.pl** | `Allow: /` (`Content-Signal: search=yes, ai-train=no`) | 403 i wyzwanie Cloudflare dla uczciwego klienta | **niedostępny**: dostęp wymagałby obejścia Cloudflare |
| **theprotocol.it** | `Allow: /` (jak Pracuj.pl) | 403 i wyzwanie Cloudflare | **niedostępny**: jak wyżej |
| **Bulldogjob** | `/companies/jobs/*` dozwolone | 403 i wyzwanie Cloudflare już na sitemapie | **niedostępny**: jak wyżej |
| LinkedIn | — | — | pominięty na życzenie właściciela |

### Oficjalne API (dozwolone także w produkcji)
| Źródło | Dostęp | Stan adaptera |
|---|---|---|
| **Arbeitnow** | publiczne API `GET /api/job-board-api`; robots.txt pozwala na wszystko | **działa** (filtr: Polska albo zdalnie) |
| **Remotive** | publiczne API `GET /api/remote-jobs`; robots.txt zabrania `/api/*` | **działa** (filtr: kategoria software-dev, kandydaci z Polski/Europy/świata); co najwyżej co 6 h |
| **Adzuna (PL)** | API z kluczem (`app_id`, `app_key`); `api.adzuna.com/robots.txt` to `Disallow: /` | **działa po podaniu kluczy** w `.env`; bez nich niedostępny |

**Decyzja o robots.txt przy API.** Zasada z `CLAUDE.md` dotyczy stron ofert, czyli
crawlowania. Remotive i Adzuna udostępniają dokumentowane API dla klientów programowych
(Adzuna dopiero po rejestracji i z kluczem), a ich robots.txt adresuje roboty indeksujące.
Dlatego adaptery API przestrzegają warunków API (limity, atrybucja przez link do oryginału),
a nie robots.txt. Jeśli wolisz podejście ostrzejsze, wyłącz je w `.env`
(`JOBRADAR_FETCH_SOURCES`).

**Weryfikacja na żywo.** Formaty Arbeitnow, Remotive i Adzuna opisano na podstawie ich
dokumentacji. Fixtures w testach są syntetyczne, w formacie tych API. Pierwsze prawdziwe
uruchomienie (`jobradar fetch --source NAZWA`) jest pierwszą weryfikacją na żywo; podobnie
dla Just Join IT i RocketJobs.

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
