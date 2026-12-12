All settings are per company, under *Settings › VoiceML*.

- **Voice Provider**: `VoiceML` or `Twilio`. This switches the API host and the
  provider-specific flags (which `<ConversationRelay>` attributes are per-call, which
  tools are available) in one place.
- **API Host** (derived), **Account SID**, **API Key**: the account the module talks
  to. The API key is write-only for administrators.
- **Relay URL**: the public `wss://` base URL of the `voiceml_relay` service.
- **LLM Base URL / Model / API Key**: an OpenAI-compatible endpoint the relay streams
  the agent's replies from.
- **Send SMS via VoiceML** and a **Default SMS Number**.
- **Transcribe Voicemail**: ask the provider to transcribe voicemail (US English).

Two things must be true before any webhook or relay handshake is accepted:

- `web.base.url` must be an `https://` URL the provider can reach (callbacks are signed
  against it).
- The relay's `RELAY_ODOO_API_KEY` must be an rpc bearer key minted for the relay user.
  There is no settings button yet; run this in an Odoo shell:

  ```python
  relay = env.ref("voiceml_connector.user_voiceml_relay")
  key = env(user=relay.id, su=True)["res.users.apikeys"]._generate(
      scope="rpc", name="relay", expiration_date=None
  )
  env.cr.commit()
  print(key)
  ```

Use **Sync Account** to mirror apps, numbers, caller IDs, SIP domains, credential lists
and credentials from the account (never pushing back), and **Get Balance** to refresh the
cached balance.

## Numbers

Each number routes to one destination — a user, a ring group, a spoken menu, an app or
an AI agent — and can **Record User Calls**, apply **Business Hours**, **Create a Record
From Calls**, and answer inbound SMS into a configured record.

## SIP and the browser phone

- **SIP Domains** and **Credential Lists** are synced from VoiceML. **Extensions** are
  credentials: map one to a **User** and a **Domain**, then **Rotate Password** so the
  browser phone can register.
- A domain's **Route Calls** action points its SIP calls at Odoo, which rings the mapped
  user's extension.
