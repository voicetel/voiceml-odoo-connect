All settings are per company, under *Settings › VoiceML*.

- **Voice Provider**: `VoiceML` or `Twilio`. This switches the API host and
  the provider-specific flags (which `<ConversationRelay>` attributes are
  per-call, which tools are available) in one place.
- **API Host** (derived), **Account SID**, **API Key**: the account the
  module talks to. The API key is write-only for administrators.
- **Relay URL**: the public `wss://` base URL of the `voiceml_relay` service.
- **LLM Base URL / Model / API Key**: an OpenAI-compatible endpoint the relay
  streams the agent's replies from.
- **Send SMS via VoiceML** and a **Default SMS Number**.

Two things must be true before any webhook or relay handshake is accepted:

- `web.base.url` must be an `https://` URL the provider can reach (callbacks
  are signed against it).
- The relay's `RELAY_ODOO_API_KEY` must be an rpc bearer key minted for the
  relay user. There is no settings button yet; run this in an Odoo shell:

  ```python
  relay = env.ref("voiceml_connector.user_voiceml_relay")
  key = env(user=relay.id, su=True)["res.users.apikeys"]._generate(
      scope="rpc", name="relay", expiration_date=None
  )
  env.cr.commit()
  print(key)
  ```

Use **Sync Account** to mirror apps, numbers and caller IDs from the account
(never pushing back), and **Get Balance** to refresh the cached balance.
