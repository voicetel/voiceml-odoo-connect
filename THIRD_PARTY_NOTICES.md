# Third-party notices

The voiceml_connector and voiceml_crm Odoo modules, the voiceml_twilio_phone and
voiceml_twilio_inbound add-ons and the voiceml_relay service use third-party software
that keeps its own licence.

## Vendored in this repository

| Package                                  | Used by                                        | Licence                                | Upstream                                           | Files                                           |
| ---------------------------------------- | ---------------------------------------------- | -------------------------------------- | -------------------------------------------------- | ----------------------------------------------- |
| `sip.js` (SIP over WebSocket)            | voiceml_connector (browser phone)              | MIT                                    | https://github.com/onsip/SIP.js (v0.21.2)          | `voiceml_connector/static/lib/sip.js/`          |
| `twilio-voice.js` (Voice JavaScript SDK) | voiceml_twilio_phone (browser phone on Twilio) | Apache-2.0; BSD-3-Clause and MIT parts | https://github.com/twilio/twilio-voice.js (2.19.1) | `voiceml_twilio_phone/static/lib/twilio-voice/` |

The licence texts travel with the bundles as
`voiceml_connector/static/lib/sip.js/sip.min.js.LICENSE.txt` and
`voiceml_twilio_phone/static/lib/twilio-voice/LICENSE.md`.

## Installed from package indexes

None of these is copied into the repository; they are installed at build time.

| Package                         | Used by                                         | Licence                 | Upstream                                             |
| ------------------------------- | ----------------------------------------------- | ----------------------- | ---------------------------------------------------- |
| Odoo 19.0 Community (`odoo`)    | voiceml_connector, voiceml_crm (runtime)        | GNU LGPL-3.0            | https://github.com/odoo/odoo (branch 19.0)           |
| `voiceml` (VoiceML Python SDK)  | voiceml_connector                               | MIT with Commons Clause | https://github.com/voicetel/voiceml-python-sdk       |
| `httpx`                         | voiceml_connector, voiceml_relay                | BSD-3-Clause            | https://github.com/encode/httpx                      |
| `phonenumbers`                  | voiceml_connector (through `phone_validation`)  | Apache-2.0              | https://github.com/daviddrysdale/python-phonenumbers |
| `websockets`                    | voiceml_relay                                   | BSD-3-Clause            | https://github.com/python-websockets/websockets      |
| PostgreSQL                      | development and production database             | PostgreSQL Licence      | https://www.postgresql.org/about/licence/            |
| Docker image `odoo:19.0`        | local development (compose) and the test images | GNU LGPL-3.0            | https://hub.docker.com/_/odoo                        |
| Docker image `python:3.12-slim` | the voiceml_relay image                         | PSF-2.0                 | https://hub.docker.com/_/python                      |

`httpx` brings in `httpcore`, `h11`, `anyio`, `idna` and `certifi`, each under its own
permissive licence; `voiceml_relay/uv.lock` lists the exact versions the relay was
tested with.

Tooling used by the repository (pre-commit, ruff, prettier, eslint, pytest, mypy,
copier) is not distributed with the software and needs no notice beyond the tools' own
licences.
