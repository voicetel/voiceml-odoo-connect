# Installation and deployment

For the administrator installing the connector. Before: the
[documentation index](README.md). Next: [Getting started](getting-started.md) for a
first call, then [Configuration](configuration.md).

## What you need

| Item                             | Detail                                                                                                                                                                                                                                                                                         |
| -------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Odoo                             | 19.0 Community, PostgreSQL                                                                                                                                                                                                                                                                     |
| Python (Odoo)                    | Python 3.12 (recommended; the official `odoo:19.0` image used by `docker/odoo/Dockerfile` runs Python 3.12)                                                                                                                                                                                    |
| Python packages                  | `voiceml` (0.9.9 or later), `packaging`, `phonenumbers` and `httpx` in Odoo's Python environment                                                                                                                                                                                               |
| Provider account                 | VoiceML or Twilio: Account SID and API key (on Twilio, the Auth Token), and at least one phone number on the account                                                                                                                                                                           |
| Public URL for Odoo              | `https://`, reachable by the provider                                                                                                                                                                                                                                                          |
| For the browser phone on VoiceML | A signing key (an API key resource of the account, not the API key used for REST) and a TwiML App on the account (Odoo can create the app); browsers that allow the microphone, reach the VoiceML edge over secure WebSocket on TCP port 8443 and send UDP media (VoiceML hosts no TURN relay) |
| For the browser phone on Twilio  | The optional `voiceml_twilio_phone` add-on, a signing key (a separate API key resource of the account) and a TwiML App on the account (Odoo can create the app); browser microphone permission                                                                                                 |
| For AI agents                    | `voiceml_relay` on a public `wss://` URL, and an OpenAI-compatible chat completions endpoint with its model name and key                                                                                                                                                                       |
| For recorded-call analysis       | A model API with `/audio/transcriptions` and `/chat/completions`                                                                                                                                                                                                                               |
| Standard Odoo modules            | `base`, `bus`, `mail`, `phone_validation`, `rpc`, `sms`, `web`; `crm` for the optional `voiceml_crm` add-on                                                                                                                                                                                    |

Calls, click-to-call, the browser phone, voicemail, SMS and recorded-call analysis work
without the relay. Only AI agents need it. For the browser phone to ring, the user also
needs an Odoo tab open with the phone showing **Ready**.

## Try it locally with Docker Compose

`compose.yaml` at the repository root starts PostgreSQL 16, Odoo 19.0 with the `voiceml`
package, and the relay.

```bash
git clone --branch 19.0 https://github.com/voicetel/voiceml-odoo-connect.git
cd voiceml-odoo-connect
docker compose up --build
```

- Odoo listens on `http://localhost:8069`; the repository is mounted as an addons path,
  so `voiceml_connector`, `voiceml_crm` and `voiceml_twilio_phone` appear in the Apps
  list. Create a database and install the modules as under
  [Install the modules](#install-the-modules).
- The relay listens on port 8765. It exits at start until `RELAY_ODOO_API_KEY` is set
  (see [Mint the relay's API key](#mint-the-relays-api-key)); set `RELAY_ODOO_DB` to
  your database name as well. Once you have the key, start it with:

  ```bash
  RELAY_ODOO_DB=<database> RELAY_ODOO_API_KEY=<key> docker compose up -d relay
  ```

This file is for development. It publishes both ports on `127.0.0.1` only, uses a fixed
database password and has no TLS. Webhooks need a public `https://` URL, so a local
stack can only receive calls through a tunnel or a reverse proxy.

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
   `packaging`, `setuptools==68.2.2` and `voiceml==0.9.9`.

3. Create a database if you have none yet, update the Apps list and install **VoiceML
   Connector**.
4. Optionally install **VoiceML CRM**. It needs Odoo's **CRM** app and installs it if it
   is missing. It has no settings of its own; see
   [VoiceML CRM](../voiceml_crm/README.md).
5. For the browser phone on a Twilio company, install **VoiceML Twilio Browser Phone**
   as well. It carries Twilio's Voice JavaScript SDK and nothing else; the browser phone
   on VoiceML needs no add-on. Set the phone up as described in
   [Configuration](configuration.md#7-the-browser-phone).

Installing the connector creates four groups, two technical users
(`__voiceml_webhook__`, inactive; `__voiceml_relay__`, active with no password), eight
scheduled jobs and the list of agent tools. The jobs download recordings and voicemail,
read call prices, ask for missing SMS delivery receipts, transcribe and summarize
recorded calls, end browser conferences whose host did not join, redirect queue callers
whose wait timed out, clean up expired detached SMS media, and load SIP configurations;
see [Architecture](architecture.md#scheduled-jobs).

If you also use Odoo's `sms_twilio` module, both can be installed together. Companies
with **Send SMS via VoiceML** switched on use this module; every other company keeps its
existing SMS provider.

## Make Odoo reachable

Webhooks are signed against the URL the provider called. The module rebuilds that URL
from the company's base URL, so:

1. Set the system parameter `web.base.url` to the public `https://` address.
2. Create the system parameter `web.base.url.freeze` with value `True`, so an
   administrator signing in on another address does not overwrite it.
3. Run Odoo behind a reverse proxy that terminates TLS, with `proxy_mode = True` in the
   Odoo configuration.

If the base URL is not `https://`, every webhook is refused and saving a number's
routing raises "Odoo's base URL must use https for VoiceML".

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

### With Docker

```bash
docker build -t voiceml-relay voiceml_relay
docker run -d --name voiceml-relay --stop-timeout 120 -p 127.0.0.1:8765:8765 \
  -e RELAY_BIND=0.0.0.0:8765 \
  -e RELAY_ODOO_URL=https://odoo.example.com \
  -e RELAY_ODOO_DB=production \
  -e RELAY_ODOO_API_KEY=... \
  voiceml-relay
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

```bash
pip install ./voiceml_relay
RELAY_BIND=127.0.0.1:8765 RELAY_ODOO_URL=https://odoo.example.com \
  RELAY_ODOO_DB=production RELAY_ODOO_API_KEY=... voiceml-relay
```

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

An nginx example:

```nginx
server {
    listen 443 ssl;
    server_name relay.example.com;

    location / {
        proxy_pass http://127.0.0.1:8765;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 3600s;
    }
}
```

With this, the company's **Relay URL** is `wss://relay.example.com`, without a path.

Use `https://` for `RELAY_ODOO_URL` unless the relay and Odoo share a private network;
the API key is sent on every request.

### Mint the relay's API key

The relay signs in to Odoo with an API key of the relay technical user. There is no
button for this yet. In an Odoo shell (`odoo shell -d <database>`):

```python
relay = env.ref("voiceml_connector.user_voiceml_relay")
key = env(user=relay.id, su=True)["res.users.apikeys"]._generate(
    scope="rpc", name="relay", expiration_date=None
)
env.cr.commit()
print(key)
```

Put the printed value in `RELAY_ODOO_API_KEY`. It is shown once. To rotate it, delete
the key under the relay user's **API Keys** and mint a new one.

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
provider is then refused with "Set the VoiceML Account SID and API key first.", and no
webhook is accepted. To try the copy against a provider, enter the credentials of a test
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
