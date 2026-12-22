#!/usr/bin/env bash
# Take the documentation's screenshots again, on fictional data.
#
#   bash scripts/screenshots/run.sh [NAME...]
#
# Without a name, takes them all; with names (call-log, phone-recent), only those.
# IMAGE is the browser-test image of docker/odoo-test. KEEP=1 leaves the containers
# running, and REUSE=1 takes pictures of the ones left running.
# The Docker network is internal: nothing in it can reach a provider.
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
image=${IMAGE:-voiceml-odoo:test-chrome}
name=voiceml-shots
modules=voiceml_connector,voiceml_crm
env=(-e HOST="$name-db" -e USER=odoo -e PASSWORD=odoo)

clean() {
	docker rm -f "$name" "$name-db" >/dev/null 2>&1 || true
	docker network rm "$name" >/dev/null 2>&1 || true
}

if [[ -z ${REUSE-} ]]; then
	clean
	[[ -n ${KEEP-} ]] || trap clean EXIT
	docker network create --internal "$name" >/dev/null
	docker run -d --name "$name-db" --network "$name" -e POSTGRES_USER=odoo \
		-e POSTGRES_PASSWORD=odoo -e POSTGRES_DB=postgres postgres:16 >/dev/null
	until docker exec "$name-db" pg_isready -q -h 127.0.0.1 -U odoo; do sleep 1; done
	docker run -d --name "$name" --network "$name" "${env[@]}" \
		-v "$root":/mnt/extra-addons:ro "$image" \
		odoo -d shots -i "$modules" --max-cron-threads=0 >/dev/null
	for _ in $(seq 150); do
		docker exec "$name" curl -sf -o /dev/null http://127.0.0.1:8069/web/login && break
		sleep 2
	done
	docker exec -i "$name" /entrypoint.sh odoo shell -d shots --no-http --log-level=error \
		<"$root/scripts/screenshots/seed.py"
	# the server still has the settings from before the data
	docker restart -t 5 "$name" >/dev/null
	until docker exec "$name" curl -sf -o /dev/null http://127.0.0.1:8069/web/login; do
		sleep 1
	done
fi

docker exec "$name" sh -c 'rm -rf /tmp/shots && mkdir /tmp/shots'
docker exec "$name" python3 /mnt/extra-addons/scripts/screenshots/capture.py /tmp/shots "$@"
mkdir -p "$root/docs/images"
docker cp -q "$name:/tmp/shots/." "$root/docs/images/"
