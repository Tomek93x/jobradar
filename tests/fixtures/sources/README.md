# Nagrane odpowiedzi źródeł ofert

Testy nie wykonują prawdziwych zapytań HTTP. Odpowiedzi serwuje `httpx.MockTransport`.

| Plik | Pochodzenie |
|---|---|
| `robots/*.txt` | prawdziwe robots.txt pobrane 2026-12-08, bez zmian |
| `common/cloudflare_challenge.html` | prawdziwa strona wyzwania Cloudflare (Pracuj.pl, 2026-12-08), identyfikator Ray wyzerowany |
| `nofluffjobs/listing.html` | prawdziwy znacznik linków do ofert z listy kategorii; tylko 3 linki, slugi zanonimizowane |
| `nofluffjobs/offer.html` | prawdziwa struktura JSON-LD `JobPosting` (w `@graph`); wartości i opis zastąpione |
| `justjoinit/sitemap_index.xml`, `rocketjobs/sitemap_index.xml` | prawdziwe indeksy sitemap |
| pozostałe pliki `justjoinit/`, `rocketjobs/` | syntetyczne: stron ofert jeszcze nie nagrano |
| blokada JJIT/RocketJobs w `test_ingest.py` | odtworzona z prawdziwego przebiegu 2026-12-08: przekierowanie sitemapu na `public.justjoin.com` i 403 na jego `robots.txt` (kody i kolejność prawdziwe, treść odpowiedzi 403 nie została zapisana, a ponowne zapytanie złamałoby zasadę stopu) |
| `nofluffjobs/offer_single_value.html` | prawdziwy JSON-LD oferty (2026-12-08): jedna stawka godzinowa zamiast widełek; firma, opis, logo i lista krajów zanonimizowane/skrócone |
| `remotive/jobs_recorded.json` | prawdziwa odpowiedź API (2026-12-08, 15 ofert z różnych kategorii); firmy, opisy, adresy i id zastąpione |
| `arbeitnow/page_recorded.json` | prawdziwa koperta strony 1 (meta, links) i 4 prawdziwe oferty spoza Polski + 1 oferta z prawdziwą lokalizacją obejmującą Polskę (ze strony 3); firmy, opisy i adresy zastąpione |
| pozostałe pliki `arbeitnow/`, `remotive/`, `adzuna/` | syntetyczne, w formacie z dokumentacji API |

Nie dodawaj pełnych, prawdziwych opisów ofert: repozytorium jest publiczne. Przy nagrywaniu
nowej odpowiedzi zostaw strukturę i zastąp treść.
