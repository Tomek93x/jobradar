#!/usr/bin/env bash
# Smoke test of the public apps on tomaszherman.eu (read-only: plain GET requests).
#
# For every host: HTTP status and response time of "/" and of the health endpoint (the
# first of HEALTH_PATHS that is not a 404; none found means "no health endpoint", not an
# error) and the number of days until the HTTPS certificate expires. Prints a summary
# table and exits with 1 if any host failed.
#
# Usage: scripts/smoke_test.sh [host ...]
# Env:   CERT_MIN_DAYS (default 14)  - fewer days left counts as an error
#        TIMEOUT       (default 15)  - seconds per request
# Needs: bash, curl, openssl, GNU date (Git Bash on Windows or Linux).
set -uo pipefail

DOMAIN="tomaszherman.eu"
DEFAULT_HOSTS=(
  "$DOMAIN"
  "jobradar.$DOMAIN"
  "airport.$DOMAIN"
  "ksef.$DOMAIN"
  "tasks.$DOMAIN"
  "orderflow.$DOMAIN"
  "clipmind.$DOMAIN"
)
CERT_MIN_DAYS="${CERT_MIN_DAYS:-14}"
TIMEOUT="${TIMEOUT:-15}"
HEALTH_PATHS=(/health /healthz /health/)

if [[ $# -gt 0 ]]; then
  HOSTS=("$@")
else
  HOSTS=("${DEFAULT_HOSTS[@]}")
fi

# Prints "<status> <seconds>" for a GET of the URL; status 000 means no response.
probe() {
  local out
  out=$(curl -sS -o /dev/null --max-time "$TIMEOUT" \
    -A "jobradar-smoke-test/1.0" \
    -w '%{http_code} %{time_total}' "$1" 2>/dev/null) || true
  [[ -n "$out" ]] || out="000 0"
  echo "$out"
}

# Prints the number of whole days until the host's certificate expires, or "?".
cert_days() {
  local end end_s now_s
  end=$(openssl s_client -connect "$1:443" -servername "$1" </dev/null 2>/dev/null \
    | openssl x509 -noout -enddate 2>/dev/null | cut -d= -f2)
  if [[ -z "$end" ]] || ! end_s=$(date -d "$end" +%s 2>/dev/null); then
    echo "?"
    return
  fi
  now_s=$(date +%s)
  echo $(((end_s - now_s) / 86400))
}

is_ok_status() { [[ "$1" =~ ^[23][0-9][0-9]$ ]]; }

rows=()
failures=0
for host in "${HOSTS[@]}"; do
  read -r home_code home_time <<<"$(probe "https://$host/")"
  health_path="-"
  health_code="404"
  health_time="-"
  for path in "${HEALTH_PATHS[@]}"; do
    read -r health_code health_time <<<"$(probe "https://$host$path")"
    if [[ "$health_code" != "404" ]]; then
      health_path="$path"
      break
    fi
  done
  days=$(cert_days "$host")

  problems=()
  is_ok_status "$home_code" || problems+=("/ -> $home_code")
  if [[ "$health_code" == "404" ]]; then
    health_code="brak"
    health_time="-"
  elif [[ "$health_code" != "200" ]]; then
    problems+=("$health_path -> $health_code")
  fi
  if [[ "$days" == "?" ]]; then
    problems+=("brak certyfikatu")
  elif ((days < CERT_MIN_DAYS)); then
    problems+=("cert za ${days} dni")
  fi

  if ((${#problems[@]} == 0)); then
    result="OK"
  else
    result="BŁĄD: $(printf '%s; ' "${problems[@]}")"
    result="${result%; }"
    failures=$((failures + 1))
  fi
  [[ "$health_time" == "-" ]] || health_time="${health_time}s"
  rows+=("$host|$home_code|${home_time}s|$health_path|$health_code|$health_time|$days|$result")
done

fmt="%-28s %-5s %-10s %-9s %-7s %-10s %-9s %s\n"
# shellcheck disable=SC2059
printf "$fmt" "HOST" "/" "CZAS /" "HEALTH" "KOD" "CZAS H" "CERT DNI" "WYNIK"
for row in "${rows[@]}"; do
  IFS='|' read -r h c t hp hc ht d r <<<"$row"
  # shellcheck disable=SC2059
  printf "$fmt" "$h" "$c" "$t" "$hp" "$hc" "$ht" "$d" "$r"
done
echo
echo "Hostów: ${#HOSTS[@]}, błędów: $failures"
((failures == 0))
