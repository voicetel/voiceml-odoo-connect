1. Install the module in an Odoo 19.0 Community instance with the Python packages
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

When upgrading an existing database to 19.0.1.1.0, update with
`-u voiceml_connector,voiceml_crm`: a migration updates the record rule that lets
ring-group members see the calls that rang them.

When upgrading to 19.0.2.0.0, update with
`-u voiceml_connector,voiceml_crm,voiceml_twilio_phone` (the modules installed). The
old SIP tables and their passwords are dropped and `voiceml_twilio_inbound` is retired;
a VoiceML company then sets up the browser phone with a signing key and a TwiML App.
From 19.0.2.38.0 the account's SIP configuration can be loaded again under **VoiceML ›
Configuration › SIP**; passwords cannot be read back.

When upgrading to 19.0.2.2.0, update with `-u voiceml_connector`: a migration updates
the record rule so that the colleague an internal call rang can see it. Then press
**Route Browser Calls to Odoo** again, so that calls between colleagues get their final
status.

When upgrading to 19.0.2.34.0, a migration leaves one default caller ID per company (a
validated one first, otherwise the oldest) before a unique index is added.

When upgrading to 19.0.2.35.0, a migration moves each automatically created SMS
contact, named after its number and with no company, to the one company its texts
belong to.
