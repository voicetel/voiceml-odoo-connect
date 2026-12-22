1. Install the module in an Odoo 20.0 Community instance with the Python packages
   `voiceml` (0.9.9 or later), `packaging`, `phonenumbers` and `httpx` available (the VoiceML RTC SDK is bundled). See
   `requirements.txt`. The module depends on the standard modules `base`, `bus`, `mail`,
   `phone_validation`, `rpc`, `sms` and `web`.
2. Optionally install `voiceml_crm` as well, to link calls to CRM leads and
   opportunities. It depends on `crm` and on this module.
3. Deploy `voiceml_relay` alongside Odoo so the module's public `wss://` relay URL is
   reachable by the provider. It is needed for AI voice agents only. The repository
   `compose.yaml` runs Odoo, PostgreSQL and the relay together; set `RELAY_ODOO_DB` and
   `RELAY_ODOO_API_KEY` for the relay service. The relay must be served at the root of
   its host; a path prefix is not supported.
4. If you use the stock Twilio SMS provider too, install `sms_twilio` alongside it: the
   module coexists with it and passes non-VoiceML companies through untouched.

The browser phone needs no extra installation on VoiceML: the connector ships the
VoiceML RTC SDK. On a Twilio company, install the optional `voiceml_twilio_phone`
add-on, which ships Twilio's Voice JavaScript SDK. The browser must allow microphone
access.

Before any upgrade, bring the Python package up to date:
`pip install --upgrade "voiceml>=0.9.9" packaging`. Odoo refuses to upgrade the module with an
older one.

Update with `-u voiceml_connector,voiceml_crm,voiceml_twilio_phone` (the modules
installed). The runbook and the note for each release are in `docs/upgrading.md`; two
need action afterwards: 19.0.2.0.0, where a VoiceML company sets the browser phone up
again, and 19.0.2.2.0, where **Route Browser Calls to Odoo** is pressed again.

To move a database from Odoo 19, first update the connector there to its latest version
from the `19.0` branch: its upgrade steps run on Odoo 19 only. Then upgrade the database
to Odoo 20 and update the module with the code of the `20.0` branch.
