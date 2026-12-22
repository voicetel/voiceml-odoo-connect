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

To move a database from Odoo 19, first update the connector there to its latest version
from the `19.0` branch: its upgrade steps run on Odoo 19 only. Then upgrade the database
to Odoo 20 and update the module with the code of the `20.0` branch.

When upgrading a database that is already on Odoo 20 to 20.0.2.37.0, two migrations
run: one leaves one default caller ID per company (a validated one first, otherwise the
oldest) before a unique index is added, and one moves each automatically created SMS
contact, named after its number and with no company, to the one company its texts
belong to.
