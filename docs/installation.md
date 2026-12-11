# Installation and deployment

## What you need

| Item                  | Detail                                                                                                    |
| --------------------- | --------------------------------------------------------------------------------------------------------- |
| Odoo                  | 19.0 Community, PostgreSQL                                                                                |
| Python package        | `voiceml` in Odoo's Python environment (0.9.5 is the tested version)                                      |
| Provider account      | VoiceML or Twilio: Account SID and API key (on Twilio, the Auth Token)                                    |
| Public URL for Odoo   | `https://`, reachable by the provider                                                                     |
| For AI agents         | `voiceml_relay` on a public `wss://` URL, and an OpenAI-compatible chat completions endpoint with its key |
| Standard Odoo modules | `base`, `mail`, `phone_validation`, `sms`, `web`, and `rpc` (installed automatically with `base`)         |

Calls, click-to-call, voicemail and SMS work without the relay. Only AI agents need it.

## Try it locally with Docker Compose

`compose.yaml` at the repository root starts PostgreSQL 16, Odoo 19.0 with the `voiceml`
package, and the relay.

```bash
docker compose up --build
```

- Odoo listens on `http://localhost:8069`; the repository is mounted as an addons path,
  so `voiceml_connector` appears in the Apps list.
- The relay listens on port 8765. It exits at start until `RELAY_ODOO_API_KEY` is set
  (see [Mint the relay's API key](#mint-the-relays-api-key)); set `RELAY_ODOO_DB` to
  your database name as well.

This file is for development. It publishes both ports, uses a fixed database password
and has no TLS. Webhooks need a public `https://` URL, so a local stack can only receive
calls through a tunnel or a reverse proxy.

## Install the module

1. Put `voiceml_connector` on Odoo's addons path.
2. Install the Python dependency in the environment Odoo runs in:

   ```bash
   pip install voiceml==0.9.5
   ```

   On the official `odoo:19.0` image, Debian's `typing_extensions` is too old and cannot
   be removed by pip; `docker/odoo/Dockerfile` shows the working install:

   ```dockerfile
   FROM odoo:19.0
   USER root
   RUN pip install --no-cache-dir --break-system-packages --ignore-installed \
           "typing_extensions>=4.16" \
       && pip install --no-cache-dir --break-system-packages voiceml==0.9.5
   USER odoo
   ```

3. Update the Apps list and install **VoiceML Connector**.

Installing creates four groups, two technical users (`__voiceml_webhook__`, inactive;
`__voiceml_relay__`, active with no password), two scheduled jobs and the list of agent
tools.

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

The relay is a Python 3.10+ package with two dependencies (`httpx`, `websockets`).

### With Docker

```bash
docker build -t voiceml-relay voiceml_relay
docker run -d --name voiceml-relay -p 127.0.0.1:8765:8765 \
  -e RELAY_BIND=0.0.0.0:8765 \
  -e RELAY_ODOO_URL=https://odoo.example.com \
  -e RELAY_ODOO_DB=production \
  -e RELAY_ODOO_API_KEY=... \
  voiceml-relay
```

The image runs as a non-root user, listens on `0.0.0.0:8765` and has a health check on
`/health`.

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
- **Do not rewrite the path.** If the relay is published under a prefix, include the
  prefix in the company's Relay URL and forward the full path.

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

With this, the company's **Relay URL** is `wss://relay.example.com`.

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

A `503` on `/ws/<id>` means the relay could not reach Odoo, or its session cap is
reached.

## After installing

Continue with [Configuration](configuration.md): enter the account, press **Sync
Account**, route the numbers, set each user's phone.

## Upgrading

Update the code, restart Odoo with `-u voiceml_connector`, and restart the relay. The
relay stops cleanly on `SIGTERM`: it closes its sockets and delivers the transcript of
every live call before it exits, so give it a stop timeout of 30 seconds or more. Calls
in progress are disconnected by a restart.

## Uninstalling

Uninstalling the module removes its models and data. It does not change anything on the
provider: numbers keep pointing at the Odoo webhook URLs until you change them in the
provider's console.
