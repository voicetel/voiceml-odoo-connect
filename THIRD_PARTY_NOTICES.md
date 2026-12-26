# Third-party notices

The voiceml_connector and voiceml_crm Odoo modules, the voiceml_twilio_phone add-on and
the voiceml_relay service use third-party software that keeps its own licence.

## Vendored in this repository

| Package                                                                            | Used by                                           | Licence                                                | Upstream                                                                                                        | Files                                                                                                    |
| ---------------------------------------------------------------------------------- | ------------------------------------------------- | ------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| `@voicetel.com/voiceml-rtc` (VoiceML RTC SDK), browser bundle with `sip.js` inside | voiceml_connector (browser phone on VoiceML)      | MIT with Commons Clause; `sip.js`: MIT                 | https://github.com/voicetel/voiceml-rtc-sdk; `sip.js`: https://github.com/onsip/SIP.js                          | [`voiceml_connector/static/lib/voiceml-rtc/`](voiceml_connector/static/lib/voiceml-rtc/) (see `VERSION`) |
| `twilio-voice.js` (Voice JavaScript SDK)                                           | voiceml_twilio_phone (browser phone on Twilio)    | Apache-2.0; BSD-3-Clause and MIT parts                 | https://github.com/twilio/twilio-voice.js (see [VERSION](voiceml_twilio_phone/static/lib/twilio-voice/VERSION)) | `voiceml_twilio_phone/static/lib/twilio-voice/`                                                          |
| Twilio Voice SDK call sounds (release 1.0.0)                                       | voiceml_twilio_phone (local call and DTMF sounds) | Apache-2.0 (covered by `twilio-voice.js` `LICENSE.md`) | https://sdk.twilio.com/js/client/sounds/releases/1.0.0 (SDK: https://github.com/twilio/twilio-voice.js)         | `voiceml_twilio_phone/static/lib/twilio-voice/sounds/`                                                   |

The VoiceML RTC SDK bundle is shipped unmodified from the published npm package. Its
licence text is `voiceml_connector/static/lib/voiceml-rtc/LICENSE`, and the header of
`voiceml-rtc.min.js` carries both that licence and the MIT notice of `sip.js`. The
Twilio SDK's licence text travels with it as
`voiceml_twilio_phone/static/lib/twilio-voice/LICENSE.md`. The MP3 files in
`voiceml_twilio_phone/static/lib/twilio-voice/sounds/` are Twilio's default sounds
(`incoming`, `outgoing`, `disconnect`, `dtmf-0` to `dtmf-9`, `dtmf-star` and
`dtmf-hash`), copied unmodified from
`https://sdk.twilio.com/js/client/sounds/releases/1.0.0/<name>.mp3` and served by Odoo
to Twilio's `Device` instead of being downloaded from Twilio's CDN.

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

## Trademarks

Odoo is a trademark of Odoo S.A. Twilio is a trademark of Twilio Inc. VoiceTel is not
affiliated with or endorsed by Twilio.
