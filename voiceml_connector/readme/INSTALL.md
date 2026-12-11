1. Install the module in an Odoo 19.0 Community instance with the
   `voiceml` Python package available (it is the module's only external
   dependency; see `requirements.txt`).
2. Deploy `voiceml_relay` alongside Odoo so the module's public
   `wss://` relay URL is reachable by the provider. The repository
   `compose.yaml` runs Odoo, PostgreSQL and the relay together; set
   `RELAY_ODOO_DB` and `RELAY_ODOO_API_KEY` for the relay service.
3. If you use the stock Twilio SMS provider too, install `sms_twilio`
   alongside it: the module coexists with it and passes non-VoiceML
   companies through untouched.
