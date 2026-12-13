All settings are per company, under *Settings › VoiceML*.

- **Voice Provider**: `VoiceML` or `Twilio`. This switches the API host and the
  provider-specific flags (which `<ConversationRelay>` attributes are per-call, which
  tools are available) in one place.
- **API Host** (derived), **Account SID**, **API Key**: the account the module talks
  to. The API key is readable and writable by system administrators only.
- **Fetch Call Prices**: read the price of finished calls every five minutes.
- **Relay URL**: the public `wss://` base URL of the `voiceml_relay` service, without a
  path.
- **LLM Base URL / Model / API Key**: an OpenAI-compatible endpoint the relay streams
  the agent's replies from. The LLM API key is for system administrators only.
- **Send SMS via VoiceML** and a **Default SMS Number**.
- **Transcribe Voicemail**: ask the provider to transcribe voicemail (US English).
- **Transcribe and Summarize Recorded Calls** and a **Speech-to-Text Model**: send the
  stored recordings of ordinary calls to the model API behind the LLM Base URL, which
  must offer `/audio/transcriptions` and `/chat/completions`. The key is optional here.
  Recordings and transcripts leave Odoo for that API.

Only system administrators can change the provider, the API host, the LLM base URL and
the relay URL, because they decide where the keys are sent.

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

Use **Sync Account** to register the apps on the account and to mirror its numbers,
caller IDs, SIP domains, credential lists and credentials, and **Get Balance** to
refresh the cached balance. A SIP record with an invalid domain or username is skipped
and counted in the result; a failure of the SIP part is reported and leaves the SIP
records unchanged.

## Numbers

Each number routes to one destination — a user, a ring group (at most ten members), a
spoken menu, an app or an AI agent — and can **Record User Calls**, apply **Business
Hours** to calls for its user, **Create a Record From Calls**, and answer inbound SMS
into a configured record.

## SIP and the browser phone

- **SIP Domains**, **Credential Lists** and **Extensions** come from **Sync Account**
  only; they cannot be created by hand, and only VoiceML administrators can open them.
- An extension is a credential: map one to an **Extension User** and a **Domain**, then
  press **Rotate Password** so the browser phone can register. Giving the extension to
  another user clears the stored password until it is rotated again.
- A domain's **Route Calls** action points its SIP calls at Odoo, which rings the mapped
  user's extension. Renaming a domain does not change its routing.
- **Rotate Password** and **Route Calls** need the VoiceML Administrator group.
