# Third-party notices

The voiceml_connector Odoo module and the voiceml_relay service depend on third-party
packages that keep their own licences. None of them is vendored into this repository;
they are installed from package indexes at build time.

| Package                        | Used by                             | Licence                  | Upstream                                       |
| ------------------------------ | ----------------------------------- | ------------------------ | ---------------------------------------------- |
| Odoo 19.0 Community (`odoo`)   | voiceml_connector (runtime)         | GNU LGPL-3.0             | https://github.com/odoo/odoo (branch 19.0)     |
| `voiceml` (VoiceML Python SDK) | voiceml_connector, voiceml_relay    | see the package metadata | https://github.com/voicetel/voiceml-python-sdk |
| `sip.js` (SIP over WebSocket)  | voiceml_connector (browser phone)   | MIT                      | https://github.com/onsip/SIP.js (v0.21.2)      |
| PostgreSQL                     | development and production database | PostgreSQL Licence       | https://www.postgresql.org/about/licence/      |
| Docker image `odoo:19.0`       | local development (compose)         | GNU LGPL-3.0             | https://hub.docker.com/_/odoo                  |

Tooling used by the repository (pre-commit, ruff, prettier, eslint, pytest, mypy,
copier) is not distributed with the software and needs no notice beyond the tools' own
licences.
