# Known limitations

For everyone deciding whether to deploy, and for anyone who hits a limit. Before:
[Configuration](configuration.md). Next: [Troubleshooting](troubleshooting.md). The
numbers are below.

What the software does not do, and behaviour worth knowing before you depend on it. This
page describes the current version, 19.0.2.95.0 on the
[19.0](https://github.com/voicetel/voiceml-odoo-connect/tree/19.0) branch (20.0.2.96.0
on the [20.0](https://github.com/voicetel/voiceml-odoo-connect/tree/20.0) branch, for
Odoo 20).

## Status

The modules and the relay are covered by automated tests that run against mock
providers, under both provider profiles. Live provider verification is complete.

## The numbers

The limits and timers to plan around, each with a link to where it is described. The
prose below explains how the behaviour works.

| What                                              | Value                                                                                                                  | Where described                                                    |
| ------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------ |
| Queue capacity, and the wait                      | 1 to 5,000 callers; 5 to 600 seconds                                                                                   | [Out of scope by design](#out-of-scope-by-design)                  |
| Queue timeout check                               | Every minute, up to 100 entries per company: waiting and ringing callers first                                         | [Out of scope by design](#out-of-scope-by-design)                  |
| An app's document                                 | At most 64 KB                                                                                                          | [Apps](configuration.md#limits)                                    |
| Unfinished call statuses read from the provider   | 15 minutes after the call was logged, at most every 30 minutes, for a day; 50 calls per company and run                | [Call status](call-routing.md#call-status)                         |
| A webhook waiting for a row another request holds | At most 5 seconds                                                                                                      | [Inbound queues](browser-phone.md#inbound-queues)                  |
| Ring group members                                | At most ten                                                                                                            | [Out of scope by design](#out-of-scope-by-design)                  |
| Business hours in a number's schedule             | Seven open/close pairs (one per weekday), in one timezone                                                              | [Out of scope by design](#out-of-scope-by-design)                  |
| An extension of digits                            | At most 6 digits                                                                                                       | [Out of scope by design](#out-of-scope-by-design)                  |
| A SIP user name                                   | 1 to 32 letters, digits or `. _ ~ ! $ & ' ( ) * + = , -`, not starting with `+`                                        | [Credential lists](sip.md#credential-lists)                        |
| Scheduled SIP configuration load                  | Off by default; every hour or every day (checked hourly)                                                               | [SIP schedule](sip.md#how-it-stays-in-step-with-the-provider)      |
| Parking slots                                     | 0 to 20 per company, six by default                                                                                    | [Calls](#calls)                                                    |
| A parked call rings its parker back               | Three minutes                                                                                                          | [Calls](#calls)                                                    |
| A parking pick-up ticket                          | Two minutes                                                                                                            | [Calls](#calls)                                                    |
| Conference participants                           | Ten, including the host                                                                                                | [Calls](#calls)                                                    |
| A room whose host never joins                     | Closed after five minutes, by a check that runs every minute                                                           | [Calls](#calls)                                                    |
| A browser invitation to a conference              | Two minutes                                                                                                            | [Calls](#calls)                                                    |
| Calls in the panel                                | Two: the call on screen and one other                                                                                  | [Calls](#calls)                                                    |
| Hold on Twilio                                    | One call per user and company, 15 minutes                                                                              | [Calls](#calls)                                                    |
| Colleagues listed, and contacts found             | 15 colleagues; eight contacts                                                                                          | [The dial field](browser-phone.md#the-dial-field)                  |
| Favourites per browser                            | Up to 50 stored                                                                                                        | [Calls](#calls)                                                    |
| On a call presence window                         | Four hours since the call was logged                                                                                   | [Calls](#calls)                                                    |
| Do Not Disturb from the button, and by RPC        | One hour from the button; 1 to 1,440 minutes by RPC                                                                    | [Do Not Disturb](browser-phone.md#do-not-disturb)                  |
| The number card's history                         | Twelve calls and texts, six related models                                                                             | [Calls](#calls)                                                    |
| The Activities tab                                | 50 activities                                                                                                          | [Calls](#calls)                                                    |
| Conversations                                     | 30, of 50 texts each, from the latest 500 texts                                                                        | [SMS](#sms)                                                        |
| A text sent from the panel                        | 1,600 characters                                                                                                       | [SMS](#sms)                                                        |
| Pictures and files in a message                   | Ten files, 5 MB in total, either direction                                                                             | [SMS](#sms)                                                        |
| In-call message between two browsers              | At most 1,000 characters; longer ones not passed on                                                                    | [In-call messages](browser-phone.md#in-call-messages-and-pictures) |
| A call logged by hand                             | 0 to 600 minutes; note cut to 2,000 characters                                                                         | [Logging a call by hand](browser-phone.md#logging-a-call-by-hand)  |
| Recorded-call analysis                            | Seven days old at most; 25 MB; four attempts; 100,000-character transcript; 8,000-character summary; two calls per run | [Calls](#calls)                                                    |
| Recording and Listen size limit                   | 50 MiB (52,428,800 bytes) by default                                                                                   | [Recordings and prices](#recordings-and-prices)                    |
| An agent's turn                                   | 120 seconds                                                                                                            | [AI agents](#ai-agents)                                            |
| Agent tool calls and rounds                       | Four tool calls per reply; three tool rounds per turn                                                                  | [AI agents](#ai-agents)                                            |
| An agent's summary and delivery to Odoo           | 15 seconds for the summary, then 60 seconds to deliver                                                                 | [Relay](#relay)                                                    |
| The browser phone's access token                  | One hour                                                                                                               | [Registration](browser-phone.md#registration)                      |
| Webhook request body                              | At most 64 KiB (65,536 bytes); a larger body gets `413`                                                                | [Administration](#administration)                                  |
| Webhook form fields                               | First 100 fields; values cut to 1,600 characters (20,000 for `TranscriptionText`)                                      | [Administration](#administration)                                  |
| Relay queued caller events per session            | 64 waiting; further ones dropped and logged                                                                            | [Relay](#relay)                                                    |
| The relay's drain and Odoo client close on stop   | Up to 100 seconds to drain (transcripts best effort), then up to 5 seconds to close Odoo                               | [Operating it](relay.md#operating-it)                              |
| The relay's recommended container stop timeout    | 120 seconds                                                                                                            | [Operating it](relay.md#operating-it)                              |

## Out of scope by design

- **Calls from a desk phone on Twilio need a domain without an IP access list.**
  Domains, credentials, extensions, trunking and BYOC are loaded and changed in Odoo,
  and extensions are called, rung and route their own calls through Odoo, on both
  providers (see [SIP](sip.md)). With VoiceTel Odoo accepts a call from an extension
  that is registered. Twilio does not say which are, so Odoo accepts one only from a
  domain that admits calls by credentials alone, which it asks Twilio at each call:
  Twilio has then authenticated the caller as the extension it names. When Twilio cannot
  be asked, the call is refused. Odoo's calls do not go out over a BYOC trunk.
- **Desk-phone provisioning needs VoiceTel, and activation codes expire.** With
  VoiceTel, **Activation Code** on an extension makes a single-use code valid for 30
  days; the device configures itself with it, and Odoo keeps no code. With Twilio, enter
  the extension, the domain and the password in the phone. See [SIP](sip.md).
- **The provider is the source of truth for SIP.** A change made at the provider reaches
  Odoo only with **Load SIP Configuration**, **Sync Account** or the schedule, which
  loads at most every hour and is off at first. An extension of digits has at most six.
  Whether a device is registered is shown with VoiceTel only; Twilio does not say it.
  See [SIP](sip.md).
- **No feature codes.** The browser phone dials phone numbers, formatted to E.164 from
  the company's country, colleagues by name and extensions. A user is reached through a
  number routed to them, a menu option, a ring group, an agent's transfer, or a
  colleague's call or transfer from the browser phone; with VoiceTel their preferred
  extension rings too.
- **Inbound queues are bounded.** A queue holds 1 to 5,000 callers and waits 5 to 600
  seconds. Full queues, inactive queues and queues with no reachable agent take the
  optional fallback user or a goodbye. An agent picks up the caller they chose from the
  **Queues** tab, and the first agent to pick up gets the call; a pick-up needs a free
  screen and is not available in practice. A check runs every minute for a caller whose
  timeout was missed. Wait estimates are forecasts based on recent verified pickups, not
  guaranteed answer times, and agents can pick callers out of order. See
  [Inbound queues](browser-phone.md#inbound-queues). Call parking remains separate; see
  [Browser phone](browser-phone.md#call-parking).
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
  other Odoo app has a dedicated integration. The browser phone's number card only
  counts and opens a contact's records in six apps; see
  [Browser phone](browser-phone.md#related-records).

## Calls

- **Recording scope.** Agent calls (with **Record Calls**) and voicemail are always
  recorded; a call between a caller and a user is recorded only when the number has
  **Record User Calls** on. Such a call that the user transfers from the browser phone
  is recorded after the transfer too, as a separate **Recording After Transfer**. A
  recorded browser conference stores its room recording as **Conference Recording** on
  the host call, apart from any transfer recording. A user reached through a menu, a
  ring group or an agent transfer is not recorded by it, and neither is a call placed
  from the browser phone, to a number or to a colleague. The browser phone's own
  recording, under the company's **Record Browser Calls**, records calls placed or
  answered in the browser, internal calls included; see
  [Browser phone](browser-phone.md#recording).
- **Browser recording has no pause.** Stopping and starting again makes a new recording;
  a call keeps every one.
- **The tone is the only notice.** Odoo speaks no recording notice to the other party.
  The tone is not offered on Twilio, and a recording the `<Dial>` makes under **Always**
  has none.
- **Always, on a call answered in the browser,** starts recording when the panel reports
  the answer to Odoo, a moment after the provider's answer, and not at all while Odoo is
  unreachable from the panel.
- **A browser recording ends with the browser leg**: at hang-up, at a transfer, and on
  Twilio when the call goes to the hold queue, and when the call is parked. A call
  resumed from the hold queue or picked up from a parking slot is a new leg.
- **Browser recordings are not analysed** by recorded-call analysis, and **Listen** does
  not play them: their audio is available only as their attachment, once downloaded.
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
- **Browser calls are logged after the fact.** A call from the browser phone is logged
  when the provider reports the leg to the destination, on both providers; nothing is
  logged before. See [Browser phone](browser-phone.md).
- **Two calls at most in the panel.** The panel holds the call on screen and one other:
  a call waiting, or, with VoiceTel, a call held beside it. A third call is ignored by
  the panel and rings the user's phone, and their browser phone in another browser.
- **On Twilio, one call on hold per user** and company, and no switching between two
  live calls. The second line is the hold queue: the user may take or place another call
  meanwhile, but cannot hold it too, and resumes the held call once the line is free. A
  call left on hold for 15 minutes leaves the hold: a caller is offered the user's
  voicemail, a party the user called hears a goodbye.
- **Transfer targets.** A call is transferred to a number typed in the panel or to a
  colleague picked from a list, blind or after a consultation, and not to a ring group
  or a menu. The colleague list shows at most 15 names; a search by name narrows it.
- **Attended transfer.** The call on hold and the consultation must be in the same tab.
  On Twilio the hold queue holds one call, so **Consult** is not offered while a call is
  in it. The room the two parties are joined in ends when either hangs up, and is
  recorded only when the caller's number records its calls (**Record User Calls**). On
  Twilio, a caller the transfer moves out of the hold queue makes Twilio request the
  queue's action URL; Twilio documents the request, not what it does with the answer for
  a redirected call. A blind transfer of a held call does the same.
- **Conferencing is host-controlled.** A room holds at most ten participants. The host's
  departure ends it; a guest's does not. Participant controls and audio stay in the tab
  with the phone. A host who never confirms a join is cleaned up by a check that runs
  every minute once five minutes have passed, and an ignored browser invitation expires
  after two minutes. See [Conferencing](browser-phone.md#conferencing).
- **Call parking.** A company has at most 20 slots, six by default. Only the call on
  screen can be parked, and a call is picked up only while no call is on screen. A
  parked call waits three minutes, then rings the user who parked it as any call to
  them, and is not recorded while it waits. The first user to pick it up wins; another
  is refused for as long as that user's ticket may be used (two minutes). A slot whose
  party the provider never reports leaving is freed two minutes after the timeout.
- **The number card is bounded.** It shows the latest twelve calls and texts with a
  number that the user may read, and counts related records for six models (leads, sales
  orders, purchase orders, helpdesk tickets, tasks and repair orders) by their contact,
  with the user's own access rights. A number several contacts share names nobody, and
  only leads with the number are counted for it. The counts are read again when a dialog
  opened from the card closes, not when a record opened in the main view is saved. See
  [Browser phone](browser-phone.md#number-card).
- **A call logged by hand is a note** on the contact, or on a new contact named after
  the number when none has it; a number several contacts share is refused. It makes no
  call log entry, so it is not in the recent calls, the card's history or **VoiceML ›
  Calls**.
- **Call activities.** The **Activities** tab lists the user's own activities of a
  **Phonecall** type only, at most 50, and is not shown during a call. **Call** needs a
  phone number on the activity's record or its contact. A follow-up is a to-do for the
  next day, for the user. See [Browser phone](browser-phone.md#call-activities).
- **Calls from the user's phone are click-to-calls.** A user with a **VoiceML Phone**
  may have the panel place their calls to numbers from that phone, by callback. Such a
  call is not on the panel's screen, so hold, transfer, consult, park, recording and
  tones do not apply. Colleagues, and a second line beside a call on hold, are still
  called from the browser. The choice is kept per browser, and the panel learns of a
  **VoiceML Phone** set or cleared only when the phone signs in again. See
  [Browser phone](browser-phone.md#calls-from-your-phone).
- **Practice simulates the phone only.** It lasts for the page it was started in, runs
  in the tab with the phone, and while it is on, calls to the user do not ring that
  browser. Practice calls are never logged and reach nobody; a transfer and an attended
  transfer's join only say what would happen, and parking, recording and calls from the
  user's phone are off. The rest of the panel stays real: activities and calls logged by
  hand are saved, while a reply in a conversation is not sent. See
  [Browser phone](browser-phone.md#practice-mode).
- **The mini phone's own window needs Document Picture-in-Picture**, which
  Chromium-based browsers offer on an `https://` page; other browsers show the mini
  phone in a corner of the Odoo page. Keys pressed in that window send no tones (its
  keypad does), and the mini phone has mute, hold, tones and hang-up only: transfer,
  park, recording and messages are in the panel. Its window has been tested with a
  stand-in, not in a browser's own Picture-in-Picture window. See
  [Browser phone](browser-phone.md#mini-phone).
- **The browser needs outbound UDP with VoiceTel.** VoiceTel provides no TURN relay, so
  the audio goes straight to the platform's media servers, and a browser on a network
  that blocks outbound UDP has no audio. With Twilio, Twilio's SDK uses Twilio's own
  endpoints.
- **The browser rings only in an open tab.** A user is rung in the browser only while an
  Odoo tab is open, the microphone is allowed and the phone shows **Ready**.
- **One tab of a browser holds the phone.** It alone rings and has the audio; the user's
  other tabs of that browser show its call, and answer, reject, mute, hold, switch lines
  and hang up there, and resume or end a call in the hold queue. The keypad's tones,
  transfer, consult, park, recording, the mini phone and the panel's tabs are in the tab
  with the phone, and **Use this tab** moves the phone between calls only. Closing the
  tab with the phone ends its call; another tab then takes the phone. In another tab,
  the **Call** button dials through the tab with the phone only while it is ready, on no
  call, not in practice and placing calls from the browser; otherwise it places its
  callback. A browser without BroadcastChannel or Web Locks (offered on an `https://`
  page) registers the phone in every tab. Several tabs have been tested as two panels in
  one page with a stand-in for Web Locks, not in real browser tabs. See
  [Browser phone](browser-phone.md#several-tabs).
- **Desktop alerts need the browser's permission** and appear only for a call that
  starts ringing while the Odoo page is hidden. They name nobody.
- **The panel's favourites and preferences are per browser.** Favourites (up to 50), the
  muted ringer, desktop alerts and the chosen microphone, speaker and ringtone devices
  are kept in the browser's local storage, not in Odoo: another browser, or a cleared
  storage, starts without them.
- **Speaker and ringtone choice depends on the browser.** The panel offers them only
  where the browser can choose an audio output; elsewhere calls and the ringtone play on
  the browser's default output, and only the microphone can be chosen. The devices are
  named only once the page may use the microphone.
- **The microphone test does not test the network.** It shows the microphone's level,
  measured in the browser, and the speaker test plays a tone in the browser. Neither
  sends audio to the provider, so neither shows whether a call's audio gets through.
- **On a call is best effort.** A colleague's **On a call** status is read from the call
  log: a call in progress of theirs logged within the last four hours. A call whose last
  event went missing counts until then.
- **The panel's Do Not Disturb lasts an hour.** Another end is set in the **Do Not
  Disturb Until** field of the user's preferences. While it is in force nothing rings
  the user: calls to them go to their voicemail, and ring groups, transfers, agent
  handoffs and colleagues' calls pass them by.
- **Internal calls are recorded only by the browser phone's policy.** A call from the
  browser phone to a colleague is logged, with its status and duration, and has no
  contact. **Record User Calls** does not record it; **Record Browser Calls** does.
- **Internal calls need the TwiML App's status callback.** After the upgrade to
  19.0.2.2.0, press **Route Browser Calls to Odoo** again; until then an internal call
  may keep a status short of its final one.
- **Video calls are between colleagues, with VoiceTel only.** They need the company's
  **Video Calls Between Colleagues** switch. The two browsers exchange picture and sound
  directly, so a video call is not recorded, and a company whose **Record Browser
  Calls** is **Always** is not offered video calls. Video is chosen when the call
  starts; there is no screen sharing, and no choice of camera in the panel: the
  browser's own setting decides. VoiceTel's VoiceML service must act on `BypassMedia`.
- **Older calls are not marked Missed.** A call logged before the **Missed** field
  existed, that nobody answered, whose caller left no voicemail and whose leg completed,
  shows as Answered in the panel's recent calls.
- **Click-to-call dials any valid number.** Restrict destinations at the provider.
- **Spoken prompts in seven languages.** The built-in prompts are translated into
  Spanish, French, German, Portuguese (Brazil), Italian and Dutch only; a company
  speaking another language hears them in English, read by the account's default voice.
  On VoiceTel's default speech engine, the Italian, Dutch and Portuguese prompts are
  read by an English voice. See [Spoken language](configuration.md#spoken-language).
- **Contact matching** uses the oldest contact of the company, or without a company,
  whose phone number equals the other party's number, except for a call placed from a
  contact's form or activity, which is that contact's.
- **Calls can create contacts.** With **Create a Record From Calls** on, or when a user
  presses **Create Record**, an unknown other party becomes a contact named after the
  number. Without either, a voice call never creates a contact.
- **Declined screening** is recognised by the `DialBridged` parameter of the dial
  result.

## Recordings and prices

- **A failed download is retried on the next four runs**, then given up. A call's
  recording, its voicemail, its recording after a transfer and each browser recording
  are counted separately. The call then offers **Listen**, which works only while the
  provider keeps the file.
- **The size limit is checked after downloading**, so a very large file is fetched
  before it is discarded. It defaults to 50 MiB (52,428,800 bytes), set by the
  `voiceml_connector.max_recording_bytes` system parameter (see
  [System parameters](configuration.md#13-system-parameters)). **Listen** has the same
  limit and the same order: the file is fetched whole, then refused with `413` if it is
  too large.
- **Listen does not stream.** Odoo holds the whole file in memory before it sends it.
- **Prices are polled at most 12 times** per call, and a call that ended more than seven
  days ago without a price is given up.
- **No retention policy.** Recordings, transcripts and summaries are kept until deleted.

## SMS

- **A text from the panel has at most 1,600 characters.** A longer text is refused. This
  cap applies to texts sent from the browser panel, not to Odoo's SMS composer: composer
  texts follow Odoo's SMS framework and go as one REST request per recipient (see
  [Sending](sms.md#sending)).
- **Outbound pictures are bounded and capability-checked.** A picture message (MMS)
  carries at most ten supported files totalling 5 MB and needs a sending number whose
  provider capabilities report MMS. Composer and panel MMS are queued so attachments and
  signed provider media URLs are committed before sending; text-only SMS keeps its usual
  immediate or queued flow. Sending pictures to a provider without MMS is refused
  without falling back to text-only.
- **One record per message** when a number has an Inbound SMS target: until someone
  replies by SMS from the created record, each further message from the same sender
  creates another record.
- **A created record is linked to the sender's contact only when the sender is already a
  contact** and the target model has a contact field. Otherwise the number is in the
  record's name only.
- **Unknown senders become contacts** when no other target applies; there is no spam
  filter.
- **Inbound media is bounded.** At most ten files totalling 5 MB are downloaded into
  attachments on the conversation's record. Images and passive document/audio/video
  formats are allowed; active content is not. Out-of-scope, unsupported or oversized
  items remain links. Attachments are kept until deleted, independently of the
  provider's retention.
- **The browser phone's conversations are bounded.** They are built from the latest 500
  texts the user may read in the current company: at most 30 conversations, each with
  its latest 50 texts. Texts from before 19.0.2.8.0 are in them only when the upgrade
  could name their number. A message sent to several numbers joins one of their
  conversations. See [Browser phone](browser-phone.md#messages).
- **A reply from the panel is posted with the user's rights** on the conversation's
  record, or on a new contact for a new number; a user who may not post there, or create
  the contact, is refused.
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
  greeting and is cut off when the provider reports a machine.
- **Each key press is a separate turn.** A caller entering a long number triggers one
  reply per digit.
- **At most four tool calls per reply and three tool rounds per turn.** Further tool
  calls in one reply are not run, and the model is told so.
- **A turn lasts at most 120 seconds**, tools and speech included. A slower turn ends
  the call with the apology.
- **The agent's last words.** When the agent ends or transfers the call straight after
  speaking, the provider may cut its last sentence short. The goodbye itself is spoken
  by Odoo afterwards.
- **Failed-session reporting** relies on the `SessionStatus` parameter of the
  `<Connect>` action.

## Relay

- **No path prefix.** The relay answers only `/ws/<company id>` and `/health`, and Odoo
  accepts only a Relay URL that leads straight to `/ws/<company id>`. Serve the relay at
  the root of its own host name.
- **No local spool.** If Odoo stays unreachable for about a minute and a quarter after a
  call (15 seconds for the summary, then 60 seconds to deliver it), that call's
  transcript is lost.
- **Summaries can be empty** when the language model endpoint rejects the `max_tokens`
  parameter. A call in which the caller never spoke has no summary.
- **At most 64 caller events wait** for their turn in one session; further ones are
  dropped and logged.
- **Signature verification still needs Odoo.** Verification has a separate rate-limited
  pool so it cannot reserve live call slots. Rate-limit `/ws/` at the proxy as well; see
  [Edge limits for WebSocket upgrades](relay.md#edge-limits-for-websocket-upgrades).
- **The fixed apology** spoken after a failure is English.

## Provider differences

`press_keys`, `switch_language`, `interruptible`, `speechTimeout` and the per-agent
speech providers are available under both profiles. On VoiceTel a speech provider needs
the account's credentials for it (and, for Google speech, the Cloud Text-to-Speech API
enabled in the account's Google project). Under the Twilio profile the tone when a
browser recording starts is not sent. The browser phone works the same on both providers
except for hold and video: on Twilio hold is a hold queue, which is also the second line
during a call, with no switching and no **Hold and dial**, and video calls between
colleagues are VoiceTel only. A company using Twilio needs the optional
`voiceml_twilio_phone` add-on, which ships Twilio's SDK; without it that company has no
browser phone and **Call** places a click-to-call by callback. See
[Provider profiles](provider-profiles.md) and [Browser phone](browser-phone.md).

## Administration

- **The relay's API key is minted from an Odoo shell.** There is no button.
- **Apps are registered with the provider only by Sync**, and deleting an app leaves its
  Application on the account.
- **The browser phone's signing key is created at the provider.** Odoo creates the TwiML
  App if there is none, but not the signing key.
- **After the upgrade to 19.0.2.0.0, a company using VoiceTel has no browser phone**
  until a signing key and a TwiML App are entered, **Browser Phone** is switched on and
  **Route Browser Calls to Odoo** is pressed; until then users have click-to-call by
  callback.
- **One account per company**, and one company per account.
- **Webhook bodies and fields are bounded.** A body over 64 KiB (65,536 bytes) is
  refused with `413` before its signature is checked. After signature verification,
  handlers receive at most the first 100 fields whose names match
  `^[A-Za-z][A-Za-z0-9]{0,40}$`, with each value cut to 1,600 characters (20,000 for
  `TranscriptionText`).
