Settings are per company under **Settings › VoiceML** (system administrators); **VoiceML › Configuration** holds numbers, caller IDs, menus, queues, apps, agents and SIP.
`web.base.url` must be the public HTTPS URL the provider calls, set and frozen, and Odoo must run behind a TLS-terminating proxy with `proxy_mode = True`.
After entering the account, press **Sync Account**, choose a default caller ID, set each user's **VoiceML Phone**, route numbers, then set up **Browser Phone** and press **Route Browser Calls to Odoo**.
The full setup order and browser phone procedure are maintained in `docs/configuration.md`.
SIP administration is maintained in `docs/sip.md`, and known limits and numbers are maintained in `docs/limitations.md`.
