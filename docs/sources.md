# Źródła ofert: wyniki rozpoznania (2026-12-08)

Status: **rozpoznanie wstępne, adaptery jeszcze nie są napisane.** Wszystkie sprawdzenia
wykonano pojedynczymi zapytaniami z przerwą 5 s, z uczciwym User-Agentem, bez cookies
i bez logowania.

| Źródło | robots.txt (strony ofert) | Wynik próby | Wstępna decyzja |
|---|---|---|---|
| Pracuj.pl | `Allow: /`, `Content-Signal: search=yes, ai-train=no` | 403, wyzwanie Cloudflare | niedostępne (nie obchodzimy zabezpieczeń) |
| theprotocol.it | `Allow: /`, jak wyżej | 403, wyzwanie Cloudflare | niedostępne (jak wyżej) |
| Bulldogjob | strony `/companies/jobs/*` dozwolone | sitemap: 403, Cloudflare | niedostępne (jak wyżej) |
| No Fluff Jobs | `/pl/job/*` dozwolone, `/api/` zabronione | 200, strona oferty zawiera JSON-LD `JobPosting` | możliwe: parser JSON-LD |
| Just Join IT | strony ofert dozwolone, `/api/` i całe `api.justjoin.it` zabronione | sitemap przekierowuje do `public.justjoin.com`, 215 B (do sprawdzenia) | do sprawdzenia |
| RocketJobs | jak Just Join IT (ta sama platforma), portal głównie nie-IT | jak wyżej | do sprawdzenia |
| Arbeitnow (API) | `Disallow:` puste, czyli wszystko dozwolone | nie testowano | możliwe |
| Remotive (API) | `Disallow: /api/*` | nie testowano | do decyzji: robots.txt zabrania ścieżki API |
| Adzuna (API) | `api.adzuna.com`: `Disallow: /` | nie testowano, wymaga klucza | do decyzji: robots.txt zabrania, API wymaga klucza |

Uwaga: robots.txt, który pozwala na dostęp, nie oznacza zgody regulaminu serwisu.
Regulaminów jeszcze nie sprawdzono.
