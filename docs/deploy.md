# Wdrożenie: VPS z k3s, domena, Helm

Przewodnik krok po kroku: od czystego serwera Ubuntu do JobRadar pod własną domeną z HTTPS.
Chart Helm jest w `deploy/helm/jobradar`. Przetestowano go lokalnie na k3d (opis na końcu):
instalacja, upgrade, certyfikat z cert-managera, Prometheus i Grafana.

Co trafia do klastra:

| Komponent | Zasób | Uwagi |
|---|---|---|
| API (FastAPI) | Deployment + Service | uvicorn z `--proxy-headers`; `/health` (liveness), `/ready` (readiness) |
| Worker (arq) | Deployment, strategia Recreate | zadania w tle i crony (embeddingi, oceny LLM, raporty, kursy NBP) |
| Migracje | Job na każdą rewizję wydania | `alembic upgrade head`, seed demo, embeddingi; API i worker czekają w init container |
| PostgreSQL + pgvector | StatefulSet + PVC | obraz `pgvector/pgvector:pg17`, dane na `local-path` (dysk VPS) |
| Redis | Deployment | tylko kolejka zadań, bez trwałości |
| Ingress | Traefik (wbudowany w k3s) | TLS z Let's Encrypt przez cert-managera |
| Monitoring (opcja) | Prometheus + Grafana | dashboard JobRadar; dostęp przez `kubectl port-forward` |

Sekrety nigdy nie trafiają do repozytorium ani do pliku values. Tworzysz je raz poleceniem
`kubectl create secret` (krok 7).

> **Produkcja działa w wariancie „wspólny serwer”** (opis w sekcji
> [Wdrożenie produkcyjne: tomaszherman.eu](#wdrożenie-produkcyjne-tomaszhermaneu)): jeden
> Postgres i Redis dla wielu aplikacji, JobRadar i strona portfolio jako osobne przestrzenie
> nazw. Kroki 0–12 opisują prostszy wariant z bazą wbudowaną w chart.

---

## 0. Co będzie potrzebne

- **VPS z Ubuntu 24.04 LTS**, minimum 2 vCPU, 4 GB RAM i 40 GB dysku. Na mniejszej maszynie
  k3s, Postgres i aplikacja będą się dusić. Dowolny dostawca (Hetzner, OVHcloud, Contabo,
  DigitalOcean), z publicznym adresem IPv4.
- **Domena:** może być własna albo subdomena już posiadanej, np. `jobradar.twojadomena.pl`.
- **Klucz Gemini API** (Google AI Studio). Bez niego ustaw `JOBRADAR_EMBEDDING_PROVIDER`
  i `JOBRADAR_LLM_PROVIDER` na `fake`: demo działa, ale dopasowania są tylko pokazowe.
- **Na Twoim komputerze:** `ssh`, a dla wygody także `kubectl` i `helm` (można też pracować
  bezpośrednio na serwerze).

## 1. Kupno domeny i DNS

1. **Kup domenę** u dowolnego rejestratora: dla `.pl` np. OVHcloud, home.pl, nazwa.pl;
   dla `.dev`, `.app`, `.com` np. Cloudflare Registrar albo Porkbun. Liczy się tylko to,
   żeby panel pozwalał edytować rekordy DNS.
2. **Rekord A** w panelu DNS kieruje nazwę na IP serwera:

   | Typ | Nazwa | Wartość | TTL |
   |---|---|---|---|
   | A | `jobradar` (albo `@` dla całej domeny) | `IP_TWOJEGO_VPS` | 300 |

   Jeśli serwer ma IPv6, dodaj też rekord AAAA. Jeśli DNS jest w Cloudflare, na czas
   wydawania certyfikatu ustaw rekord jako *DNS only* (szara chmurka). Proxy Cloudflare
   przechwytuje wyzwanie HTTP-01.
3. **Sprawdź** (propagacja trwa zwykle kilka minut):
   ```bash
   dig +short jobradar.twojadomena.pl    # ma zwrócić IP serwera
   ```

## 2. Przygotowanie serwera

Zaloguj się jako root (dane od dostawcy). Utwórz użytkownika z sudo i logowaniem kluczem:

```bash
adduser deploy && usermod -aG sudo deploy
mkdir -p /home/deploy/.ssh && cp ~/.ssh/authorized_keys /home/deploy/.ssh/
chown -R deploy:deploy /home/deploy/.ssh && chmod 700 /home/deploy/.ssh
```

Sprawdź w nowym terminalu, że `ssh deploy@IP` działa. Dopiero potem wyłącz logowanie hasłem
i roota:

```bash
sudo sed -i 's/^#\?PasswordAuthentication.*/PasswordAuthentication no/; s/^#\?PermitRootLogin.*/PermitRootLogin no/' /etc/ssh/sshd_config
sudo systemctl restart ssh
```

Zapora: otwarte tylko SSH, HTTP i HTTPS. API Kubernetesa (6443) zostaje zamknięte
z zewnątrz.

```bash
sudo ufw allow OpenSSH && sudo ufw allow 80/tcp && sudo ufw allow 443/tcp
sudo ufw enable
```

Automatyczne poprawki bezpieczeństwa i swap (przydaje się przy 4 GB RAM):

```bash
sudo apt update && sudo apt -y upgrade && sudo apt -y install unattended-upgrades git
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile
sudo swapon /swapfile && echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

## 3. Instalacja k3s

k3s to lekki Kubernetes w jednym pliku. Ma już Traefik (Ingress), local-path (dyski
PVC) i load balancer na porty 80 i 443 serwera.

```bash
curl -sfL https://get.k3s.io | sh -s - --write-kubeconfig-mode 600
sudo k3s kubectl get nodes          # STATUS: Ready
```

Konfiguracja `kubectl` dla użytkownika `deploy`:

```bash
mkdir -p ~/.kube && sudo cp /etc/rancher/k3s/k3s.yaml ~/.kube/config
sudo chown deploy:deploy ~/.kube/config && chmod 600 ~/.kube/config
kubectl get pods -A                 # traefik, coredns, local-path-provisioner: Running
```

**Opcjonalnie, `kubectl` z własnego komputera:** skopiuj `~/.kube/config` z serwera na swój
komputer. Port 6443 jest zamknięty, więc łącz się przez tunel SSH: najpierw
`ssh -N -L 6443:127.0.0.1:6443 deploy@IP`, a w skopiowanym pliku zostaw
`server: https://127.0.0.1:6443`.

## 4. Helm

```bash
curl -fsSL https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | bash
helm version
```

(Chart testowano z Helm 4.3; używa wyłącznie składni zgodnej z Helm 3.)

## 5. cert-manager (certyfikaty Let's Encrypt)

```bash
helm install cert-manager oci://quay.io/jetstack/charts/cert-manager \
  --namespace cert-manager --create-namespace --set crds.enabled=true --wait
kubectl -n cert-manager get pods    # 3 pody Running
```

ClusterIssuer (konto ACME) utworzy chart JobRadar, jeśli podasz e-mail w kroku 8
(`certManager.createClusterIssuer=true`). Na ten adres Let's Encrypt wysyła ostrzeżenia
o wygasających certyfikatach.

## 6. Obraz aplikacji

CI buduje obraz przy każdym pushu do `main` i publikuje go w GHCR:
- `ghcr.io/tomek93x/jobradar:latest`;
- `ghcr.io/tomek93x/jobradar:sha-<7 znaków commita>`.

Do wdrożeń używaj tagu `sha-…`: wiadomo wtedy dokładnie, który kod działa, a rollback jest
prosty.

**Obraz publiczny (zalecane):** na GitHubie otwórz Packages, `jobradar`, Package settings
i ustaw Change visibility na Public. Serwer pobierze obraz bez logowania.

**Obraz prywatny:** utwórz token (GitHub, Settings, Developer settings, Personal access
tokens (classic), uprawnienie `read:packages`), a potem:

```bash
kubectl create namespace jobradar
read -rs GHCR_TOKEN   # wklej token; nie trafi do historii powłoki
kubectl -n jobradar create secret docker-registry ghcr \
  --docker-server=ghcr.io --docker-username=TWOJ_LOGIN_GITHUB --docker-password="$GHCR_TOKEN"
unset GHCR_TOKEN
```

W kroku 8 dodaj wtedy `--set "imagePullSecrets[0].name=ghcr"`.

## 7. Sekrety

Wszystkie sekrety są w jednym obiekcie Secret `jobradar-secrets`. Wartości generujesz albo
wklejasz przez `read -rs`, więc nie zostają w historii powłoki ani w żadnym pliku.

```bash
kubectl create namespace jobradar 2>/dev/null || true
read -rs GEMINI_KEY        # klucz z Google AI Studio (Enter, jeśli używasz trybu fake)
read -r CONTACT            # e-mail kontaktowy do User-Agenta pobierania ofert z API

kubectl -n jobradar create secret generic jobradar-secrets \
  --from-literal=JOBRADAR_SESSION_SECRET="$(openssl rand -hex 32)" \
  --from-literal=POSTGRES_PASSWORD="$(openssl rand -hex 24)" \
  --from-literal=JOBRADAR_GEMINI_API_KEY="$GEMINI_KEY" \
  --from-literal=JOBRADAR_FETCH_CONTACT="$CONTACT" \
  --from-literal=JOBRADAR_METRICS_TOKEN="$(openssl rand -hex 32)" \
  --from-literal=GRAFANA_ADMIN_PASSWORD="$(openssl rand -hex 12)"
unset GEMINI_KEY CONTACT
```

- `POSTGRES_PASSWORD` musi zawierać tylko znaki hex (trafia do adresu bazy w URL). Hasło
  zapisuje się w bazie przy pierwszym starcie Postgresa. Późniejsza zmiana sekretu tego
  hasła nie zmieni: najpierw `ALTER USER` w bazie.
- Opcjonalne klucze dopisujesz tak samo albo później przez
  `kubectl -n jobradar edit secret jobradar-secrets` (wartości w base64):
  - `JOBRADAR_ADZUNA_APP_ID` i `JOBRADAR_ADZUNA_APP_KEY` (źródło Adzuna);
  - `JOBRADAR_SMTP_*` i `JOBRADAR_REPORT_EMAIL_*` (raport e-mailem);
  - `JOBRADAR_TELEGRAM_BOT_TOKEN` i `JOBRADAR_TELEGRAM_CHAT_ID`.

  Po zmianie zrestartuj pody:
  `kubectl -n jobradar rollout restart deploy/jobradar-api deploy/jobradar-worker`.
- Odczyt hasła Grafany:
  `kubectl -n jobradar get secret jobradar-secrets -o jsonpath='{.data.GRAFANA_ADMIN_PASSWORD}' | base64 -d`.

## 8. Instalacja JobRadar

Pobierz chart (repozytorium jest publiczne) i przygotuj plik z ustawieniami. Plik nie
zawiera sekretów, ale trzymaj go poza repozytorium:

```bash
git clone https://github.com/Tomek93x/jobradar.git && cd jobradar
cat > ~/jobradar-values.yaml <<'EOF'
image:
  tag: sha-abc1234                # tag z GHCR (krok 6)
ingress:
  host: jobradar.twojadomena.pl   # domena z kroku 1
certManager:
  createClusterIssuer: true
  email: twoj@email.pl            # powiadomienia Let's Encrypt
config:                          # łączone z domyślnymi z values.yaml
  JOBRADAR_FETCH_SOURCES: arbeitnow   # tylko źródła z oficjalnym API (docs/sources.md)
monitoring:
  enabled: false                  # true: Prometheus + Grafana w klastrze
EOF

helm upgrade --install jobradar deploy/helm/jobradar -n jobradar -f ~/jobradar-values.yaml --wait --timeout 10m
```

Kolejność startu:
1. Postgres i Redis wstają.
2. Job `jobradar-migrate-1` czeka na bazę, migruje, ładuje dane demo i liczy embeddingi.
3. API i worker czekają w init container (`jobradar wait-for-db --migrated`), aż schemat
   będzie aktualny, i dopiero wtedy startują.

Mapa `config` łączy się z domyślną z `deploy/helm/jobradar/values.yaml` (tryb produkcyjny,
Gemini, logi JSON, cookie tylko przez HTTPS). Podajesz tylko to, co ma być inne; klucz
usuwasz wartością `null`.

## 9. Sprawdzenie

```bash
kubectl -n jobradar get pods                          # wszystko Running, migrate: Completed
kubectl -n jobradar logs job/jobradar-migrate-1 -c migrate
kubectl -n jobradar get certificate                   # READY: True (zwykle w ciągu minuty)
curl -I https://jobradar.twojadomena.pl/health        # HTTP/2 200
```

Otwórz domenę w przeglądarce i kliknij „Wypróbuj demo”.

- Strona `Źródła` pokazuje odwiedzającym portale jako „prywatne”: scrapery z
  `JOBRADAR_FETCH_SOURCES` działają co kilka godzin, ale ich oferty widzi tylko właściciel
  (logowanie na `/owner/login` tokenem `JOBRADAR_ADMIN_API_TOKEN`). Wymagają
  `JOBRADAR_FETCH_CONTACT` w Secrecie.
- `https://…/metrics` zwraca 404: metryki są dostępne tylko na wewnętrznym porcie podów.

## 10. Aktualizacje i rollback

Nowa wersja to nowy tag obrazu:

```bash
cd ~/jobradar && git pull                      # zmiany w chartcie (jeśli są)
helm upgrade jobradar deploy/helm/jobradar -n jobradar -f ~/jobradar-values.yaml \
  --set image.tag=sha-NOWYTAG --wait --timeout 10m
```

- Każda rewizja dostaje nowy Job migracji.
- Pody API wymieniane są po kolei: nowe zaczynają przyjmować ruch dopiero po migracji
  i udanym `/ready`.
- Cofnięcie:
  ```bash
  helm history jobradar -n jobradar
  helm rollback jobradar <REWIZJA> -n jobradar
  ```
  Rollback nie cofa migracji bazy. Jeśli nowa wersja zmieniała schemat, najpierw sprawdź
  migrację w dół (`alembic downgrade`) na kopii bazy.

## 11. Kopie zapasowe bazy

Dane są na dysku VPS (PVC `data-jobradar-postgres-0`, local-path). Najprostsza kopia to
codzienny `pg_dump` z crona na serwerze:

```bash
mkdir -p ~/backups
cat > ~/backup-jobradar.sh <<'EOF'
#!/bin/sh
set -e
kubectl -n jobradar exec jobradar-postgres-0 -- pg_dump -U jobradar -Fc jobradar > ~/backups/jobradar-$(date +%F).dump
find ~/backups -name 'jobradar-*.dump' -mtime +14 -delete
EOF
chmod +x ~/backup-jobradar.sh
(crontab -l 2>/dev/null; echo "15 3 * * * $HOME/backup-jobradar.sh") | crontab -
```

- Kopie kopiuj też poza serwer, np. `rsync` na własny komputer albo do object storage
  dostawcy.
- Przywrócenie:
  `kubectl -n jobradar exec -i jobradar-postgres-0 -- pg_restore -U jobradar -d jobradar --clean < plik.dump`.

## 12. Monitoring (opcjonalnie)

Włącz `monitoring.enabled: true` w values i wykonaj `helm upgrade`.

- Prometheus znajduje pody wydania przez API Kubernetesa. Uprawnienia ma tylko do
  odczytu podów w tej przestrzeni nazw.
- Grafana nie jest wystawiona do internetu. Wejście przez tunel:
  ```bash
  # na serwerze
  kubectl -n jobradar port-forward svc/jobradar-grafana 3000:3000
  # na swoim komputerze
  ssh -N -L 3000:127.0.0.1:3000 deploy@IP
  ```
  Potem otwórz http://localhost:3000 (login `admin`, hasło z kroku 7). Dashboard
  „JobRadar” otwiera się jako strona startowa.
- Dane Prometheusa trzymane są 7 dni, na dysku tymczasowym poda (giną przy jego
  restarcie). Do podglądu bieżącego stanu to wystarcza.

## Wdrożenie produkcyjne: tomaszherman.eu

Stan na 10.12.2026: VPS Contabo (Ubuntu 24.04, 6 vCPU, 11 GB RAM), k3s 1.37, cert-manager.

| Adres | Co | Przestrzeń nazw |
|---|---|---|
| https://jobradar.tomaszherman.eu | JobRadar (chart `deploy/helm/jobradar`, `values-prod.yaml`) | `jobradar` |
| https://tomaszherman.eu (i `www.`) | strona portfolio (`deploy/portfolio`) | `portfolio` |
| https://clipmind.tomaszherman.eu (i `clipmind-media.` dla MinIO) | ClipMind (chart i opis w [repozytorium clipmind](https://github.com/Tomek93x/clipmind/blob/main/docs/deploy.md)) | `clipmind` |
| https://airport.tomaszherman.eu | Airport Service (Django; chart i opis w [repozytorium airport-service](https://github.com/Tomek93x/airport-service/blob/main/docs/deploy.md)) | `airport` |
| (wewnętrznie) | wspólny Postgres 17 + pgvector i Redis (`deploy/infra/infra.yaml`) | `infra` |

### Układ pod wiele aplikacji
- **Postgres:** jeden StatefulSet `infra/postgres` (dysk 20 GiB). Każda aplikacja ma własną
  bazę i własną rolę będącą jej właścicielem; inne role nie mogą się do niej połączyć
  (`REVOKE CONNECT FROM PUBLIC`). Rozszerzenia (`vector`, `unaccent`) zakłada superużytkownik,
  więc aplikacja nie potrzebuje dodatkowych uprawnień.
- **Redis:** jeden, z hasłem, tylko na kolejki. Każda aplikacja używa innego numeru bazy
  (JobRadar: `/0`, Task Manager: `/1`, KSeF Hub: `/2`, ClipMind: `/3`, następna wolna: `/4`;
  Airport i OrderFlow nie używają Redisa).
- **TLS:** wspólny `ClusterIssuer` `letsencrypt-prod` (`deploy/infra/cluster-issuer.yaml`,
  e-mail wstawiany przy `kubectl apply`, nie ma go w repo) i middleware Traefika
  `infra/redirect-https` (przekierowanie HTTP → HTTPS ustawiane adnotacją przy Ingressie, nie
  globalnie, żeby wyzwanie HTTP-01 Let's Encrypt działało po zwykłym HTTP).
- **HSTS:** middleware `infra/hsts` (`Strict-Transport-Security: max-age=31536000;
  includeSubDomains`, bez `preload`) jest podpięty globalnie do entrypointu `websecure` w
  `deploy/infra/traefik-config.yaml`, więc dostaje go każda strona na 443 bez adnotacji przy
  Ingressie. Traefik dodaje nagłówek tylko do odpowiedzi HTTPS, więc HTTP-01 działa jak wcześniej.
  Sprawdzenie: `curl -sI https://<host>/ | grep -i strict`.
- **Adres odwiedzającego:** Traefik ma `externalTrafficPolicy: Local`
  (`deploy/infra/traefik-config.yaml`, `HelmChartConfig` dla Traefika z k3s). Przy domyślnym
  `Cluster` load balancer k3s podmieniał adres źródłowy i każda aplikacja widziała każdego
  odwiedzającego jako `10.42.0.1`, więc limity „per IP” były wspólne. Na jednym węźle
  `Local` niczego nie psuje; adres trafia do aplikacji w `X-Forwarded-For` (JobRadar loguje go
  w polu `client_ip` logu dostępowego).
- **Sekrety:** `.env.infra` (hasło superużytkownika Postgresa i Redisa) i `.env.prod`
  (JobRadar) leżą tylko lokalnie, są w `.gitignore` i trafiają do klastra przez stdin SSH, bez
  wyświetlania. Secrets w k3s są szyfrowane na dysku (`--secrets-encryption`).

### Serwer (skrypty w `deploy/server/`, zainstalowane w `/usr/local/sbin`)
- `server-bootstrap`: użytkownik `admin` z sudo i kluczem, ufw (z zewnątrz tylko 22, 80, 443;
  sieci k3s `10.42.0.0/16` i `10.43.0.0/16` dozwolone wewnątrz), fail2ban dla sshd,
  automatyczne aktualizacje bezpieczeństwa (`unattended-upgrades`).
- `harden-ssh`: logowanie tylko kluczem, root bez hasła. Uruchamiany dopiero po sprawdzeniu, że
  `ssh admin@…` kluczem działa.
- `create-app-db <nazwa>`: baza i rola dla nowej aplikacji (hasło na stdin).
- `pg-backup`: kopia zapasowa (niżej).

Logowanie: `ssh admin@tomaszherman.eu` (klucz `~/.ssh/id_ed25519`). `kubectl` i `helm` działają
od razu dla `admin`, także w poleceniach `ssh admin@… '…'`: k3s zapisuje kubeconfig z grupą
`admin` (`/etc/rancher/k3s/config.yaml`), a `~/.kube/config` to dowiązanie do niego.

### Nowa wersja JobRadar
CI publikuje obraz `ghcr.io/tomek93x/jobradar:sha-<commit>`. Na serwerze, w katalogu z kopią
`deploy/` (`~/jobradar-deploy`, wgrywany przez `scp -r deploy/helm …`):
```bash
helm upgrade jobradar helm/jobradar -n jobradar -f helm/values-prod.yaml --set image.tag=sha-<commit>
kubectl -n jobradar get pods -w      # nowy Job migracji, potem api i worker
helm rollback jobradar <rewizja> -n jobradar   # gdyby coś poszło nie tak
```

Zmiana sekretów (np. nowy klucz Gemini) z Twojego komputera, w katalogu repo:
```bash
grep -v -e '^#' -e '^JOBRADAR_DB_PASSWORD=' -e '^$' .env.prod | ssh admin@tomaszherman.eu \
  'kubectl -n jobradar create secret generic jobradar-secrets --from-env-file=/dev/stdin --dry-run=client -o yaml | kubectl apply -f - && kubectl -n jobradar rollout restart deploy'
```

Włączenie Adzuny: dopisz do `.env.prod` `JOBRADAR_ADZUNA_APP_ID` i `JOBRADAR_ADZUNA_APP_KEY`
(konto na developer.adzuna.com) i wgraj sekrety poleceniem wyżej. `adzuna` jest już
w `JOBRADAR_FETCH_SOURCES` (`values-prod.yaml`); bez kluczy worker ją pomija, z kluczami
pobiera oferty o pełnej godzinie + 5 min. Sprawdzenie: panel „Źródła” albo
`kubectl -n jobradar logs deploy/jobradar-worker | grep -i adzuna`.

### Kopie zapasowe
- **Co i kiedy:** `/etc/cron.d/pg-backup` codziennie o 3:15 uruchamia `pg-backup`: osobny
  `pg_dump -Fc` każdej bazy i `pg_dumpall --globals-only` (role). Pliki trafiają do
  `/var/backups/postgres`, są trzymane 7 dni (właściciel `root:admin`, `0640`). Log:
  `/var/log/pg-backup.log`.
- **Pobranie na Twój komputer** (Git Bash na Windows albo dowolny terminal z `scp`):
  ```bash
  mkdir -p ~/backups/tomaszherman
  scp 'admin@tomaszherman.eu:/var/backups/postgres/*' ~/backups/tomaszherman/
  ```
  Tylko najnowsza kopia JobRadar: `scp "admin@tomaszherman.eu:/var/backups/postgres/jobradar-$(date +%F).dump" .`
  (przed 3:15 jest jeszcze wczorajsza). Pliki `globals-*.sql` zawierają hashe haseł ról:
  trzymaj je jak sekrety.
- **Kopia na żądanie:** `ssh admin@tomaszherman.eu sudo pg-backup`.
- **Odtworzenie** (przy wdrożeniu sprawdzone na nowej, pustej bazie: 50 ofert):
  ```bash
  kubectl -n infra cp jobradar-2026-12-10.dump postgres-0:/tmp/r.dump
  kubectl -n infra exec postgres-0 -- pg_restore -U postgres -d jobradar --clean --if-exists --no-owner --role=jobradar /tmp/r.dump
  ```
  Przed odtworzeniem zatrzymaj aplikację (`kubectl -n jobradar scale deploy --all --replicas=0`)
  i włącz ją potem z powrotem (`--replicas=1`).

### Smoke test wszystkich aplikacji
`scripts/smoke_test.sh` (bash, curl, openssl; działa w Git Bash) sprawdza z zewnątrz każdą
aplikację na `tomaszherman.eu`: kod HTTP i czas odpowiedzi `/`, endpoint zdrowia (pierwszy
z `/health`, `/healthz`, `/health/`, który nie zwraca 404) oraz liczbę dni do wygaśnięcia
certyfikatu. Na końcu jest tabela OK/BŁĄD; kod wyjścia 1, jeśli którykolwiek host ma błąd.
Same zapytania GET, bez sekretów i bez zmian na serwerze.
```bash
scripts/smoke_test.sh                              # wszystkie aplikacje
scripts/smoke_test.sh jobradar.tomaszherman.eu     # wybrane hosty
CERT_MIN_DAYS=30 scripts/smoke_test.sh             # próg certyfikatu (domyślnie 14 dni)
```

### Monitoring dostępności (Uptime Kuma)
Uptime Kuma w namespace `monitoring` pod https://status.tomaszherman.eu: manifest
`deploy/monitoring/uptime-kuma.yaml`, instrukcja (wdrożenie, monitory 7 aplikacji, publiczna
status page, powiadomienia Telegram/e-mail, kopie) w `deploy/monitoring/README.md`.

### Kolejna aplikacja
1. `printf '%s' "$HASLO" | sudo create-app-db nazwa` (hasło: litery i cyfry, np. `openssl rand -hex 32`).
2. W jej sekretach: `postgresql://nazwa:$HASLO@postgres.infra.svc.cluster.local:5432/nazwa`
   i `redis://:$HASLO_REDIS@redis.infra.svc.cluster.local:6379/4` (pierwszy wolny numer, patrz wyżej).
3. Ingress z hostem `nazwa.tomaszherman.eu` (rekord `*` już wskazuje na serwer) oraz
   adnotacjami `cert-manager.io/cluster-issuer: letsencrypt-prod` i
   `traefik.ingress.kubernetes.io/router.middlewares: infra-redirect-https@kubernetescrd`.
4. Kopie zapasowe obejmą nową bazę automatycznie.
5. Dodaj kartę projektu na stronie portfolio (`deploy/portfolio/site/index.html`: karta,
   zrzut w `img/`, wpis w mapach `/status` w `nginx/default.conf`, tłumaczenia w `site.js`).

### Strona portfolio
Statyczna strona (HTML + Tailwind 4) w `deploy/portfolio`, serwowana przez nginx bez roota:
- `site/`: `index.html` (tekst polski), `site.js` (angielski słownik, przełączniki, statusy),
  `theme.js` (motyw i język przed pierwszym renderem), ikony, `og.jpg` (podgląd 1200×630);
- `img/`: zrzuty aplikacji w WebP (640, 800 i 1280 px) i zdjęcie `photo-128/256.webp`
  (1x i 2x, kwadrat wycięty z `src/photo.jpg`; koło i obwódkę robi CSS);
- `src/og.html`: szablon `site/og.jpg`, renderowany zrzutem z przeglądarki 1200×630;
- `nginx/`: konfiguracja z nagłówkami bezpieczeństwa, gzipem, rocznym cache zasobów
  (`?v=<hash>` dopisuje `stamp.py`) i endpointem `/status/<app>`;
- `cv.pdf`: CV, poza gitem (`.gitignore`). Jeśli plik istnieje, wdrożenie go wgrywa i pokazuje
  przycisk „Pobierz CV”; jeśli nie, przycisk jest ukryty.

`/status/<app>` pyta endpoint gotowości aplikacji wewnątrz klastra (przez usługę Traefika
z nagłówkiem Host, a Airport bezpośrednio przez usługę Django) i zawsze odpowiada 200
z nagłówkiem `X-App-Status: up` albo `down`; wynik jest cache'owany 30 s.

Zmiana strony i wdrożenie (z własnego komputera, potrzebny Node do Tailwinda):
```bash
deploy/portfolio/build.sh     # CSS + hashe zasobów; zbudowany site.css jest w repo
deploy/portfolio/deploy.sh    # build, ConfigMapy (każdy < 1 MiB), apply, restart
```
Adresu e-mail nie ma w HTML: `site.js` składa link `mailto:` z odwróconych części
(atrybuty `data-mail-*`), więc boty bez JavaScriptu go nie widzą.

## Rozwiązywanie problemów

| Objaw | Przyczyna i rozwiązanie |
|---|---|
| Certyfikat długo `READY: False` | `kubectl describe certificate -n jobradar` i `kubectl -n jobradar get challenges`. Najczęściej DNS nie wskazuje jeszcze serwera, port 80 jest zamknięty (ufw albo zapora dostawcy) albo proxy Cloudflare jest włączone. |
| `ImagePullBackOff` | Obraz prywatny bez `imagePullSecrets` (krok 6) albo literówka w tagu. |
| Pody API wiszą na `Init:0/1` | Czekają na migrację: `kubectl -n jobradar logs job/jobradar-migrate-<N> -c migrate`. Błąd hasła bazy: sekret zmieniony po pierwszym starcie Postgresa (krok 7). |
| Job migracji `CreateContainerConfigError` | Brak klucza w sekrecie (`POSTGRES_PASSWORD`, `JOBRADAR_SESSION_SECRET`): `kubectl -n jobradar describe pod <pod>`. |
| Brak ocen AI, błędy 429 w logach workera | Limit darmowego API Gemini. Limity aplikacji: `JOBRADAR_LLM_DAILY_LIMIT_*` w `config`. |
| Mało pamięci | `kubectl top pods -n jobradar`, ewentualnie zmniejsz `resources` albo dodaj swap (krok 2). |

## Test lokalny na k3d

Ten sam chart da się uruchomić lokalnie na k3d (k3s w Dockerze) z wbudowanym Traefikiem.
Konfiguracja k3d trafia do osobnego pliku, więc Twój domyślny kubeconfig zostaje bez zmian.

```bash
docker build -t jobradar:prod .
k3d cluster create jobradar -p "8081:80@loadbalancer" -p "8443:443@loadbalancer" \
  --kubeconfig-update-default=false --kubeconfig-switch-context=false --wait
k3d kubeconfig get jobradar > .tools/kubeconfig && export KUBECONFIG=$PWD/.tools/kubeconfig
k3d image import jobradar:prod -c jobradar

helm install cert-manager oci://quay.io/jetstack/charts/cert-manager -n cert-manager \
  --create-namespace --set crds.enabled=true --wait
kubectl apply -f - <<'EOF'
apiVersion: cert-manager.io/v1
kind: ClusterIssuer
metadata: {name: selfsigned}
spec: {selfSigned: {}}
EOF
```

Plik `values-k3d.yaml` (poza repozytorium; sekrety testowe tylko lokalnie):

```yaml
image: {repository: jobradar, tag: prod, pullPolicy: Never}
config: {JOBRADAR_EMBEDDING_PROVIDER: fake, JOBRADAR_LLM_PROVIDER: fake}
ingress:
  host: jobradar.localhost
  tls: {enabled: true, secretName: jobradar-tls, clusterIssuer: selfsigned}
secrets:
  create: true
  values: {JOBRADAR_SESSION_SECRET: test1, POSTGRES_PASSWORD: abc123, GRAFANA_ADMIN_PASSWORD: test}
monitoring: {enabled: true}
```

```bash
helm install jobradar deploy/helm/jobradar -n jobradar --create-namespace -f values-k3d.yaml --wait
curl -k https://jobradar.localhost:8443/health
k3d cluster delete jobradar
```

**Wynik testu z 9.12.2026 (k3s v1.35, Helm 4.3):**
- **Pierwsza instalacja:** wszystkie pody Ready, Job migracji zakończony (migracje,
  50 ofert demo, embeddingi), certyfikat wydany. Przez HTTPS: `/health` i `/ready`
  zwracają 200, a `/metrics` 404.
- **Proxy:** cookie sesji ma flagę `Secure`, linki aplikacji zaczynają się od `https://`,
  czyli nagłówki proxy działają.
- **Monitoring:** Prometheus widzi cele `api` i `worker` jako `up`.
- **Upgrade do rewizji 2:** nowy Job migracji, dwie repliki API, seed bez zmian
  (idempotentny).
