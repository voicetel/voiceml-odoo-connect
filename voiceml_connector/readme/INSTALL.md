1. Install the module in an Odoo 19.0 Community instance with the Python packages
   `voiceml`, `phonenumbers` and `httpx` available (`sip.js` is vendored). See
   `requirements.txt`. The module depends on the standard modules `base`, `mail`,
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

The browser phone needs no extra installation. It registers over WebSocket against the
user's SIP domain, which must have SIP registration enabled on the provider, and the
browser must allow microphone access.

When upgrading an existing database to 19.0.1.1.0, update with
`-u voiceml_connector,voiceml_crm`: a migration updates the record rule that lets
ring-group members see the calls that rang them.
