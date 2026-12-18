# Monitoring dostępności: Uptime Kuma

Uptime Kuma w namespace `monitoring` pod adresem https://status.tomaszherman.eu:

- jedna replika z SQLite na wolumenie `local-path` (2 GiB);
- TLS z cert-managera (`letsencrypt-prod`), przekierowanie na HTTPS z middleware'u `infra`;
- manifest w `uptime-kuma.yaml`, bez Helma (jeden Deployment nie potrzebuje charta).

W repo nie ma żadnych sekretów:
- **konto administratora** zakładasz w przeglądarce przy pierwszym wejściu;
- **dane powiadomień** (token bota, hasło SMTP) wpisujesz w panelu, więc trafiają tylko do
  `kuma.db` na wolumenie.

## Zasoby
Stan serwera z 2026-12-18:
- **CPU:** 6 vCPU, użycie ok. 10%;
- **RAM:** 11,7 GiB, z czego ok. 8 GiB dostępne;
- **dysk:** 178 GB wolne;
- **rezerwacje (requests) węzła:** CPU 21%, pamięć 32%.

Uptime Kuma zajmuje zwykle 100–200 MiB RAM i kilka milicore'ów, więc spokojnie się zmieści.
Manifest rezerwuje 25m CPU i 128 MiB, a limit pamięci to 384 MiB.

## Wdrożenie
Z własnego komputera (Git Bash), z katalogu repo:
```bash
ssh admin@77.216.239.177 'kubectl apply -f -' < deploy/monitoring/uptime-kuma.yaml
ssh admin@77.216.239.177 'kubectl -n monitoring rollout status deploy/uptime-kuma --timeout=300s'
ssh admin@77.216.239.177 'kubectl -n monitoring get pods,pvc,ingress,certificate'
curl -sI https://status.tomaszherman.eu | head -1        # po wydaniu certyfikatu (ok. 1 min)
```

**Zaraz po wdrożeniu** otwórz https://status.tomaszherman.eu i załóż konto administratora.
Dopóki konta nie ma, strona `/setup` jest otwarta dla każdego. Jeśli wolisz zrobić to bez
publicznego adresu, załóż konto przez tunel, zanim certyfikat będzie gotowy:
`ssh -L 3001:localhost:3001 admin@77.216.239.177 'kubectl -n monitoring port-forward deploy/uptime-kuma 3001:3001'`,
a potem otwórz http://localhost:3001.

Hasła nie zapisuj w repo ani w plikach na serwerze.

## Pierwsza konfiguracja (Settings)
1. **Settings → Security:** włącz uwierzytelnianie dwuskładnikowe (2FA).
2. **Settings → Reverse Proxy → Trust Proxy: Yes.** Za Traefikiem Uptime Kuma widzi wtedy
   prawdziwe adresy IP.
3. **Settings → General:**
   - strefa czasowa `Europe/Warsaw`;
   - **Primary Base URL** = `https://status.tomaszherman.eu` (linki w powiadomieniach).
4. **Settings → Notifications → TLS Certificate Expiry:** dni ostrzeżeń, np. 21, 14 i 7.

## Monitory dla 7 aplikacji
**Add New Monitor**, dla każdego wiersza z tabeli:
- **Monitor Type:** `HTTP(s)`;
- **Heartbeat Interval:** 60 s;
- **Retries:** 2 (alarm dopiero po 3 nieudanych próbach z rzędu);
- **Heartbeat Retry Interval:** 30 s;
- **Request Timeout:** 15 s (jak `TIMEOUT` w `scripts/smoke_test.sh`);
- **Accepted Status Codes:** `200-299`;
- **Advanced:** zaznacz **Certificate Expiry Notification**.

Ścieżki są takie same jak w `scripts/smoke_test.sh`:

| Friendly Name | URL                                       |
|---------------|-------------------------------------------|
| Portfolio     | `https://tomaszherman.eu/`                |
| JobRadar      | `https://jobradar.tomaszherman.eu/health` |
| Airport       | `https://airport.tomaszherman.eu/health`  |
| KSeF Hub      | `https://ksef.tomaszherman.eu/healthz`    |
| Tasks         | `https://tasks.tomaszherman.eu/health/`   |
| OrderFlow     | `https://orderflow.tomaszherman.eu/health` |
| ClipMind      | `https://clipmind.tomaszherman.eu/healthz` |

Portfolio nie ma endpointu zdrowia, więc sprawdzana jest strona główna. Ukośnik na końcu
`/health/` w Tasks jest potrzebny, bo bez niego jest 404.

## Publiczna status page
1. **Status Pages → New Status Page:** nazwa `tomaszherman.eu`, slug `apps`.
2. W edytorze:
   - dodaj grupę „Aplikacje” i wybierz w niej 7 monitorów;
   - opcjonalnie: opis, logo, **Show Certificate Expiry**;
   - kliknij **Save**.
3. Strona jest pod https://status.tomaszherman.eu/status/apps.
4. **Settings → General → Entry Page:** wybierz tę status page. Wtedy sam adres
   https://status.tomaszherman.eu pokazuje gościom status, a panel jest pod `/dashboard`
   (wymaga logowania).

## Powiadomienia
**Settings → Notifications → Setup Notification.** Zaznacz **Default enabled** i **Apply on
all existing monitors**, potem kliknij **Test**.

### Telegram
1. W Telegramie napisz do `@BotFather`: `/newbot`, nazwa i login bota. Dostaniesz token.
2. Napisz cokolwiek do swojego nowego bota (inaczej nie może do Ciebie pisać).
3. W Uptime Kuma:
   - **Notification Type:** `Telegram`;
   - wklej **Bot Token**;
   - przy **Chat ID** kliknij **Auto Get** (bierze ID z ostatniej wiadomości do bota).

Token wpisuj tylko w panelu: daje pełną kontrolę nad botem.

### E-mail (SMTP)
1. **Notification Type:** `Email (SMTP)`.
2. Pola:
   - **Hostname** i **Port**: 465 z **Security: TLS** albo 587 ze STARTTLS;
   - **Username** i **Password**;
   - **From Email** i **To Email**.
3. Przy Gmailu użyj hasła aplikacji (Konto Google → Bezpieczeństwo → Hasła do aplikacji,
   wymaga 2FA), nie hasła do konta.

## Ograniczenia
**Ten sam serwer.** Uptime Kuma działa na tym samym serwerze co aplikacje. Gdy cały VPS albo
k3s padnie, padnie też monitoring i nikt nie dostanie powiadomienia. Na tę jedną awarię
przyda się zewnętrzny, darmowy monitor samego `https://status.tomaszherman.eu`, np. UptimeRobot
albo `scripts/smoke_test.sh` uruchamiany z własnego komputera.

**Kopie zapasowe.** Kopie bazy (`pg-backup`) nie obejmują Uptime Kuma. Kopia ręczna (kopiuje
`kuma.db` razem z plikiem WAL):
```bash
POD=$(ssh admin@77.216.239.177 'kubectl -n monitoring get pod -l app=uptime-kuma -o name')
ssh admin@77.216.239.177 "kubectl -n monitoring exec ${POD} -- tar czf - -C /app/data ." > kuma-backup.tgz
```

**Usuwanie danych.** Wolumen `local-path` ma politykę `Delete`: usunięcie PVC albo namespace'u
`monitoring` kasuje dane.

## Aktualizacja i usunięcie
**Aktualizacja:**
1. Zmień tag obrazu w `uptime-kuma.yaml`.
2. Zrób kopię zapasową.
3. Wykonaj `kubectl apply`. Strategia `Recreate` najpierw zatrzymuje stary pod.

**Usunięcie** (kasuje też dane):
```bash
ssh admin@77.216.239.177 'kubectl delete namespace monitoring'
```
