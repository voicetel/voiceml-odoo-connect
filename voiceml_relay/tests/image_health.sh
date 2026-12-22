#!/usr/bin/env bash
# image_health.sh IMAGE: Docker's view of the relay's health for each supported
# RELAY_BIND, and for a container in which nothing listens.
set -euo pipefail

image=${1:?usage: image_health.sh IMAGE}
name=relay-health-$$
failed=0

cleanup() {
  docker rm -f "$name" >/dev/null 2>&1 || true
  docker network rm "$name" >/dev/null 2>&1 || true
}
trap cleanup EXIT

# check WANT BIND [docker run option...] [-- command...]
check() {
  local want=$1 bind=$2 status=starting options=() command=()
  shift 2
  while (($#)) && [[ $1 != -- ]]; do
    options+=("$1")
    shift
  done
  (($#)) && command=("${@:2}")
  docker run -d --name "$name" \
    --health-interval 1s --health-start-period 1s \
    -e RELAY_BIND="$bind" \
    -e RELAY_ODOO_URL=http://127.0.0.1:8069 \
    -e RELAY_ODOO_API_KEY=image-health \
    "${options[@]}" "$image" "${command[@]}" >/dev/null
  for _ in $(seq 30); do
    status=$(docker inspect -f '{{.State.Health.Status}}' "$name")
    [[ $status == starting ]] || break
    sleep 1
  done
  echo "$bind: $status, expected $want"
  if [[ $status != "$want" ]]; then
    failed=1
    docker inspect -f '{{json .State.Health}}' "$name"
    docker logs "$name"
  fi
  docker rm -f "$name" >/dev/null
}

ipv6=(
  --sysctl net.ipv6.conf.all.disable_ipv6=0
  --sysctl net.ipv6.conf.lo.disable_ipv6=0
)

check healthy 0.0.0.0:8765
check healthy 127.0.0.1:9000
check healthy '[::1]:8765' "${ipv6[@]}"
check healthy '[::]:8765' "${ipv6[@]}"
# Docker DNS resolves the container name to its automatically assigned address.
docker network create "$name" >/dev/null
check healthy "$name:8765" --network "$name"
check healthy 0.0.0.0:8765 -e http_proxy=http://127.0.0.1:9
check unhealthy 0.0.0.0:8765 -- sleep 60
exit "$failed"
