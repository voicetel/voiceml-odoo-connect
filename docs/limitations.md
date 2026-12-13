# Known limitations

What the software does not do, and behaviour worth knowing before you depend on it. This
page describes the current version, 19.0.1.2.0.

## Status

The modules and the relay are covered by automated tests that run against mock
providers. Verification against live VoiceML and Twilio accounts is in progress; items
marked **unverified live** depend on provider behaviour that the published documentation
does not settle.

## Out of scope by design

- **SIP is for the browser phone.** SIP domains, credential lists and credentials are
  synced from VoiceML and map one credential to one user (their extension). They cannot
  be created in Odoo. Desk-phone provisioning beyond the browser phone is not managed
  here.
- **No attended transfer or conferencing.** The browser phone offers mute, hold and
  resume, DTMF and blind transfer; a user's own phone does the rest.
- **No queues or call parking.** A call flow is a ring group, a spoken menu, an app, or
  an AI agent.
- **A ring group has at most ten members**, the number of simultaneous `<Number>` nouns
  the provider documents for one `<Dial>`.
- **Holidays do not recur.** A number's schedule is seven open/close pairs in one
  timezone and a list of holidays, each one date. A holiday is not repeated on the same
  date every year, and there are no schedules for parts of several days. The check
  applies only to calls routed to the number's user. It does not apply to ring groups,
  menus, apps, agents or agent transfers. The agent's calling window is separate.
- **No WhatsApp, RCS or fax.**
- **One language model per company**, not per agent. Recorded-call analysis uses the
  same base URL and model.
- **Call linking is per number.** A call can create or link one record of the number's
  target model (any chatter model), via the **Create a Record From Calls** switch or the
  **Create Record** button. There are no per-model rules. The optional
  [VoiceML CRM](../voiceml_crm/README.md) add-on adds lead and opportunity linking; no
  other Odoo app has a dedicated integration.

## Calls

- **Recording scope.** Agent calls (with **Record Calls**) and voicemail are always
  recorded; a call between a caller and a user is recorded only when the number has
  **Record User Calls** on. A user reached through a menu, a ring group or an agent
  transfer is not recorded.
- **Recorded-call analysis is narrow.** Only stored recordings of ordinary calls are
  transcribed and summarised, and only for calls created in the last seven days.
  AI-agent calls are excluded. A recording over 25 MB is not sent. An analysis is
  attempted four times, then marked failed. The transcript is cut at 100,000 characters
  and the summary at 8,000. Two calls are handled per run. There is no live
  transcription.
- **Recorded-call analysis sends audio out.** The recording and its transcript go to the
  configured model API. See [Security model](security.md#recorded-call-analysis).
- **Click-to-call logs the user's leg.** For a callback, the status and duration
  describe the call to the user's phone, not whether the destination answered. The call
  stays Queued until it ends.
- **Browser calls are logged late and not always.** A call from the SIP browser phone is
  logged only on the VoiceML provider, only for a `+`E.164 destination, and only after
  the provider confirms it. Calls to extensions are not logged. A call the provider
  never reports is dropped after two days. A user can have 20 calls waiting. On Twilio,
  the optional `voiceml_twilio_phone` add-on logs a call from the browser when Twilio
  reports the leg to the destination; see
  [Twilio browser phone](twilio-browser-phone.md).
- **A number routed to a user never rings the SIP browser phone.** It rings the user's
  VoiceML Phone. Only SIP calls to the extension ring the browser phone, so a user with
  an extension but no VoiceML Phone sends callers of their number to voicemail. On a
  Twilio company the optional `voiceml_twilio_inbound` add-on makes a number routed to a
  user ring the browser too, for a user an administrator opted in.
- **Click-to-call dials any valid number.** Restrict destinations at the provider.
- **Spoken prompts are English.** The fixed prompts ("Please leave a message after the
  tone.", the screening prompt, the goodbye, "Press N for …" in a menu) are not
  translated at call time and carry no language attribute.
- **Contact matching** uses the oldest contact of the company, or without a company,
  whose phone number equals the other party's number.
- **Calls can create contacts.** With **Create a Record From Calls** on, or when a user
  presses **Create Record**, an unknown other party becomes a contact named after the
  number. Without either, a voice call never creates a contact.
- **Declined screening** is recognised by the `DialBridged` parameter of the dial
  result. _Unverified live._

## Recordings and prices

- **A failed download is retried on the next four runs**, then given up. A call's
  recording and its voicemail are counted separately. The call then offers **Listen**,
  which works only while the provider keeps the file.
- **The size limit is checked after downloading**, so a very large file is fetched
  before it is discarded. **Listen** has the same limit and the same order: the file is
  fetched whole, then refused with `413` if it is too large.
- **Listen does not stream.** Odoo holds the whole file in memory before it sends it.
- **Prices are polled at most 12 times** per call, and a call that ended more than seven
  days ago without a price is given up.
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
- **Media is kept as links**, at most ten per message, which expire when the provider
  deletes the media.
- **Missed receipts are asked for, for two days.** A receipt that arrived before the
  send was saved is recovered by a job, for messages up to two days old, each asked for
  at most once an hour.

## AI agents

- **The caller's contact is matched by caller ID**, which can be forged. The
  `update_contact` tool changes a contact's name and email on that basis. It refuses a
  contact that has an Odoo login, so a forged number cannot redirect a password reset,
  and it refuses the contact of one of your own companies.
- **Unknown callers.** A caller who matches no contact cannot be given notes, callbacks
  or contact updates. A record the agent creates for them has no contact; their number
  is added to its description. The agent's tools never create a contact.
- **The AI disclosure check is a word check.** The greeting must contain "AI", "A.I.",
  "IA", "KI", or a word starting with "artifici", "automat", "virtu" or "robot". It
  cannot tell whether the sentence really discloses an AI.
- **Consent fields are a record.** Changes to them are logged in the contact's chatter;
  the module does not judge whether a consent is sufficient.
- **The calling window uses the agent's Calling Timezone.** The contact's own timezone
  is used only when **Use the Contact's Timezone** is on and the contact has one. Odoo
  fills a new contact's timezone with that of the user who created it, so leave the
  option off unless the timezones are maintained.
- **Recording is not announced** to the caller.
- **Answering machine detection** runs in the background, so the agent starts its
  greeting and is cut off when the provider reports a machine. _Unverified live._
- **Each key press is a separate turn.** A caller entering a long number triggers one
  reply per digit.
- **At most four tool calls per reply and three tool rounds per turn.** Further tool
  calls in one reply are not run, and the model is told so.
- **A turn lasts at most 120 seconds**, tools and speech included. A slower turn ends
  the call with the apology.
- **The agent's last words.** When the agent ends or transfers the call straight after
  speaking, the provider may cut its last sentence short. The goodbye itself is spoken
  by Odoo afterwards. _Unverified live._
- **Failed-session reporting** relies on the `SessionStatus` parameter of the
  `<Connect>` action.

## Relay

- **No path prefix.** The relay answers only `/ws/<company id>` and `/health`, and Odoo
  accepts only a Relay URL that leads straight to `/ws/<company id>`. Serve the relay at
  the root of its own host name.
- **No local spool.** If Odoo stays unreachable for about a minute and a half after a
  call, that call's transcript is lost.
- **Summaries can be empty** when the language model endpoint rejects the `max_tokens`
  parameter. A call in which the caller never spoke has no summary.
- **At most 64 caller events wait** for their turn in one session; further ones are
  dropped and logged.
- **A handshake with a well-formed but wrong signature costs one request to Odoo**, and
  holds a session slot while Odoo is asked. Rate-limit `/ws/` at the proxy.
- **The fixed apology** spoken after a failure is English.

## Provider differences

Under the VoiceML profile, `press_keys`, `switch_language`, per-agent speech providers,
`interruptible` and `speechTimeout` are not available. The SIP browser phone does not
register on Twilio: a Twilio company needs the two optional add-ons for a browser phone,
and a Twilio browser call offers neither hold nor blind transfer. See
[Provider profiles](provider-profiles.md) and
[Twilio browser phone](twilio-browser-phone.md).

## Administration

- **The relay's API key is minted from an Odoo shell.** There is no button.
- **Apps are registered with the provider only by Sync**, and deleting an app leaves its
  Application on the account.
- **SIP records come from Sync only.** A domain or an extension is created at the
  provider, then synced. Odoo stores an extension's password only after **Rotate
  Password**, so an extension whose password was set at the provider cannot be used by
  the browser phone until it is rotated.
- **One account per company**, and one company per account.
