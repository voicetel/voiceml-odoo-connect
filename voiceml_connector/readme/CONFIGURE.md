Settings are per company under **Settings › VoiceML** (system administrators); **VoiceML › Configuration** holds numbers, caller IDs, menus, queues, apps, agents and SIP.
`web.base.url` must be the public `https://` URL the provider calls, set and frozen, and Odoo must run behind a TLS-terminating proxy with `proxy_mode = True`.
After entering the account, press **Sync Account**, choose a default caller ID, set each user's **VoiceML Phone**, route numbers, then set up **Browser Phone** and press **Route Browser Calls to Odoo**.
The full setup order and browser phone procedure are in [Configuration](https://github.com/voicetel/voiceml-odoo-connect/tree/19.0/docs/configuration.md).
Managing the account's SIP configuration is in [SIP](https://github.com/voicetel/voiceml-odoo-connect/tree/19.0/docs/sip.md), and known limits and numbers are in [Known limitations](https://github.com/voicetel/voiceml-odoo-connect/tree/19.0/docs/limitations.md).
