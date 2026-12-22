# Installation and deployment

## What you need

| Item                             | Detail                                                                                                                                                               |
| -------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Odoo                             | 20.0 Community, PostgreSQL 16 or later                                                                                                                               |
| Python (Odoo)                    | Python 3.12 (recommended; the official `odoo:20.0` image used by `docker/odoo/Dockerfile` runs Python 3.12)                                                          |
| Python packages                  | `voiceml` (0.9.9 or later), `packaging`, `phonenumbers` and `httpx` in Odoo's Python environment                                                                     |
| Provider account                 | VoiceML or Twilio: Account SID and API key (on Twilio, the Auth Token)                                                                                               |
| Public URL for Odoo              | `https://`, reachable by the provider                                                                                                                                |
| For the browser phone on VoiceML | A signing key and a TwiML App on the account; browsers that may use the microphone, reach the VoiceML edge over secure WebSocket on TCP port 8443 and send UDP media |
| For the browser phone on Twilio  | The optional `voiceml_twilio_phone` add-on, a signing key (API key) and a TwiML App on the account; browser microphone permission                                    |
| For AI agents                    | `voiceml_relay` on a public `wss://` URL, and an OpenAI-compatible chat completions endpoint with its key                                                            |
| For recorded-call analysis       | A model API with `/audio/transcriptions` and `/chat/completions`                                                                                                     |
| Standard Odoo modules            | `base`, `bus`, `mail`, `phone_validation`, `rpc`, `sms`, `web`; `crm` for the optional `voiceml_crm` add-on                                                          |

Calls, click-to-call, the browser phone, voicemail, SMS and recorded-call analysis work
without the relay. Only AI agents need it.

## Try it locally with Docker Compose

`compose.yaml` at the repository root starts PostgreSQL 16, Odoo 20.0 with the `voiceml`
package, and the relay.

```bash
docker compose up --build
```

- Odoo listens on `http://localhost:8069`; the repository is mounted as an addons path,
  so `voiceml_connector`, `voiceml_crm` and `voiceml_twilio_phone` appear in the Apps
  list.
- The relay listens on port 8765. It exits at start until `RELAY_ODOO_API_KEY` is set
  (see [Mint the relay's API key](#mint-the-relays-api-key)); set `RELAY_ODOO_DB` to
  your database name as well.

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
   official `odoo:20.0` image, Debian's `typing_extensions` is too old and cannot be
   removed by pip; `docker/odoo/Dockerfile` shows the working install:

   ```dockerfile
   FROM odoo:20.0@sha256:6db78f0b6876775dca62bd693b847e589b0c6b9c49ff5dea3a805c0f614d0655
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

3. Update the Apps list and install **VoiceML Connector**.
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
image's Python (3.12 on the official `odoo:20.0` image); on the `20.0` branch Odoo CI
uses OCA's pinned `py3.12` images (Python 3.12).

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

Neutralize every copy before it starts. Odoo.sh does it for its staging and development
builds; elsewhere run `odoo neutralize -d <database>`. For the connector, neutralizing
forgets the three keys and switches off the browser phone, recorded-call analysis, price
fetching and the scheduled SIP load. Every request to the provider is then refused with
"Set the VoiceML Account SID and API key first.", and no webhook is accepted. To try the
copy against a provider, enter the credentials of a test account.

## Upgrading

A module update is not safely reversible by putting the old code back. Migrations can
rename columns, remove views and metadata, and drop tables. Before every upgrade, make a
backup of **both PostgreSQL and Odoo's filestore**, restore it once on an isolated
scratch environment, and keep the exact old source and image references needed to run
it.

### 1. Drain the service and record the release

Choose a maintenance window. Let ordinary calls finish, stop the relay, stop Odoo's HTTP
and cron workers, and leave PostgreSQL running for the backup. Make the reverse proxy
answer `503` while Odoo is down; providers can then retry their callbacks. Stopping the
relay disconnects its live calls. Stopped before Odoo and with its stop timeout of 120
seconds, it delivers their transcripts first; a relay that is killed, or stopped after
Odoo, loses them. See [Operating it](relay.md#operating-it).

Record all of the following in the backup's manifest:

- the source tag and full commit (`git describe --tags` and `git rev-parse HEAD`);
- the Odoo and relay image names and immutable digests (`docker image inspect`);
- the Odoo Python environment, including the `voiceml` package version;
- the database name, filestore location, and installed VoiceML add-ons and versions.

### 2. Back up PostgreSQL and the filestore

The commands below use the development Compose service names as an example. Adapt them
to the production host; do not run them against the development stack and assume that
proves a production backup. Set `DB` to the production database and choose an encrypted,
access-controlled backup directory outside the host:

```bash
export DB=odoo
export BACKUP=/secure-backups/voiceml/$(date -u +%Y%m%dT%H%M%SZ)
mkdir -p "$BACKUP"
chmod 700 "$BACKUP"

# Odoo and the relay are stopped; PostgreSQL is still running.
docker compose exec -T db pg_dump -U odoo --format=custom "$DB" \
  > "$BACKUP/postgres.pgdump"
docker compose run --rm --no-deps --entrypoint tar odoo \
  -C /var/lib/odoo/filestore -cf - "$DB" > "$BACKUP/filestore.tar"
```

The filestore is `/var/lib/odoo/filestore/<database>` in the supplied image. It contains
recordings, MMS attachments, and other binary content that a SQL dump does not contain.
Also record a content manifest before the upgrade:

```bash
docker compose run --rm --no-deps --entrypoint bash odoo \
  -c 'cd /var/lib/odoo/filestore/"$1" && find . -type f -print0 | sort -z | xargs -0 -r sha256sum' \
  _ "$DB" > "$BACKUP/filestore.sha256"
sha256sum "$BACKUP/postgres.pgdump" "$BACKUP/filestore.tar" \
  > "$BACKUP/archive.sha256"
```

Database dumps and filestores contain customer data and provider credentials. Encrypt
them in transit and at rest, restrict access, and copy them off the source host.

### 3. Prove that the backup restores

On an isolated scratch host or Compose project, with no provider, mail, or
public-webhook access, restore into an empty database and empty filestore:

```bash
docker compose exec -T db createdb -U odoo "$DB"
docker compose exec -T db pg_restore -U odoo --no-owner --dbname="$DB" \
  < "$BACKUP/postgres.pgdump"
docker compose run --rm --no-deps --user root -v "$BACKUP":/backup:ro \
  --entrypoint bash odoo \
  -c 'mkdir -p /var/lib/odoo/filestore/"$1" && tar -C /var/lib/odoo/filestore/"$1" -xf /backup/filestore.tar --strip-components=1 && chown -R odoo:odoo /var/lib/odoo/filestore' \
  _ "$DB"
```

`pg_restore` reads the custom dump directly; do not pipe its contents through a text
tool. Compare the restored files using the same relative-path checksum command as in the
backup, with `diff -u` against `filestore.sha256`. Start the **recorded old
source/image** on scratch with cron disabled (for example `--max-cron-threads=0`), or
use `odoo shell` for verification. Query representative calls, messages, and companies,
and read a known attachment or recording to prove that its database row and filestore
content agree. The restore is not ready merely because `pg_restore` exited 0.

### 4. Apply and validate the update

Only after that restore succeeds, bring the Python package up to date in Odoo's
environment, then restart Odoo and upgrade the modules:

```bash
pip install --upgrade "voiceml>=0.9.9" packaging
```

With an older package Odoo stops the upgrade with "External dependency version mismatch"
and the version it found. Odoo reads the version with the `packaging` package, which the
official image does not have.

Update the code, restart Odoo with
`-u voiceml_connector,voiceml_crm,voiceml_twilio_phone` (leave out the add-ons that are
not installed), and restart the relay. Keep the service in maintenance until the upgrade
log is clean, the module versions are the expected ones, representative records and
filestore objects open, and signed provider smoke checks pass. Then resume normal Odoo
workers and the relay and remove the proxy's maintenance response. Stop and roll back on
a migration exception, unexpected data mismatch, missing filestore content, or failed
critical call/message check.

### 5. Roll back by restoring the matched backup

After a destructive migration, **rollback means restoring the pre-upgrade backup**. Do
not start the old code against the new or partially migrated database, and do not try to
reverse dropped tables with ad-hoc SQL.

1. Stop the relay and every new Odoo worker. Preserve the failed database, filestore,
   logs, and image references separately for diagnosis.
2. Restore PostgreSQL into a clean database (or drop/recreate the maintenance database
   only after the failed copy is preserved), then restore the matching filestore. Both
   must come from the same backup generation.
3. Repeat the attachment/recording and record checks. Deploy the exact old source
   commit, image digests, and Python dependency versions recorded in the manifest.
4. Start the old stack with cron/public access still disabled, verify its module
   versions and critical records, then enable workers and provider access. Reconcile
   provider callbacks received after the maintenance window before treating recovery as
   complete.
5. Revert any provider-console routing or TwiML App changes separately. A database and
   filestore restore does not change provider-side configuration. In particular, the
   19.0.2.0.0 migration itself leaves provider routing unchanged, but the manual routing
   actions described below do not.

Keep the known-good backup until the old or replacement release has passed validation.
Restoring an older filestore over a newer database (or the reverse) can permanently
orphan recordings and attachments.

## From Odoo 19

The connector for Odoo 20 has no steps for databases of earlier connector versions:

1. On Odoo 19, update the connector to its latest version from the `19.0` branch, and
   follow the notes below for the versions you pass.
2. Upgrade the database to Odoo 20 with Odoo's upgrade service, as for any Odoo
   database. This step has not been tried with the connector yet: test it on a copy.
3. Run the connector from the `20.0` branch, with
   `-u voiceml_connector,voiceml_crm,voiceml_twilio_phone` (the add-ons installed).

What is different on Odoo 20:

- It needs PostgreSQL 16 or later.
- Odoo's own **Call** button on a phone field calls through VoiceML for VoiceML users,
  where Odoo 19 had a second button beside it. It still opens the device's phone for
  everyone else, and for a user with neither a browser phone nor a VoiceML Phone.
- The access rights and the rules on which records a user sees are one list,
  `security/ir.access.csv`. It is updated with the module.

A database that is already on Odoo 20 gets, with the update to 20.0.2.37.0 or later, the
two repairs described below under 19.0.2.34.0 and 19.0.2.35.0.

## Upgrade notes by release

Odoo runs the migrations of every release between the installed one and the new one, in
order, so an upgrade can pass several releases at once. Read the notes from the release
you have upwards, and do what each asks after the upgrade.

### Upgrading to 19.0.1.1.0

This and the sections below are about updates on Odoo 19.

The migration updates the "own calls" record rule on existing databases, so that
ring-group members can read the calls that rang them. The rule is loaded once and never
overwritten by a plain module update, which is why a migration carries the change. New
databases get the rule at installation.

### Upgrading to 19.0.2.0.0

`voiceml_connector` 19.0.2.0.0 and `voiceml_twilio_phone` 19.0.2.0.0 replace the SIP
browser phone with the provider's RTC SDK; see [Browser phone](browser-phone.md). The
migration:

- moves the settings of the Twilio add-on (**Twilio Browser Transport**, the API key SID
  and secret, the TwiML App SID) to the connector's **Browser Phone** settings;
- merges **Ring VoiceML Browser** and **Ring Twilio Browser** into **Ring Browser
  Phone**: a user who rang in the browser in a company, under either flag, still does;
- drops the SIP domain, credential list and credential tables, so no SIP password stays
  in the database, and the tables of the old pending browser calls and Twilio dial
  tickets;
- retires `voiceml_twilio_inbound`, whose work is now done by the connector. Its
  directory is gone from the repository; Odoo logs two warnings once, that its manifest
  is missing.

After the upgrade:

1. **On a VoiceML company** the browser phone is off. Create a signing key on the
   account, enter it with a TwiML App under **Settings › VoiceML › Browser Phone**,
   switch on **Browser Phone** and press **Route Browser Calls to Odoo**; see
   [Configuration](configuration.md#7-the-browser-phone). Until then users have
   click-to-call by callback.
2. **On a Twilio company** the phone keeps working: `voiceml_twilio_phone` still answers
   the TwiML App's old address, `/voiceml/webhook/twilio/app`. Press **Route Browser
   Calls to Odoo** to move the app to the new address, `/voiceml/webhook/phone/app`.
3. The upgrade changes nothing on the provider, and the SIP credentials stay on the
   account. 19.0.2.0.0 itself dropped the SIP tables and did not answer
   `/voiceml/webhook/sip`, but current versions answer that route. On VoiceML, a SIP
   domain whose Voice URL points at `/voiceml/webhook/sip` routes calls from a
   registered extension with an assigned **User** through Odoo and logs them (unknown,
   unregistered or unassigned callers are refused). To point a domain at Odoo or set
   this routing after the upgrade, open **VoiceML › Configuration › SIP › Domains**,
   open the domain and press **Route Calls to Odoo**: it sets the domain's Voice URL to
   `/voiceml/webhook/sip` and its status callback to `/voiceml/webhook/call-status` (the
   company's base URL must start with `https://`). From 19.0.2.38.0, load credentials
   with **Load SIP Configuration** and change or delete them under **VoiceML ›
   Configuration › SIP › Domains** and **Credential Lists** (see [SIP](sip.md)), or do
   so in the provider's console. Their passwords cannot be read back: give a phone a new
   one with **New Password**.

Phone favorites that the SIP phone stored in the browser move to the browser phone: the
upgrade records where they were, and each browser moves its own the first time it signs
in.

### Upgrading to 19.0.2.2.0

`voiceml_connector` 19.0.2.2.0 adds calls between colleagues from the browser phone and
Do Not Disturb; see [Browser phone](browser-phone.md#calls-to-a-colleague). The
migration updates the "own calls" record rule of an existing database, so that the
colleague an internal call rang can read it.

After the upgrade, press **Route Browser Calls to Odoo** again under **Settings ›
VoiceML › Browser Phone** in each company with a browser phone. It adds the TwiML App's
status callback, `/voiceml/webhook/call-status`, from which a call to a colleague gets
its final status. Until then such a call may keep a status short of its final one.

### Upgrading to 19.0.2.8.0

The migration puts the texts sent and received before 19.0.2.8.0 in the browser phone's
conversations by naming their number. A text whose number it cannot name stays out of
them.

### Upgrading to 19.0.2.34.0

The migration leaves one default caller ID per company before the module adds a unique
index on it. A validated caller ID wins over an unvalidated one; otherwise the oldest
stays the default. Check the default caller ID of each company after the upgrade.

### Upgrading to 19.0.2.35.0

The migration gives automatically created SMS contacts their company. A contact named
after its number, with no company, whose texts through the connector all belong to one
company, is moved to that company. Named contacts, and numbers that texted more than one
company, are left as they are.

## Uninstalling

Uninstalling the connector removes its models and data, and uninstalls `voiceml_crm`
with it. It does not change anything on the provider: numbers keep pointing at the Odoo
webhook URLs until you change them in the provider's console.
