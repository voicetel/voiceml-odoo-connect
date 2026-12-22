All settings are per company, under **Settings › VoiceML**.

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

Use **Sync Account** to register the apps on the account, to mirror its numbers and
caller IDs and to load its SIP configuration, and **Get Balance** to refresh the cached
balance. **SIP Configuration** loads the SIP configuration by itself every hour or every
day; it is off at first.

## SIP

**VoiceML › Configuration › SIP** (VoiceML administrators) shows the account's SIP
domains, extensions, credential lists, IP access lists, trunking and BYOC, and changes
them at the provider when saved. **New Extension** gives a user a desk phone or
softphone line and shows its password once; Odoo does not keep it. On VoiceML an
extension can be called from the browser phone, a user's preferred extension rings with
their phone and browser, and **Route Calls to Odoo** on a domain routes a desk phone's
own calls through Odoo. See `docs/sip.md`.

## Queues

**VoiceML › Configuration › Queues**: a company queue with agents, capacity (1 to 5000
callers), wait timeout (5 to 600 seconds) and a fallback user. A number routed to it
puts callers in it; agents pick them up from the browser phone's **Queues** tab.

## Numbers

Each number routes to one destination — a user, a ring group (at most ten members), a
queue, a spoken menu, an app or an AI agent — and can **Record User Calls**, apply **Business
Hours** to calls for its user, **Create a Record From Calls**, and answer inbound SMS
into a configured record.

## Browser phone

Under **Settings › VoiceML › Browser Phone** (system administrators, both providers):

- **Browser Phone**: on or off.
- **Signing Key SID** and **Signing Key Secret**: a signing key (API key) of the
  company's account, used only to sign the users' short-lived access tokens. The secret
  is readable by system administrators only.
- **TwiML App SID** and **Route Browser Calls to Odoo**: the button points the app's
  Voice URL at this Odoo's `/voiceml/webhook/phone/app` and its status callback at
  `/voiceml/webhook/call-status`, and creates the app when the field is empty. Press it
  again after upgrading to 19.0.2.2.0, so that calls between colleagues get their final
  status.
- On a Twilio company, install `voiceml_twilio_phone` as well.
- **Recording**: **Record Browser Calls** is **Off** (the default), **User's Choice**
  (a Record button on the call) or **Always** (every browser call, from the answer, not
  stoppable). **Tone When Recording Starts** plays a short tone to both parties where
  the provider can (VoiceML; not Twilio). Check the law where you and your callers are
  before you record.
- **Call Parking**: the number of parking slots of the company, 6 by default, at most
  20; 0 turns parking off. A parked call nobody picks up within three minutes rings the
  user who parked it.
- **Video Calls Between Colleagues**: a video call button beside a colleague, on VoiceML
  only. A video call is not recorded, and a company that records every browser call
  (**Always**) is not offered it.

**Ring Browser Phone** on a user (VoiceML administrators who may edit users, per
company) makes calls to
that user ring their browser too. **Do Not Disturb Until** on a user (or in their own
preferences) stops anything ringing them until that time. See `docs/browser-phone.md`.
