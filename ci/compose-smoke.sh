#!/usr/bin/env bash
# Run only in a clean disposable checkout with free ports 8000 and 8080.
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ -e .env ]]; then
    echo "Refusing to run against an existing .env; use a disposable checkout." >&2
    exit 1
fi

project="yomu-ci-$(date +%s)-$$"
occupier="${project}-old-api-ip"
compose=(docker compose --project-name "$project" -f docker-compose.yml -f ci/docker-compose.smoke.yml)
export YOMU_CI_DB_PASSWORD="$(openssl rand -hex 24)"
jwt_secret="$(openssl rand -hex 32)"
if [[ "${GITHUB_ACTIONS:-}" == "true" ]]; then
    echo "::add-mask::$YOMU_CI_DB_PASSWORD"
    echo "::add-mask::$jwt_secret"
fi

# Exclusive creation avoids replacing an existing configuration.
(umask 077; set -o noclobber; cat > .env <<ENV
DATABASE_URL=postgresql+psycopg://reader:$YOMU_CI_DB_PASSWORD@db:5432/reader
JWT_SECRET=$jwt_secret
TRANSLATION_PROVIDER=madlad
TRANSLATION_FALLBACK=
TRANSLATION_ALIGNMENT_ENABLED=false
HF_HUB_OFFLINE=1
TRANSFORMERS_OFFLINE=1
ENV
)
cleanup() {
    local status=$?
    set +e
    if (( status != 0 )); then
        "${compose[@]}" ps -a
        "${compose[@]}" logs --no-color --tail=100
    fi
    docker rm -f "$occupier" >/dev/null 2>&1 || true
    # Only the unique disposable CI project and its own volumes.
    "${compose[@]}" down --volumes --remove-orphans
    rm -f .env
    exit "$status"
}
trap cleanup EXIT

"${compose[@]}" up -d --build --wait --wait-timeout 180
"${compose[@]}" run --rm migrate alembic check
curl --fail --silent --show-error --retry 20 --retry-all-errors --retry-delay 2 http://127.0.0.1:8080/api/health
python3 ci/smoke_auth.py

# Small functional HTTP load experiment in the same disposable stack.
# No inference, no timing threshold based on shared CI runner hardware.
(
  cd backend
  YOMU_LOAD_CI=1 python3 -m scripts.load_test --base-url http://127.0.0.1:8080 \
    --confirm-isolated --users 1,2 --iterations 2 --max-error-rate 0 \
    --output ../load-results/ci-reader.json
)

# Reproduce the reported 502: replace API with a different IP while the
# original Nginx container stays alive. Reserving the old IP guarantees
# Docker cannot reuse it for the replacement API.
web_id="$("${compose[@]}" ps -q web)"
api_id="$("${compose[@]}" ps -q api)"
old_ip="$(docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$api_id")"
test -n "$old_ip"
"${compose[@]}" stop api
"${compose[@]}" rm -f api
docker run --detach --rm --name "$occupier" --network "${project}_default" --ip "$old_ip" redis:7-alpine sleep 180
"${compose[@]}" up -d --no-deps --wait --wait-timeout 180 api
new_api_id="$("${compose[@]}" ps -q api)"
new_ip="$(docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$new_api_id")"
test -n "$new_ip"
test "$old_ip" != "$new_ip"
test "$web_id" = "$("${compose[@]}" ps -q web)"
curl --fail --silent --show-error --retry 20 --retry-all-errors --retry-delay 2 http://127.0.0.1:8080/api/health
python3 ci/smoke_auth.py
echo "Nginx recovered after API replacement without restarting web."
