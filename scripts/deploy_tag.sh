#!/usr/bin/env bash
set -euo pipefail

tag="${1:?Usage: deploy_tag.sh FULL_40_CHARACTER_SHA}"
if [[ ! "$tag" =~ ^[0-9a-f]{40}$ ]]; then
    echo "Expected a full 40-character commit SHA" >&2
    exit 2
fi

cd /opt/auction-staging
exec 9>.deploy.lock
if ! flock -n 9; then
    echo "Another staging deployment is running" >&2
    exit 75
fi
image="registry:5000/auction:$tag"
previous="$(sed -n 's/^AUCTION_IMAGE=//p' .env.container)"
test -n "$previous"

docker pull "$image"
revision="$(docker image inspect "$image" --format '{{index .Config.Labels "org.opencontainers.image.revision"}}')"
test "$revision" = "$tag"

printf '%s\n' "$previous" > .previous-image
sed -i "s|^AUCTION_IMAGE=.*|AUCTION_IMAGE=$image|" .env.container
docker compose --env-file .env.container up -d --no-build --pull never

for attempt in $(seq 1 30); do
    health="$(docker inspect auction-staging-app-1 --format '{{.State.Health.Status}}')"
    if [ "$health" = healthy ]; then
        break
    fi
    sleep 2
done

test "$health" = healthy
test "$(docker inspect auction-staging-db-1 --format '{{.State.Health.Status}}')" = healthy
test "$(docker inspect auction-staging-migrate-1 --format '{{.State.ExitCode}}')" = 0
test "$(curl -fsS --max-time 5 http://172.16.10.10:8011/health)" = '{"status":"ok"}'
test "$(curl -fsS --max-time 5 http://172.16.10.10:8011/version)" = "{\"version\":\"$image\"}"

test "$(docker inspect auction-staging-app-1 --format '{{.Config.Image}}')" = "$image"
test "$(docker inspect auction-staging-app-1 --format '{{.Image}}')" = \
    "$(docker image inspect "$image" --format '{{.Id}}')"
docker compose --env-file .env.container exec -T app python -m scripts.release_smoke </dev/null

echo "Release verified: $image"
echo "Previous image saved in /opt/auction-staging/.previous-image"
