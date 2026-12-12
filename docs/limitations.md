# Known limitations

What the software does not do, and behaviour worth knowing before you depend on it. This
page describes the current version, 19.0.1.0.0.

## Status

The module and the relay are covered by automated tests that run against mock providers.
Verification against live VoiceML and Twilio accounts is in progress; items marked
**unverified live** depend on provider behaviour that the published documentation does
not settle.

## Out of scope by design

- **SIP is for the browser phone.** SIP domains, credential lists and credentials are
  synced from VoiceML and map one credential to one user (their extension). Desk-phone
  provisioning beyond the browser phone is not managed here.
- **No hold, attended transfer or conferencing.** The browser phone offers mute, DTMF
  and blind transfer; a user's own phone does the rest.
- **No queues or call parking.** A call flow is a ring group, a spoken menu, an app, or
  an AI agent.
- **Business hours are weekly only.** A number's schedule is seven open/close pairs in
  one timezone; there are no special days or holidays, and the check applies only to
  calls routed to a user. The agent's calling window is separate.
- **No WhatsApp, RCS or fax.**
- **One language model per company**, not per agent.
- **Call linking is per-number.** A call can create or link one record of the number's
  target model (any chatter model), via the **Create a Record From Calls** switch or the
  **Create Record** button. There are no per-model rules like the competitor's CRM and
  helpdesk bridges.

## Calls

- **Recording scope.** Agent calls (with **Record Calls**) and voicemail are always
  recorded; a call between a caller and a user is recorded only when the number has
  **Record User Calls** on.
- **Ordinary calls are not transcribed.** Transcription is a provider capability: the
  same `<Record transcribe>` + `transcribeCallback` mechanism that transcribes voicemail
  (or the live `<Start><Transcription>` API) could transcribe a recorded caller-to-user
  call. The connector records those calls but does not yet ask for, or store, their
  transcript. There is no summary of ordinary calls either — the relay only summarises
  AI-agent calls.
- **Click-to-call logs the user's leg.** The status and duration describe the call to
  the user's phone, not whether the destination answered. The call stays Queued until it
  ends.
- **Click-to-call dials any valid number.** Restrict destinations at the provider.
- **Spoken prompts are English.** The fixed prompts ("Please leave a message after the
  tone.", the screening prompt, the goodbye) are not translated at call time and carry
  no language attribute.
- **Contact matching** uses the oldest contact of the company, or without a company,
  whose phone number equals the other party's number.
- **Declined screening** is recognised by the `DialBridged` parameter of the dial
  result. _Unverified live._

## Recordings and prices

- **A failed download is retried on the next four hourly runs**, then given up. The call
  then offers **Listen**, which works only while the provider keeps the file.
- **The size limit is checked after downloading**, so a very large file is fetched
  before it is discarded.
- **No retention policy.** Recordings, transcripts and summaries are kept until deleted.

## SMS

- **Text only** when sending.
- **One record per message** when a number has an Inbound SMS target: until someone
  replies by SMS from the created record, each further message from the same sender
  creates another record.
- **A created record is linked to the sender's contact only when the sender is already a
  contact** and the target model has a contact field. Otherwise the number is in the
  record's name only.
- **Unknown senders become contacts** when no other target applies; there is no spam
  filter.
- **Media is kept as links**, which expire when the provider deletes the media.

## AI agents

- **The caller's contact is matched by caller ID**, which can be forged. The
  `update_contact` tool changes a contact's name and email on that basis. It refuses a
  contact that has an Odoo login, so a forged number cannot redirect a password reset.
- **Unknown callers.** A caller who matches no contact cannot be given notes, callbacks
  or contact updates. A record created for them has no contact; their number is added to
  its description. Voice calls never create a contact.
- **The AI disclosure check is a word check.** The greeting must contain "AI", "A.I.",
  "IA", "KI", or a word starting with "artifici", "automat", "virtu" or "robot". It
  cannot tell whether the sentence really discloses an AI.
- **Consent fields are a record.** Changes to them are logged in the contact's chatter;
  the module does not judge whether a consent is sufficient.
- **The calling window uses the contact's timezone only when one is set.**
- **Recording is not announced** to the caller.
- **Answering machine detection** runs in the background, so the agent starts its
  greeting and is cut off when the provider reports a machine. _Unverified live._
- **Each key press is a separate turn.** A caller entering a long number triggers one
  reply per digit.
- **The agent's last words.** When the agent ends or transfers the call straight after
  speaking, the provider may cut its last sentence short. The goodbye itself is spoken
  by Odoo afterwards. _Unverified live._
- **Failed-session reporting** relies on the `SessionStatus` parameter of the
  `<Connect>` action.

## Relay

- **No local spool.** If Odoo stays unreachable for about a minute and a half after a
  call, that call's transcript is lost.
- **Summaries can be empty** when the language model endpoint rejects the `max_tokens`
  parameter.
- **The session cap is approximate** under a burst of simultaneous handshakes.
- **A handshake with a well-formed but wrong signature costs one request to Odoo.**
  Rate-limit `/ws/` at the proxy.
- **The fixed apology** spoken after a language model failure is English.

## Provider differences

Under the VoiceML profile, `press_keys`, `switch_language`, per-agent speech providers,
`interruptible` and `speechTimeout` are not available. See
[Provider profiles](provider-profiles.md).

## Administration

- **The relay's API key is minted from an Odoo shell.** There is no button.
- **Apps are registered with the provider only by Sync**, and deleting an app leaves its
  Application on the account.
- **One account per company**, and one company per account.
