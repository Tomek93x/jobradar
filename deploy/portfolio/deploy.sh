#!/usr/bin/env bash
# Deploy the portfolio page: build, copy to the server, refresh the ConfigMaps, restart nginx.
# Usage: deploy/portfolio/deploy.sh [ssh-target]      (default: admin@tomaszherman.eu)
# The CV is optional and never committed: put it at deploy/portfolio/cv.pdf. Without it the
# "Download CV" button is hidden (stamp.py) and any CV deployed earlier is removed.
set -euo pipefail
cd "$(dirname "$0")"
TARGET=${1:-admin@tomaszherman.eu}
LIMIT=1000000   # a ConfigMap holds at most 1 MiB

./build.sh
for dir in site img cv.pdf; do
  [ -e "$dir" ] || continue
  size=$(find "$dir" -type f -exec cat {} + | wc -c)
  if [ "$size" -gt "$LIMIT" ]; then
    echo "$dir/ is $size bytes, over the 1 MiB ConfigMap limit" >&2; exit 1
  fi
done

tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/portfolio"
cp -r site img nginx portfolio.yaml "$tmp/portfolio/"
if [ -f cv.pdf ]; then cp cv.pdf "$tmp/portfolio/"; fi
tar -C "$tmp" -czf "$tmp/portfolio.tgz" portfolio
scp -q "$tmp/portfolio.tgz" "$TARGET:portfolio.tgz"

ssh "$TARGET" bash -s <<'REMOTE'
set -euo pipefail
work=$(mktemp -d); trap 'rm -rf "$work" ~/portfolio.tgz' EXIT
tar -C "$work" -xzf ~/portfolio.tgz && cd "$work/portfolio"
kubectl create namespace portfolio --dry-run=client -o yaml | kubectl apply -f -
# Server-side apply: client-side apply would copy the whole content into an annotation (256 KiB max).
cm() {
  kubectl -n portfolio create configmap "$1" --from-file="$2" --dry-run=client -o yaml \
    | kubectl apply --server-side --force-conflicts --field-manager=portfolio-deploy -f -
}
cm portfolio-site site/
cm portfolio-img img/
cm portfolio-nginx nginx/
if [ -f cv.pdf ]; then cm portfolio-cv cv.pdf; else kubectl -n portfolio delete configmap portfolio-cv --ignore-not-found; fi
kubectl apply -f portfolio.yaml
kubectl -n portfolio rollout restart deploy/portfolio
kubectl -n portfolio rollout status deploy/portfolio --timeout=120s
REMOTE
echo "deployed: https://tomaszherman.eu/"
