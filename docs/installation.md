# Installation and deployment

For the administrator installing the connector. Before: the
[documentation index](README.md). Next: [Getting started](getting-started.md) for a
first call, then [Configuration](configuration.md).

## What you need

| Item                                | Detail                                                                                                                                                                                                                                                                                                    |
| ----------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Odoo                                | 19.0 Community, PostgreSQL                                                                                                                                                                                                                                                                                |
| Python (Odoo)                       | Python 3.12 (recommended; the official `odoo:19.0` image used by `docker/odoo/Dockerfile` runs Python 3.12)                                                                                                                                                                                               |
| Python packages                     | `voiceml` (0.9.9 or later), `packaging`, `phonenumbers` and `httpx` in Odoo's Python environment                                                                                                                                                                                                          |
| Provider account                    | VoiceTel or Twilio: Account SID and API key (with Twilio, the Auth Token), and at least one phone number on the account                                                                                                                                                                                   |
| Public URL for Odoo                 | `https://`, reachable by the provider                                                                                                                                                                                                                                                                     |
| For the browser phone with VoiceTel | A signing key (an API key resource of the account, not the API key used for REST) and a TwiML App on the account (Odoo can create the app); browsers that allow the microphone, reach VoiceTel's VoiceML edge over secure WebSocket on TCP port 8443 and send UDP media (VoiceTel provides no TURN relay) |
| For the browser phone with Twilio   | The optional `voiceml_twilio_phone` add-on, a signing key (a separate API key resource of the account) and a TwiML App on the account (Odoo can create the app); browser microphone permission                                                                                                            |
| For AI agents                       | `voiceml_relay` on a public `wss://` URL, and an OpenAI-compatible chat completions endpoint with its model name and key                                                                                                                                                                                  |
| For recorded-call analysis          | A model API with `/audio/transcriptions` and `/chat/completions`                                                                                                                                                                                                                                          |
| Standard Odoo modules               | `base`, `bus`, `mail`, `phone_validation`, `rpc`, `sms`, `web`; `crm` for the optional `voiceml_crm` add-on                                                                                                                                                                                               |

Calls, click-to-call, the browser phone, voicemail, SMS and recorded-call analysis work
without the relay. Only AI agents need it. For the browser phone to ring, the user also
needs an Odoo tab open with the phone showing **Ready**.

## Try it locally with Docker Compose

`compose.yaml` at the repository root starts PostgreSQL 16, Odoo 19.0 with the `voiceml`
package, and the relay.

Docker Compose reads `.env` in the directory containing `compose.yaml` and interpolates
every `${...:?}` variable in the whole file on every `docker compose` command. Both
`POSTGRES_PASSWORD` and `RELAY_ODOO_API_KEY` must therefore be non-empty in `.env` even
for commands that only build or start `db` and `odoo`.

1. Clone the branch and create a `.env` file readable only by its owner:

   ```bash
   git clone --branch 19.0 https://github.com/voicetel/voiceml-odoo-connect.git
   cd voiceml-odoo-connect
   install -m 600 /dev/null .env
   ```

   Fill `.env` with an editor using plain `NAME=value` lines (no `export` or quotes),
   with a temporary non-empty placeholder for the relay key:

   ```text
   POSTGRES_PASSWORD=<choose a database password>
   RELAY_ODOO_API_KEY=pending-mint
   ```

   `.env` holds secrets and is **not** listed in this repository's `.gitignore`. Keep
   its mode at `0600` (`chmod 600 .env`), never stage or commit it (`git add` explicit
   paths only, never `git add .`), and never pass either value on a command line.

2. Build and start only PostgreSQL and Odoo, not the relay:

   ```bash
   docker compose up -d --build db odoo
   ```

   Odoo listens on `http://localhost:8069`; the repository is mounted as an addons path,
   so `voiceml_connector`, `voiceml_crm` and `voiceml_twilio_phone` appear in the Apps
   list. Create a database and install the modules as under
   [Install the modules](#install-the-modules).

3. Once the database exists and the modules are installed, mint the relay's API key as
   described under [Mint the relay's API key](#mint-the-relays-api-key). For this
   Compose stack, open the shell with
   `docker compose exec odoo /entrypoint.sh odoo shell -d <database>` instead of
   `odoo shell -d <database>` so Odoo gets the container's database host and password.

4. In `.env`, replace the placeholder on the `RELAY_ODOO_API_KEY` line with the key just
   printed. Set `RELAY_ODOO_DB=<database>` too if the database is not named `odoo`
   (`compose.yaml` defaults `RELAY_ODOO_DB` to `odoo`). Keep mode `0600`, then start the
   relay:

   ```bash
   docker compose up -d relay
   ```

   `compose.yaml` sets `RELAY_BIND` to `0.0.0.0:8765` (published on `127.0.0.1:8765`),
   `RELAY_ODOO_URL` to `http://odoo:8069` on the private Compose network, and
   `stop_grace_period` to `120s`. It sets no restart policy: a relay started without a
   valid `RELAY_ODOO_API_KEY` exits with status 2 and stays stopped until
   `docker compose up -d relay` is run again with a valid key.

This file is for development. It publishes both ports on `127.0.0.1` only, uses the
database password from `.env` and has no TLS. Webhooks need a public `https://` URL, so
a local stack can only receive calls through a tunnel or a reverse proxy.

## Install the modules

1. Put `voiceml_connector` on Odoo's addons path, and `voiceml_crm` beside it if you
   want calls on leads and opportunities. For the browser phone on a Twilio company, put
   `voiceml_twilio_phone` beside them as well.
2. Install the Python dependencies in the environment Odoo runs in:

   ```bash
   pip install --upgrade "voiceml>=0.9.9" packaging phonenumbers httpx
   ```

   Odoo refuses to install or upgrade the module with an older `voiceml`, and names the
   version it found. `requirements.txt` at the repository root lists them. On the
   official `odoo:19.0` image, Debian's `typing_extensions` is too old and cannot be
   removed by pip; `docker/odoo/Dockerfile` shows the working install:

   ```dockerfile
   FROM odoo:19.0@sha256:0b0bac1f55c6d36fbad228601eba490ba7ac819d8e08eb8c25221675ebc10de7
   USER root
   # typing_extensions comes from a Debian package pip cannot uninstall
   COPY odoo-requirements.txt /tmp/odoo-requirements.txt
   RUN pip install --no-cache-dir --break-system-packages --ignore-installed \
           --require-hashes -r /tmp/odoo-requirements.txt
   USER odoo
   ```

   `docker/odoo/odoo-requirements.txt` is compiled with hashes from
   `docker/odoo/odoo-requirements.in`, which pins `typing_extensions>=4.16`,
   `packaging`, `setuptools==84.1.0` and `voiceml==0.9.9`.

3. Create a database if you have none yet, update the Apps list and install
   **VoiceML/TwiML connector**.
4. Optionally install **VoiceML CRM**. It needs Odoo's **CRM** app and installs it if it
   is missing. It has no settings of its own; see
   [VoiceML CRM](../voiceml_crm/README.md).
5. For the browser phone in a company using Twilio, install **VoiceML/TwiML Phone** as
   well. It carries Twilio's Voice JavaScript SDK and nothing else; a company using
   VoiceTel needs no add-on for the browser phone. Set the phone up as described in
   [Configuration](configuration.md#7-the-browser-phone).

Installing the connector creates four groups, two technical users
(`__voiceml_webhook__`, inactive; `__voiceml_relay__`, active with no password), nine
scheduled jobs and the list of agent tools. The jobs download recordings and voicemail,
read unfinished call statuses, read call prices, ask for missing SMS delivery receipts,
transcribe and summarize recorded calls, end browser conferences whose host did not
join, redirect queue callers whose wait timed out, clean up expired detached SMS media,
and load SIP configurations; see [Architecture](architecture.md#scheduled-jobs).

If you also use Odoo's `sms_twilio` module, both can be installed together. Companies
with **Send SMS via the Voice Provider** switched on use this module; every other
company keeps its existing SMS provider.

## Make Odoo reachable

Webhooks are signed against the URL the provider called. The module rebuilds that URL
from the company's base URL, so:

1. Set the system parameter `web.base.url` to the public `https://` address.
2. Create the system parameter `web.base.url.freeze` with value `True`, so an
   administrator signing in on another address does not overwrite it.
3. Run Odoo behind a reverse proxy that terminates TLS, with `proxy_mode = True` in the
   Odoo configuration.

If the base URL is not `https://`, every webhook is refused and saving a number's
routing raises "Odoo's base URL must use https for the voice provider".

The proxy must pass the path and query string through unchanged. The signature covers
them exactly.

## Deploy the relay

The relay declares `requires-python = ">=3.10"` and has two dependencies (`httpx`,
`websockets`). Production runs **Python 3.12**: the relay image in
`voiceml_relay/Dockerfile` is built from `python:3.12-slim`. Python 3.12 is the
recommended version for both production and local development.

Python 3.10 (end-of-life 2026-10-01) is **legacy / best-effort** only: installing on
3.10 is still allowed by package metadata, but it is not a recommended deployment
target. Relay CI tests both Python 3.12 (production, resolving `websockets` 17) and
Python 3.10 (legacy compatibility, resolving `websockets` 16). Odoo itself uses its base
image's Python (3.12 on the official `odoo:19.0` image); on the `19.0` branch Odoo CI
uses OCA's pinned `py3.10` images (Python 3.10) for compatibility with OCA's Odoo 19
test environment.

### Mint the relay's API key

The relay signs in to Odoo over RPC as the technical user `__voiceml_relay__`
(`voiceml_connector.user_voiceml_relay`), which is active and has no login password.
Nobody can sign in to Odoo's web interface with it, so its API key is the relay's only
way in, and there is no settings button for it. Mint this key **before** starting the
relay: if `RELAY_ODOO_API_KEY` is empty or missing at startup, the relay prints
`"RELAY_ODOO_API_KEY is required"` and exits with status 2.

In an Odoo shell (`odoo shell -d <database>` on an Odoo host with the addons path set;
for the local Compose stack use
`docker compose exec odoo /entrypoint.sh odoo shell -d <database>`):

```python
relay = env.ref("voiceml_connector.user_voiceml_relay")
key = env(user=relay.id, su=True)["res.users.apikeys"]._generate(
    scope="rpc", name="relay", expiration_date=None
)
env.cr.commit()
print(key)
```

Put the printed value in `RELAY_ODOO_API_KEY` in an env file with mode `0600` (see
[With Docker](#with-docker) or [Without Docker](#without-docker)), never on a command
line. The key is shown once; Odoo stores only a hash of it.

**Key rotation.** Replace a key in these four steps, in order. Never delete the old key
before the relay is running on the new one, and identify keys by their numeric `id`,
because key names are not unique.

1. **List existing keys and mint a new one.** In `odoo shell -d <database>` (or the
   Compose shell command above), print the existing keys, note their `id` values, then
   mint a new key. The snippet below leaves existing keys in place:

   ```python
   relay = env.ref("voiceml_connector.user_voiceml_relay")
   apikeys = env["res.users.apikeys"].sudo()
   domain = [("user_id", "=", relay.id)]
   print([(k.id, k.name, str(k.create_date)) for k in apikeys.search(domain)])
   key = env(user=relay.id, su=True)["res.users.apikeys"]._generate(
       scope="rpc", name="relay", expiration_date=None
   )
   env.cr.commit()
   print(key)
   ```

   The `id` values in the first list are the old keys. Re-running the same search after
   minting shows the new key with an `id` that was not in that list.

2. **Put the new key on the relay and restart it.** Replace `RELAY_ODOO_API_KEY` in the
   relay's env file (`relay.env` below, or `.env` for Compose; keep mode `0600`) and
   restart the relay so it loads the new environment:
   - With `docker run`, remove and recreate the container with the `docker run` command
     under [With Docker](#with-docker) (`docker restart` alone reuses the container's
     old environment and ignores edits to `relay.env`).
   - With Compose, run `docker compose up -d relay` (Compose recreates the container
     when `.env` changes).
   - Without Docker, restart the systemd service (which re-reads `EnvironmentFile=`) or
     source `relay.env` again in a fresh shell and start `voiceml-relay`.

   A restart closes live WebSocket connections and lets the relay finish delivering
   their transcripts within its drain limit (see [Operating it](relay.md#operating-it)),
   so rotate outside peak call times when live agent calls matter. If several relay
   replicas share the key, update and restart them one at a time.

3. **Verify the relay on the new key.** Confirm `/health` returns `200` and run a test
   call to an AI agent (see [Check the deployment](#check-the-deployment)). Check the
   relay log for `session_started` and no `verify_unavailable` entries with HTTP
   `status` `401` or `403` (which mean Odoo refused the relay's API key).

4. **Delete the old key last.** Only after step 3 passes, in `odoo shell -d <database>`
   (or the Compose shell) delete each recorded old key `id`, never the new key's `id`:

   ```python
   old_id = 0  # replace 0 with the old key's id recorded in step 1
   assert old_id > 0, "replace old_id with the old key's id first"
   env["res.users.apikeys"].sudo().browse(old_id).unlink()
   env.cr.commit()
   ```

   Deleting the old key first would break any relay restart or replica still holding it,
   and would leave no working key if the new one was copied incorrectly.

### With Docker

Build the image and prepare `relay.env` with mode `0600`, outside any directory you
commit from:

```bash
docker build -t voiceml-relay voiceml_relay
install -m 600 /dev/null relay.env
```

Fill `relay.env` with an editor using plain `NAME=value` lines (no `export` or quotes):

```text
RELAY_BIND=0.0.0.0:8765
RELAY_ODOO_URL=https://odoo.example.com
RELAY_ODOO_DB=production
RELAY_ODOO_API_KEY=<paste the key printed above>
```

Set `RELAY_ODOO_URL` to Odoo's origin (scheme and host, optional port, no path) and
`RELAY_ODOO_DB` to the Odoo database name (`RELAY_ODOO_DB` is required when Odoo serves
more than one database). Inside the container keep `RELAY_BIND` on `0.0.0.0:8765` so
Docker's port forwarding reaches it; the `-p 127.0.0.1:8765:8765` mapping below still
publishes it on the host's loopback only.

`relay.env` holds a secret and is not listed in this repository's `.gitignore`. Keep its
mode at `0600` (`chmod 600 relay.env`) and never stage or commit it. Do not pass the key
with `-e` on the command line: command-line arguments appear in shell history and in the
host's process list while the command runs. Start the container from the file with
`--env-file`:

```bash
docker run -d --name voiceml-relay --stop-timeout 120 -p 127.0.0.1:8765:8765 \
  --env-file relay.env voiceml-relay
```

The image runs as a non-root user, listens on `0.0.0.0:8765` and has a health check on
`/health`. `--stop-timeout 120` gives the relay time to deliver the transcripts of live
calls when it is stopped; see [Operating it](relay.md#operating-it).

The health check asks the address in `RELAY_BIND`, so another bind needs no other change
than publishing its port:

| `RELAY_BIND`                                     | The check asks      |
| ------------------------------------------------ | ------------------- |
| `0.0.0.0:8765`, every IPv4 address (the default) | `127.0.0.1:8765`    |
| `[::]:8765`, every IPv6 address                  | `[::1]:8765`        |
| `127.0.0.1:8765`, `[::1]:8765`, `10.0.0.5:8765`  | that address, only  |
| `relay:8765`, a name                             | what it resolves to |

`[::]` takes IPv6 connections only, not IPv4 ones as well. For both, keep an IPv4 bind
and let the reverse proxy take the IPv6 clients. An IPv6 bind needs a container network
with IPv6. Proxy settings (`HTTP_PROXY`) do not apply to the check.

### Without Docker

Install the package into the Python environment that will run the relay (Python versions
are covered in [Deploy the relay](#deploy-the-relay) above). Create `relay.env` with
mode `0600` in a private directory outside the checkout:

```bash
pip install ./voiceml_relay
install -m 600 /dev/null relay.env
```

Fill `relay.env` with an editor using plain `NAME=value` lines:

```text
RELAY_BIND=127.0.0.1:8765
RELAY_ODOO_URL=https://odoo.example.com
RELAY_ODOO_DB=production
RELAY_ODOO_API_KEY=<paste the key printed above>
```

Here `RELAY_BIND` is `127.0.0.1:8765` so the plain listener answers only on loopback
behind a reverse proxy on the same host (see
[TLS and the reverse proxy](#tls-and-the-reverse-proxy)). Use a private interface
address instead only when the TLS proxy runs on another host.

Keep `relay.env` at mode `0600` (`chmod 600 relay.env`) and never commit it. Load it
into the environment without putting the key on the command line:

```bash
set -a
. ./relay.env
set +a
voiceml-relay
```

Under systemd, point `EnvironmentFile=` at this file instead of sourcing it in a shell.
All settings are in [The relay service](relay.md#configuration).

### TLS and the reverse proxy

The relay speaks plain WebSocket. Put it behind a proxy that terminates TLS and serves
it as `wss://`. Two details matter because of the handshake signature:

- **Preserve the `Host` header.** The relay rebuilds the signed URL as
  `wss://<Host header><path>` and Odoo compares it, character for character, with
  `<Relay URL>/ws/<company id>`.
- **Serve the relay at the root of its host.** The relay answers only `/ws/<company id>`
  and `/health`. A path prefix is not supported: do not publish it under a sub-path and
  do not rewrite the path.

This single nginx example applies per-client and per-host handshake rate limits, passes
the WebSocket upgrade on `/ws/` only, leaves `/health` outside the handshake limits and
answers `404` on every other path. Put the three `limit_*_zone` lines inside nginx's
`http { ... }` block and the `server { ... }` block in the site's TLS configuration
(adjust the rates, bursts and connection limit for the expected call rate and the
provider's shared addresses):

```nginx
# Inside nginx's http { ... } block:
limit_req_zone $binary_remote_addr zone=relay_client:10m rate=8r/s;
limit_req_zone $server_name zone=relay_host:1m rate=40r/s;
limit_conn_zone $server_name zone=relay_connections:1m;

server {
    listen 443 ssl;
    server_name relay.example.com;
    ssl_certificate /etc/ssl/relay/fullchain.pem;
    ssl_certificate_key /etc/ssl/relay/privkey.pem;

    location /ws/ {
        # The query carries the per-call relay secret; keep it out of the access log.
        access_log off;
        limit_req zone=relay_client burst=12 nodelay;
        limit_req zone=relay_host burst=64 nodelay;
        limit_req_status 429;
        limit_conn relay_connections 200;
        proxy_pass http://127.0.0.1:8765;
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;
    }

    location = /health {
        proxy_pass http://127.0.0.1:8765;
    }

    location / {
        return 404;
    }
}
```

- With this block the company's **Relay URL** is `wss://relay.example.com`, with no
  path. `proxy_set_header Host $http_host` sends the client's `Host` header verbatim so
  the rebuilt URL matches `<Relay URL>/ws/<company id>`. Keep `proxy_pass` on loopback
  (`127.0.0.1:8765`) or a private address reachable only by this proxy, and point
  `ssl_certificate` and `ssl_certificate_key` at the deployment's certificate.
- `proxy_set_header X-Real-IP $remote_addr` replaces any incoming `X-Real-IP` with one
  client address on `/ws/`. Set `RELAY_TRUSTED_PROXY` and review the edge limits in
  [Edge limits for WebSocket upgrades](relay.md#edge-limits-for-websocket-upgrades).
- `access_log off` on `/ws/` keeps the per-call relay secret (`?t=…`) out of the proxy's
  access log. The secret is in the URL's query; do not log query strings for this
  location.
- `proxy_read_timeout` and `proxy_send_timeout` (`3600s`) bound idle gaps between
  successive reads from or writes to the upstream WebSocket, not total call length.
  `3600s` covers the full 1 to 3,600 s range of `RELAY_IDLE_TIMEOUT` (default `60` s;
  see [Configuration](relay.md#configuration)), while WebSocket traffic resets the idle
  read timer. Each call's total length is capped by the agent's **Maximum Call
  Duration** (`max_duration`, default `600` s, 10 to 14,400 s; see
  [Limits](ai-agents.md#limits)), and graceful stops use the 120-second container stop
  timeout (`stop_grace_period` in Compose, `--stop-timeout 120` with `docker run`; see
  [Operating it](relay.md#operating-it)).

Use `https://` for `RELAY_ODOO_URL` unless the relay and Odoo share a private network;
the API key is sent on every request.

### Check the deployment

```bash
curl -i https://relay.example.com/health        # 200, body "ok"
curl -i https://relay.example.com/ws/1          # 403: no valid signature
curl -i https://relay.example.com/anything      # 404
```

The `403` comes from the relay itself: a request without exactly one well-formed
`X-Twilio-Signature` header is refused before Odoo is asked. A `503` on `/ws/<id>` means
the relay could not reach Odoo, its session cap is reached, or too many signature checks
are waiting. A `429` means signature checks came too fast, from one source or in total.

These three requests all pass through the nginx block above (`location = /health`,
`location /ws/` and `location /`) and none of them uses `RELAY_ODOO_API_KEY`. To prove
the key itself works, place a test call to an AI agent and look for `session_started`
and `session_finished` in the relay's JSON log. A `verify_unavailable` log line with
`status` `401` or `403` on a signed handshake means Odoo refused the relay's API key:
check `RELAY_ODOO_DB` and mint a fresh key as under
[Mint the relay's API key](#mint-the-relays-api-key). If the process exits with status 2
and prints `"RELAY_ODOO_API_KEY is required"`, it started without a non-empty
`RELAY_ODOO_API_KEY` in its environment or env file.

## After installing

Continue with [Configuration](configuration.md): enter the account, press **Sync
Account**, route the numbers, set each user's phone, and set up the browser phone.

## Copies of the database

A copy of a production database holds the provider's API key, the browser phone's
signing key and the language model's key. Started as it is, the copy acts on the real
account: it can send texts and place calls, saving a number's destination points that
number's webhooks at the copy, and a change under **SIP** is made at the provider.

Neutralize every copy before it starts: run `odoo neutralize -d <database>`. For the
connector, neutralizing forgets the three keys and switches off the browser phone,
recorded-call analysis, price fetching and the scheduled SIP load. Every request to the
provider is then refused with "Set the Account SID and API key first.", and no webhook
is accepted. To try the copy against a provider, enter the credentials of a test
account.

## Upgrading

Back up **both PostgreSQL and Odoo's filestore** before every upgrade, and prove that
the backup restores: a migration cannot be undone by putting the old code back. Odoo
runs the migrations of every release between the installed one and the new one, in
order, so an upgrade can pass several releases at once.

The runbook, and one note per release with what to do afterwards, are in
[Upgrading](upgrading.md).

## Uninstalling

Uninstalling the connector removes its models and data, and uninstalls `voiceml_crm`
with it. It does not change anything on the provider: numbers keep pointing at the Odoo
webhook URLs until you change them in the provider's console.
