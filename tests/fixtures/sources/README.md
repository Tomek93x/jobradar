# Nagrane odpowiedzi źródeł ofert

Testy nie wykonują prawdziwych zapytań HTTP. Odpowiedzi serwuje `httpx.MockTransport`.

| Plik | Pochodzenie |
|---|---|
| `robots/*.txt` | prawdziwe robots.txt pobrane 2026-12-08, bez zmian |
| `common/cloudflare_challenge.html` | prawdziwa strona wyzwania Cloudflare (Pracuj.pl, 2026-12-08), identyfikator Ray wyzerowany |
| `nofluffjobs/listing.html` | prawdziwy znacznik linków do ofert z listy kategorii; tylko 3 linki, slugi zanonimizowane |
| `nofluffjobs/offer.html` | prawdziwa struktura JSON-LD `JobPosting` (w `@graph`); wartości i opis zastąpione |
| `justjoinit/listing.html` | prawdziwa struktura listy kategorii (2026-12-17): `ItemList` jako napis JSON w danych Next.js (`self.__next_f`), z escapowanymi cudzysłowami; 3 wpisy (jeden powtórzony), slugi zanonimizowane |
| `justjoinit/offer_recorded.html` | prawdziwa struktura JSON-LD `JobPosting` strony oferty (2026-12-17); tytuł, firma, adres, logo i opis zastąpione |
| `justjoinit/offer.html` | syntetyczna strona oferty (z polami skills i poziomu, których prawdziwa strona nie ma) |
| `nofluffjobs/offer_single_value.html` | prawdziwy JSON-LD oferty (2026-12-08): jedna stawka godzinowa zamiast widełek; firma, opis, logo i lista krajów zanonimizowane/skrócone |
| `remotive/jobs_recorded.json` | prawdziwa odpowiedź API (2026-12-08, 15 ofert z różnych kategorii); firmy, opisy, adresy i id zastąpione |
| `arbeitnow/page_recorded.json` | prawdziwa koperta strony 1 (meta, links) i 4 prawdziwe oferty spoza Polski + 1 oferta z prawdziwą lokalizacją obejmującą Polskę (ze strony 3); firmy, opisy i adresy zastąpione |
| pozostałe pliki `arbeitnow/`, `remotive/`, `adzuna/` | syntetyczne, w formacie z dokumentacji API |

Nie dodawaj pełnych, prawdziwych opisów ofert: repozytorium jest publiczne. Przy nagrywaniu
nowej odpowiedzi zostaw strukturę i zastąp treść.
