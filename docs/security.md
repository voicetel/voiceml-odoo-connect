# Security model

For whoever reviews the connector's security, and the administrator before going live.
Before: [Architecture](architecture.md). Next: [Known limitations](limitations.md) or
[Troubleshooting](troubleshooting.md).

## Trust boundaries

| Party          | Reaches                                                                                                                                                                          | Trusted for                                                                                                  | How it is authenticated                                                    |
| -------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------- |
| Provider       | `/voiceml/webhook/*`, the relay's `/ws/`                                                                                                                                         | That a request really concerns the account                                                                   | `X-Twilio-Signature` (HMAC-SHA1 with the API key)                          |
| Caller         | Nothing directly                                                                                                                                                                 | Nothing. Speech, key presses and SMS text are data.                                                          | Not authenticated; caller ID can be forged                                 |
| Language model | Nothing directly                                                                                                                                                                 | Nothing. Its output is validated before any effect.                                                          |                                                                            |
| Relay          | Five methods on `voiceml.call`                                                                                                                                                   | Running tools for calls that exist                                                                           | An API key of the relay technical user                                     |
| Browser phone  | The `voiceml_phone_*` methods and `voiceml_dial_number` on `res.users`, `voiceml_phone_extensions` on `voiceml.sip.credential`, the `action_browser_*` methods on `voiceml.call` | Nothing. Each call needs a single-use ticket from Odoo, and what is logged comes from the provider's events. | The Odoo session of its user; at the provider, an access token Odoo signed |
| Odoo users     | The Odoo interface                                                                                                                                                               | What their groups allow                                                                                      | Odoo sign-in                                                               |

## Groups

| Group                   | Implies        | Purpose                                                                            |
| ----------------------- | -------------- | ---------------------------------------------------------------------------------- |
| VoiceML / User          | Internal User  | Click-to-call, the browser phone, own calls, own preferences, outbound agent calls |
| VoiceML / Administrator | VoiceML / User | Configuration and every call                                                       |
| VoiceML Webhook         | nothing        | Held only by the webhook technical user                                            |
| VoiceML Relay           | nothing        | Held only by the relay technical user                                              |

Odoo's system administrators (**Role**: **Administrator** on the user form) are VoiceML
administrators.

Some actions need more than the group that can open the form:

| Action                                                                                                                                                          | Needs                                                                                                                                    |
| --------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------- |
| **Sync Account**, **Get Balance**                                                                                                                               | A system administrator who belongs to the company; the buttons are in **Settings › VoiceML**, which opens for system administrators only |
| **Route Browser Calls to Odoo**                                                                                                                                 | VoiceML / Administrator by the method's own check; the button is in **Settings › VoiceML**, which opens for system administrators only   |
| **Load SIP Configuration**                                                                                                                                      | VoiceML / Administrator                                                                                                                  |
| **Ring Browser Phone** on a user                                                                                                                                | VoiceML / Administrator, with the right to edit users (a system administrator, or Odoo's **Access Rights**)                              |
| Reading or writing the API key, the LLM API key or the browser phone settings (signing key, TwiML App)                                                          | Settings (system administrator)                                                                                                          |
| Changing the provider, the API host, the LLM base URL or model, the relay URL, or the transcription of recorded calls (the switch and the Speech-to-Text Model) | Settings (system administrator)                                                                                                          |

The company's settings are fields of the company. They are shown in **Settings ›
VoiceML**, to system administrators only; through Odoo's API, a user with **Access
Rights** can also write those that have no restriction of their own, such as the parking
slots or **Record Browser Calls**. The keys and the browser phone's settings are
restricted to system administrators, and so are the values of the last row, because they
decide where the API key, the language model key and call audio are sent: someone who
could point the API host or the LLM base URL at a server of their own would receive a
key they are not allowed to read. A change by anyone else is refused with "Only system
administrators can change the provider, the API host, the LLM base URL, the relay URL
and the transcription of recorded calls."

A user's **VoiceML Phone**, voicemail greeting, Do Not Disturb, screening, ring timeout
and outgoing caller ID are theirs and the VoiceML administrators': each user reads and
writes their own in their preferences, and colleagues cannot read them.

## Access rights

R = read, W = write, C = create, D = delete.

| Model                                                                                                                                                                                                                                                  | User | Administrator | Webhook | Relay | Settings |
| ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ---- | ------------- | ------- | ----- | -------- |
| `voiceml.number`                                                                                                                                                                                                                                       | R    | RWCD          | R       |       |          |
| `voiceml.holiday`                                                                                                                                                                                                                                      | R    | RWCD          | R       |       |          |
| `voiceml.app`                                                                                                                                                                                                                                          |      | RWCD          | R       |       |          |
| `voiceml.caller.id`                                                                                                                                                                                                                                    | R    | RWCD          | RW      |       |          |
| `voiceml.call`                                                                                                                                                                                                                                         | R    | RWCD          | RWC     |       |          |
| `voiceml.agent`                                                                                                                                                                                                                                        | R    | RWCD          | R       |       |          |
| `voiceml.agent.tool`                                                                                                                                                                                                                                   | R    | R             |         |       |          |
| `voiceml.menu`                                                                                                                                                                                                                                         | R    | RWCD          | R       |       |          |
| `voiceml.menu.option`                                                                                                                                                                                                                                  | R    | RWCD          | R       |       |          |
| `voiceml.phone.call`                                                                                                                                                                                                                                   |      |               |         |       | RWCD     |
| `voiceml.call.recording`                                                                                                                                                                                                                               | R    | RWCD          | RWC     |       |          |
| `voiceml.sms.read`                                                                                                                                                                                                                                     |      |               |         |       | RWCD     |
| `voiceml.phone.conference`, `voiceml.phone.conference.participant`                                                                                                                                                                                     |      |               |         |       | RWCD     |
| `voiceml.queue`                                                                                                                                                                                                                                        | R    | RWCD          |         |       |          |
| `voiceml.queue.call`                                                                                                                                                                                                                                   |      | RWCD          | RWC     |       |          |
| `voiceml.sip.credential.wizard`, `voiceml.sip.password`, `voiceml.sip.extension.wizard`, `voiceml.sip.activation.wizard`, `voiceml.sip.activation.code`                                                                                                |      | RWCD          |         |       |          |
| `voiceml.sip.credential.list`, `voiceml.sip.credential`, `voiceml.sip.ip.list`, `voiceml.sip.ip.address`, `voiceml.sip.ip.record`, `voiceml.sip.source.mapping`, `voiceml.connection.policy`, `voiceml.connection.policy.target`, `voiceml.byoc.trunk` |      | RWCD          |         |       |          |
| `voiceml.sip.domain`                                                                                                                                                                                                                                   |      | RWCD          |         |       |          |
| `voiceml.sip.sync`                                                                                                                                                                                                                                     |      | R             |         |       |          |
| `res.partner`                                                                                                                                                                                                                                          |      |               | R       |       |          |

The relay user has no access rights on any model. `voiceml.phone.call` holds the tickets
and legs of browser calls; only the Settings group can open it, and users reach their
own rows only through the browser phone's methods. `voiceml.sms.read` holds how far each
user has read each conversation of the browser phone's **Messages** tab; it is reached
the same way. The `res.partner` row is what this module grants; users keep whatever
access to contacts their other groups give them.

## Record rules

| Rule                                                                                                                                                                                                                    | Applies to              | Domain                                                                                                                |
| ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------- | --------------------------------------------------------------------------------------------------------------------- |
| Multi-company, on numbers, apps, caller IDs, agents, calls, menus, browser phone calls, conferences, inbound queues and their entries, SMS read marks, the SIP models (the sync report included) and browser recordings | Everyone                | `company_id in company_ids`                                                                                           |
| Multi-company, on menu options                                                                                                                                                                                          | Everyone                | `menu_id.company_id in company_ids`                                                                                   |
| Multi-company, on holidays                                                                                                                                                                                              | Everyone                | `number_id.company_id in company_ids`                                                                                 |
| Multi-company, on conference participants                                                                                                                                                                               | Everyone                | `conference_id.company_id in company_ids`                                                                             |
| Own calls                                                                                                                                                                                                               | VoiceML / User          | `user_id = user.id` or `handoff_target_id = user.id` or `peer_user_id = user.id` or `ring_user_ids` contains the user |
| All calls                                                                                                                                                                                                               | VoiceML / Administrator | everything                                                                                                            |
| Browser recordings of own calls                                                                                                                                                                                         | VoiceML / User          | the same four clauses, through the recording's call (`call_id.user_id = user.id` …)                                   |
| All browser recordings                                                                                                                                                                                                  | VoiceML / Administrator | everything                                                                                                            |

A user therefore sees the calls where they are the **User**, calls an agent or a
colleague on the browser phone transferred to them (**Transferred To**), internal calls
a colleague placed to them from the browser phone (**Colleague**), and calls that rang a
ring group they were a member of at the time. An internal call is thus seen by its two
users and by VoiceML administrators. Other calls answered by an agent are visible to
VoiceML administrators. A user sees the browser recordings of exactly the calls they
see.

Seeing a call includes its recordings, its voicemail and its transcript. That is
intended: the user who transferred a call can play the recording of its later part with
the colleague, and every member of a ring group can play and read a call that another
member answered.

The rules are loaded once and are not overwritten by a module update. Databases
installed before 19.0.1.1.0 get the ring-group clause of the own-calls rule from the
19.0.1.1.0 migration, which runs when the module is upgraded, and databases installed
before 19.0.2.2.0 its **Colleague** clause from the 19.0.2.2.0 migration.

## Technical users

| User                  | State                    | Holds           | Used for                                                          |
| --------------------- | ------------------------ | --------------- | ----------------------------------------------------------------- |
| `__voiceml_webhook__` | Inactive, cannot sign in | VoiceML Webhook | Every webhook runs as this user, limited to the request's company |
| `__voiceml_relay__`   | Active, no password      | VoiceML Relay   | The relay's API key belongs to this user                          |

Neither is an internal user. Both belong to every company; the module keeps that true
when it is installed and when a company is created.

## Secrets

| Secret                       | Stored                                                                     | Readable by            | Leaves Odoo                                                                                                                                               |
| ---------------------------- | -------------------------------------------------------------------------- | ---------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Provider API key             | `res.company.voiceml_api_key`                                              | System administrators  | Only as HTTP Basic authentication to the API host; also HMAC-signs one-hour public MMS media tokens and never leaves Odoo for that purpose                |
| Language model key           | `res.company.voiceml_llm_key`                                              | System administrators  | To the relay, in `voiceml_relay_start`, for a live session; and as a bearer header to the LLM base URL from the recorded-call analysis job                |
| Browser phone signing key    | `res.company.voiceml_signing_key_secret`                                   | System administrators  | Never: it signs the one-hour access tokens of the browser phone                                                                                           |
| Password of a SIP credential | Nowhere: made in Odoo and shown once to the administrator who asked for it | That administrator     | To the provider, when it is made                                                                                                                          |
| Relay's Odoo API key         | The relay's environment                                                    | Whoever runs the relay | Only as a bearer header to Odoo                                                                                                                           |
| Relay provider session id    | `voiceml.call.relay_provider_session`, from the provider                   | System administrators  | Never logged. With the Call SID it moves a held agent call to a new relay socket and returns its conversation checkpoint                                  |
| Relay URL secret             | `voiceml.call.relay_binding`, made by Odoo for each agent call             | System administrators  | In that call's `<ConversationRelay url>` (to the provider, then the relay), and back to Odoo in `voiceml_relay_start`, which refuses a session without it |

None of the company keys is copied when a company is duplicated, and none is logged.
Error messages shown to users never include credentials. The keys are stored as ordinary
database values, like other Odoo credentials; protect database dumps accordingly.

### The browser phone

The browser never receives the signing secret or a SIP password: it gets an access
token, and for each call a ticket.

- **The access token.** `res.users.voiceml_phone_registration()` gives an internal user
  with the VoiceML / User group a token for the current company, and nothing to anyone
  else. It is signed (HS256) with the company's signing key secret, lives one hour, and
  names the account, the signing key, the TwiML App and the user's client identity,
  `odoo_<first 16 hex digits of the SHA-256 of the database UUID>_<company id>_<user id>`.
  It allows receiving calls for that identity and placing calls through the TwiML App,
  nothing else. Because the identity names the database, two databases on one account
  never ring each other's users. The panel renews the token before it expires.
- **The call check's token** (`voiceml_phone_check()`) is for one test call: it lives
  five minutes, and its ticket is single-use, names no number and only ever answers
  Odoo's own message. Its identity is the user's with `_check` added: it cannot redeem
  the ticket of a real call, and the user's own token cannot redeem its ticket.
- **Call tickets.** Odoo authorises each call from the browser with a ticket of 32
  random characters, stored on `voiceml.phone.call`, used once and valid for two
  minutes. It names the user, the destination and the caller ID, which Odoo checks when
  it issues it. The TwiML App's request is answered from the ticket alone, and only when
  the ticket is fresh and unused and the request comes from `client:<identity>` of the
  ticket's user; the number the browser sent is ignored. Redemption locks the ticket's
  row before checking and consuming it, so two different browser legs cannot redeem the
  same ticket concurrently. Anything else is hung up, with a warning in the log.
- **Call control.** Hold in the hold queue (Twilio), resume, transfer (blind and
  attended) and ending a held call act only on the user's own calls in the current
  company. An attended transfer checks both calls it joins. A hold with the VoiceML RTC
  SDK is done in the call and reaches no Odoo method. An outbound call is known from its
  ticket. On an incoming call Odoo checks the browser leg with the provider the first
  time: it must be in the company's account, ring `client:<identity>` of this user, be
  in progress and have a parent call. Anything else is refused, with a warning in the
  log.
- **Colleagues: transfer and calls.** `res.users.voiceml_phone_colleagues()` answers
  only a VoiceML user, and gives for each colleague the name, the user id, a status
  (available, on a call, Do Not Disturb, no phone) and Odoo's presence, nothing else:
  active internal users of the current company with the VoiceML / User group, not the
  user. The list is not trusted: `action_browser_transfer` and `action_browser_call`
  check the colleague they are given again (an existing, active, internal user other
  than the caller, a member of the current company with the VoiceML / User group, with a
  VoiceML Phone or **Ring Browser Phone**, and no Do Not Disturb in force) and refuse
  anything else with "This colleague cannot take a call right now." before the provider
  is asked. A transferred call's colleague becomes its **Transferred To**, so they may
  read the call, and its voicemail notice goes to them. An internal call's colleague is
  its **Colleague**, with the same effect. The colleague's phone is shown the caller's
  validated caller ID, never a number the browser sent.
- **A colleague's browser identity.** `res.users.voiceml_phone_identify(identity)`
  answers only a VoiceML user, and names a user (name and id) only for an identity of
  the same database (the hash of its UUID) and the current company, of an active
  internal VoiceML user of that company. Anything else answers `False`.
- **Do Not Disturb.** `res.users.voiceml_phone_dnd(minutes)` answers only a VoiceML user
  and sets only their own **Do Not Disturb Until**, at most a day ahead. The field is
  one of the user's own preferences.
- **Call parking.** `voiceml.call.action_browser_park` answers only a VoiceML user, for
  their own live call, with the same checks as hold, and only for a slot of the current
  company. Any VoiceML user of the company may pick up any call parked there:
  `action_browser_pick_up` and `res.users.voiceml_phone_parked` answer only a VoiceML
  user, for the current company's slots, and the pick-up ticket is accepted only from
  `client:<identity>` of the user it was given to. The slot list gives, for each parked
  call, the other party's number, who parked it and since when, and the contact's name
  only to a user who may read that contact. The bus notice `voiceml_phone/parked` goes
  to the company's VoiceML users and carries no data. The slot's wait URL and action
  (`/voiceml/webhook/phone/park/<id>`, `/voiceml/webhook/phone/unparked/<id>`) are
  signed like every webhook and answer only the parked party's leg; a parked call nobody
  picks up rings the user who parked it, read from the row.
- **Inbound queues.** `voiceml.queue` administration is for VoiceML administrators;
  `voiceml.queue.call` is writable only by VoiceML administrators and the signed webhook
  user. `voiceml_phone_queues` and `action_browser_queue_pick_up` check the VoiceML
  group, current company and agent. Pickup claims the entry, then uses call-specific
  REST dequeue in a separate RPC to a signed agent-document URL; there is no pickup
  ticket. No entry row lock is held across provider HTTP. A member 404 is accepted as a
  retry only when the stored agent document proves an earlier dequeue; an unexplained
  404 remains an error and preserves any fallback. The answered webhook uses the normal
  incoming-client check to link a live entry and assign the call log even with recording
  off; terminal entries cannot be resurrected. The Dial action owns ringing results,
  including no-answer fallback. A configured fallback user keeps ordinary controls on
  the resulting browser leg without being linked as a queue agent. Wait, agent, leave
  and fallback routes are signed and match the caller's leg. Initial and fallback
  retries replay stored TwiML without new side effects. Queue notifications go only to
  agents.
- **Conferencing.** `voiceml.phone.conference` and
  `voiceml.phone.conference.participant` are for system administrators only. Start,
  state, invite, remove and leave check the VoiceML group, current company and host.
  Browser invitations check the invitee, company, active room and fresh single-use
  ticket; pending invitees receive only the room id and host name. Joined guests receive
  the authorised snapshot. The bus notice `voiceml_phone/conference` carries that
  snapshot to the host and joined guests, and to a pending invitee only the room id and
  host name. Ordinary call-control methods refuse a conference leg. Signed conference
  callbacks match the company, room name and known provider SID. A host leave ends the
  room; a guest leave closes only that guest's row. Expired invitations and terminal
  participants release capacity, and a cron ends a room whose host never confirms a join
  after five minutes.
- **Texts in the panel.** `res.users.voiceml_phone_threads`, `voiceml_phone_unread`,
  `voiceml_phone_thread` and `voiceml_phone_text` answer only a VoiceML user. They read
  the SMS chatter messages with the user's own rights, so a user sees only the texts on
  records they may read, of the current company or of none, and a contact's name only
  when they may read that contact. A text from the panel is posted with the user's own
  rights on the conversation's record, or on a contact they create, and sent as any SMS
  of the company; it is trimmed and limited to 1,600 characters, and the number is put
  in E.164 form by the server. The read marks are written with elevation, for the
  current user and company only. The bus notice `voiceml_phone/sms` goes to the
  company's internal VoiceML users and carries nothing: neither the number nor the text.
  Each panel then asks the server, which answers with what that user may read.
- **The number card.** `res.users.voiceml_phone_card` answers only a VoiceML user. It
  reads the contact, the calls, the texts and the related records with the user's own
  rights: a contact's name and email only when exactly one contact the user may read has
  the number, the calls and texts the user may read, and for each related model only
  when the user may read it, a count of the records they may read under its record
  rules. **Create** is offered only on a model the user may create, and the form then
  opened saves with the user's rights. The number is put in E.164 form by the server.
  `voiceml_phone_log_call` refuses anyone else, checks the direction, the result and the
  minutes, trims the note to 2,000 characters and posts it, escaped, as an internal
  note, with the user's own rights, on the one contact with the number or on a contact
  it creates with those rights.
- **Call activities.** `res.users.voiceml_phone_activities` answers only a VoiceML user,
  with their own activities of a **Phonecall** type; a record they may not read gives no
  number. `voiceml_phone_activity_reschedule` and `voiceml_phone_activity_done` refuse a
  user without the VoiceML User group ("Only VoiceML users have call activities."), and
  act only on an activity that is assigned to the current user and of a **Phonecall**
  type, and refuse any other id ("This is not one of your call activities."); they write
  with the user's own rights, through Odoo's own activity feedback, and a follow-up
  to-do is assigned to the user. The summary they may add is read from a call the user
  may read.
- **The transfer webhook.** The provider fetches the transferred party's instructions
  from `/voiceml/webhook/phone/transfer/<id>`, signed like every webhook. Odoo answers
  only when the request names the other party's leg of that browser call, and hangs up
  anything else. The destination is the `user` or `number` of the URL Odoo gave the
  provider, never a form field. The signature covers it, and so does Odoo's own mark
  `t`, an HMAC of the row and the target under the account's API key: no other document
  the call runs (an app's `<Redirect>`, for one) can name a target. A colleague must be
  an active internal user of the company; a number must be E.164.
- **Audio devices and tests.** The microphone test opens the microphone for three
  seconds, measures its level in the browser (Web Audio) and closes it; nothing is
  recorded, stored or sent. **Allow the microphone** opens it once, only for the browser
  to name its devices, and closes it at once. The chosen devices' ids are kept in the
  browser's local storage (`voiceml.phone.audio:<user id>`), never in Odoo; the panel
  hands them only to the SDK. A chosen microphone is opened only for calls. The speaker
  test plays a tone in the browser and sends nothing to the provider. When no call is in
  progress, **Reconnect** asks Odoo for a fresh access token through
  `voiceml_phone_registration()` and signs in again, and **Check calls** asks Odoo for a
  separate test-call token with `voiceml_phone_check()` (described above).
- **STUN address discovery (VoiceTel).** Both SDK bundles are served locally by Odoo as
  static files; loading the browser phone does not download an SDK from a CDN. With
  VoiceTel, the bundled VoiceML RTC SDK (0.10.6) sends STUN binding requests directly
  from the user's browser over UDP to Google (`stun.l.google.com`, UDP `19302`) and
  Cloudflare (`stun.cloudflare.com`, UDP `3478`) to discover the browser's public
  network address for NAT traversal. Those requests reveal the browser's IP address to
  Google and Cloudflare; they carry no call audio and do not pass through Odoo. Egress
  firewalls must allow `stun.l.google.com:19302/udp` and `stun.cloudflare.com:3478/udp`
  for browser calls with VoiceTel (see [Network](browser-phone.md#network)); with
  Twilio, Twilio's SDK and access token supply ICE configuration instead.
- **Recording.** Only a system administrator chooses the company's **Record Browser
  Calls**; the setting asks to check the law where you and your callers are before you
  record. `voiceml.call.action_browser_recording` and `action_browser_record` answer
  only a VoiceML user, for their own live call, with the same checks as hold and
  transfer. Under **Off** a recording is refused. A user stops only the recordings they
  started; a recording the company makes (**Always**, or the number's **Record User
  Calls**) cannot be stopped from the panel. The only notice to the other party is the
  optional tone, which is not sent on Twilio. The recording callback
  `/voiceml/webhook/phone/recording/<id>` is signed like every webhook and accepted only
  for a leg of that browser call.
- **The rows.** `voiceml.phone.call` is readable by system administrators only and has a
  multi-company rule. Unused tickets and the rows of finished calls are deleted a day
  after they were made, when a new ticket is issued; a row still live after two days is
  deleted too.
- **No SIP password remains.** The 19.0.2.0.0 upgrade drops the old tables of the SIP
  domains, credential lists and credentials, so the extension passwords the SIP browser
  phone stored are gone from the database. The credentials themselves stay on the
  provider account until they are deleted there. The SIP models of
  [SIP](sip.md#credential-lists) have the same names and store no password.
- **Desktop alerts** name nobody: "Incoming call" and "Open Odoo to answer." only.
- **Practice** sends nothing to the provider and asks Odoo for no token and no ticket:
  its device and calls exist in the page only. Odoo offers it to VoiceML users only.
- **The mini phone** asks Odoo for nothing. Its window is opened by the Odoo tab, holds
  copies of the page's style sheets and the mini phone only, and closes with the call.
- **Several tabs** share the call's state (its status, the caller's name or number, the
  duration, mute and hold, the other line and a call waiting) and the commands of the
  following tabs through a BroadcastChannel, which reaches the tabs of the same browser
  and Odoo address only. Nothing of it goes to Odoo or to the provider. Every Odoo tab
  of a VoiceML user fetches the registration, with a short-lived token, when it loads;
  only the tab with the phone signs a device in with it.

### Recorded-call analysis

With **Transcribe and Summarize Recorded Calls** on, Odoo sends data to the model API
behind the company's LLM base URL:

- the stored recording of each analysed call, as a WAV file, unless the provider already
  has a transcription of it;
- the transcript, for the summary;
- the LLM API key, as a bearer header, when one is set.

Only completed calls with a stored recording that were created in the last seven days
and were not answered by an AI agent are sent. Decide whether that API may receive call
audio before you switch the analysis on, and tell callers what the law requires. Because
the LLM base URL and the switch decide whether and where recordings go, only a system
administrator can change them (and the Speech-to-Text Model).

## Webhook authentication

- The signature is checked before any parameter is used. There is no switch to disable
  the check.
- The signing key is the API key of the company whose Account SID is in the request, so
  one company's provider account cannot forge requests for another.
- The signed URL is rebuilt from Odoo's configured base URL, not from request headers,
  so a forged `Host` header cannot help an attacker.
- A base URL that is not `https://` fails every check.
- Failures answer `403` with an empty body and reveal nothing about the cause.
- Signatures longer than 128 characters are refused without computing anything.

## Input handling

| Input                          | Treatment                                                                                                                                                                                      |
| ------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Form parameters                | At most 100, names by pattern, values cut at 1,600 characters (`TranscriptionText` at 20,000)                                                                                                  |
| SIDs, phone numbers, statuses  | Strict patterns and allow-lists; anything else is ignored                                                                                                                                      |
| `HandoffData`                  | Parsed as JSON and checked against a closed schema                                                                                                                                             |
| SMS body                       | Converted to escaped HTML; never interpreted as markup                                                                                                                                         |
| Media URLs                     | At most ten totalling 5 MB; fetched only from the configured provider host and exact current account/message/media path; same-resource redirects only; bounded streaming; passive formats only |
| Outbound MMS attachments       | At most ten supported passive files totalling 5 MB, readable by the sender in the same company; queued; provider fetches HMAC-signed one-hour URLs bound to the exact file                     |
| Numbers from the browser phone | Formatted and checked by the server; the number dialled is the ticket's, and a call is logged only when the provider reports it                                                                |
| Browser call ticket            | 32 random characters, single-use, two minutes. The TwiML App request is answered from the ticket and must come from the client identity of its user                                            |
| Model API answers              | A transcript or summary must be non-empty text; cut at 100,000 and 8,000 characters                                                                                                            |
| Markup templates               | Rendered in a `jinja2.sandbox.SandboxedEnvironment` with autoescaping, without `lipsum`, with `*` and `**` bounded; output cut at 64 KB                                                        |
| Python apps                    | Run through Odoo's `safe_eval` with its safe built-ins, `E` and `params`, and `response` for the result; written by system administrators only; document at most 64 KB                         |
| Method apps                    | The method name must match `voiceml_route_*`; it runs as the webhook user                                                                                                                      |
| Default values                 | Parsed with `ast.literal_eval`; only stored scalar fields of the target model, which whoever sets them may create and write; a record a default points at must be readable to them             |
| Tool arguments                 | JSON-Schema checked in the relay and again in Odoo                                                                                                                                             |
| TwiML output                   | Built with `xml.etree`; characters XML 1.0 cannot carry are removed                                                                                                                            |

### Message media and attachments

- Media is downloaded before any contact or target record is created. A temporary
  failure answers `503`, so a retry cannot commit an orphan contact or move the eventual
  message to a different conversation. Committed retries are deduplicated by Message
  SID.
- Only the configured API host and exact current account/message/media path are
  requested. Every redirect is checked against that same resource before it is followed;
  a different host or path is never requested and never receives the provider
  credentials.
- Downloads stop at the remaining part of the 5 MB message budget, including chunked
  bodies. Active content and non-identity content encodings are not stored.
- Attachments belong to the conversation's target record. The panel lists one only when
  both the attachment and its linked target record are readable by the current user, and
  serves it through Odoo's access-checked image/content routes, not the provider URL.
- Outbound MMS attachments are checked for read access as the sender, each target
  message's company, uploaded binary type, passive MIME allow-list, at most ten files
  and at most 5 MB total. Panel uploads arrive as bounded base64 payloads and go through
  the same checks; active types such as HTML and SVG are refused before storage. A
  queued SMS keeps its originating company, including when composed for another allowed
  company's record, and an MMS is never sent through the text-only SMS API that a
  company without **Send SMS via the Voice Provider** uses.
- Validated MMS files are copied into immutable snapshots bound to the SMS uuid, so
  later edits to the sender's upload do not change what the provider fetches. The queued
  SMS is sent only after the attachment rows commit. The provider gets one HMAC-SHA256
  URL per file, bound to the company, SMS uuid, exact snapshot and one-hour expiry; the
  public route rechecks the uuid link, passive MIME type and 5 MB limit, streams through
  Odoo's attachment stream with `nosniff`, and answers `404` for malformed, mismatched,
  altered or expired requests. Snapshots survive SMS record cleanup for the token
  lifetime.
- The provider number's MMS capability is checked before the create-message request; an
  incapable sender fails without falling back to text-only. Message copies on chatter
  records inherit the target record's access rules.
- SMS trackers store their company at creation. An early callback may bind the provider
  SID before the create response; once a notification is delivered (`sent`), later
  repeated or backwards error/status callbacks are ignored rather than downgrading it.

## The relay's surface in Odoo

The relay can call five methods and nothing else (verify, start, state, tool, finish):

1. Each method first checks that the caller holds the VoiceML Relay group.
2. The Call SID must match the SID pattern.
3. The call must be an agent call in one of the relay user's companies.
4. To start a session or run a tool, the call must not have ended or have an outcome. A
   tool must be in the fixed list, enabled on the call's agent and allowed by the
   provider profile, and its arguments must match its schema.
5. Each tool handler is bound to that one call: it acts on the call's contact, the
   agent's record target and the agent's handoff targets only.

Because the relay user has no access rights, the tool handlers run with elevated rights
after those checks. What limits them is the handler code, not the user's permissions.
Treat the relay's API key as a sensitive credential: it can run the enabled tools for
any agent call it knows the SID of.

## Where rights are elevated

Elevation is used only where a technical user must touch something it cannot read or
write, and each place is narrow:

| Where                                                                                                                                                                             | Why                                                                                                                                                                                                                                                                                                                                                   |
| --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Finding the company and its key; reading the provider settings to build a REST client                                                                                             | The request has no user yet; ordinary users cannot read the keys                                                                                                                                                                                                                                                                                      |
| Keeping the technical users in every company                                                                                                                                      | Companies and users are administrator records                                                                                                                                                                                                                                                                                                         |
| Reading the routed user's phone, screening flag and greeting, a ring group's members and a menu option's user                                                                     | The webhook user cannot read users                                                                                                                                                                                                                                                                                                                    |
| Reading an agent's handoff targets, the company's relay URL and its voicemail transcription switch                                                                                | The webhook user cannot read users or companies                                                                                                                                                                                                                                                                                                       |
| Storing a ring group's members on the call                                                                                                                                        | The webhook user cannot read users                                                                                                                                                                                                                                                                                                                    |
| Logging the call's note on a contact; notifying users of a missed call or a voicemail                                                                                             | The webhook user cannot write contacts or send notifications                                                                                                                                                                                                                                                                                          |
| Creating a contact and a target record for a call (**Create a Record From Calls**), and linking them                                                                              | The webhook user cannot write business records. From the **Create Record** button the record is created with the user's own rights; only the contact and the link are written with elevation.                                                                                                                                                         |
| Reading the linked record's model name                                                                                                                                            | Users cannot read `ir.model`                                                                                                                                                                                                                                                                                                                          |
| Triggering the download and analysis jobs                                                                                                                                         | Scheduled jobs are administrator records                                                                                                                                                                                                                                                                                                              |
| Inbound SMS: finding the target, creating a contact, posting                                                                                                                      | The webhook user cannot write business records                                                                                                                                                                                                                                                                                                        |
| SMS status and receipt reconciliation: updating the tracker, marking the SMS for deletion                                                                                         | Trackers are administrator-only technical records                                                                                                                                                                                                                                                                                                     |
| Sending SMS: reading the chosen sender and the default number                                                                                                                     | The sending user may not read the SMS rows or the company settings                                                                                                                                                                                                                                                                                    |
| Showing **Send From** only when the company has **Send SMS via the Voice Provider** on                                                                                            | Users cannot read that company setting                                                                                                                                                                                                                                                                                                                |
| Click-to-call and outbound agent calls: writing the call row                                                                                                                      | Users have read-only access to calls                                                                                                                                                                                                                                                                                                                  |
| The browser phone's access token: reading the signing key and the TwiML App                                                                                                       | The settings are restricted to system administrators                                                                                                                                                                                                                                                                                                  |
| Browser calls: issuing a ticket, hold, resume, blind and attended transfer, parking and pick-up, conferences, inbound queues and ending a held call; the browser phone's webhooks | Users and the webhook user cannot read `voiceml.phone.call`, `voiceml.phone.conference` and its participants; users cannot read `voiceml.queue.call`, and the webhook user cannot read `voiceml.queue`. Each method checks the user, company, host or invitee and the call before it acts, and each webhook its signature and the ticket, leg or room |
| Calls to a user: **Ring Browser Phone** and the user's browser identity on the call's `<Dial>`                                                                                    | The webhook user has no access to `res.users`                                                                                                                                                                                                                                                                                                         |
| Transfer to and calls to a colleague: listing and checking the colleagues, and their status                                                                                       | Whether a colleague can be rung depends on their groups, companies, company-specific **Ring Browser Phone** and Do Not Disturb, and whether they are on a call on calls of theirs, none of which a user may read. Only names, ids, the status and the presence are returned                                                                           |
| Naming a colleague from a browser identity                                                                                                                                        | A user may not read other users' records in every case. Only the name and id are returned, for an active internal VoiceML user of the same database and company                                                                                                                                                                                       |
| Logging an internal call and writing its status from the webhooks                                                                                                                 | The webhook user has no access to `res.users` and users have read-only access to calls                                                                                                                                                                                                                                                                |
| A transfer: writing who transferred the call and to whom on the call, and the note on the contact                                                                                 | Users have read-only access to calls; the note is logged whatever the user's rights on the contact                                                                                                                                                                                                                                                    |
| Browser recordings: reading the company's policy and tone, asking the provider to start or stop, writing the recording row                                                        | Users cannot read `voiceml.phone.call` and have read-only access to recordings. The methods check the user, the company and the call first, as for hold                                                                                                                                                                                               |
| Inbound SMS: tagging the message with the sender's number and telling the company's browser phone users                                                                           | The fields are read-only and the webhook user cannot read users; the notice carries the number only                                                                                                                                                                                                                                                   |
| A text sent to a number: tagging its message with the number; the panel's read marks                                                                                              | The message fields are read-only, and `voiceml.sms.read` is for system administrators only. The texts themselves are read and posted with the user's own rights                                                                                                                                                                                       |
| Storing the balance                                                                                                                                                               | The field is read-only                                                                                                                                                                                                                                                                                                                                |
| Checking a user's own caller ID choice                                                                                                                                            | The check must see caller IDs the user may not                                                                                                                                                                                                                                                                                                        |
| The recorded-call analysis job                                                                                                                                                    | It runs as a scheduled job over every company's calls                                                                                                                                                                                                                                                                                                 |
| The relay's company check, call lookup and tool handlers                                                                                                                          | The relay user has no access rights                                                                                                                                                                                                                                                                                                                   |
| `voiceml_crm`: finding the one matching lead, linking it, logging the call's note on it                                                                                           | The webhook user has no CRM access. The lookup is limited to active, open leads of the call's company with exactly the other party's number.                                                                                                                                                                                                          |
| `voiceml_crm`: the lead of a browser call                                                                                                                                         | Looked up as the user who placed the call (`with_user`), so their own CRM access decides                                                                                                                                                                                                                                                              |

## Things to decide before going live

- **Copies of the database.** A copy holds the keys and acts on the real account.
  Neutralize every copy before it starts; see
  [Copies of the database](installation.md#copies-of-the-database).
- **Caller ID is not identity.** The agent finds the caller's contact from the calling
  number. `update_contact` never changes a contact that has an Odoo login; for other
  contacts, enable it only where a wrong or forged caller ID cannot do harm.
- **Admin-authored code.** Python and method apps run code an administrator wrote,
  inside a call. Only VoiceML administrators can create apps; only system administrators
  can write a Python app's code.
- **Outbound destinations.** Click-to-call and the browser phone dial any valid number.
  Restrict international or premium destinations in the provider's console.
- **Recordings and the model API.** Recorded-call analysis uploads call audio and
  transcripts to the configured model API. See
  [Recorded-call analysis](#recorded-call-analysis).
- **The browser phone's signing key.** Whoever has its secret can sign access tokens for
  the account. Use a signing key created for this Odoo, and delete it on the account if
  it may have leaked.
- **Recording and AI disclosure.** The greeting check and the consent fields support
  your compliance process; they do not replace it.
- **Recording browser calls.** **Record Browser Calls** is off by default. Before you
  choose **User's Choice** or **Always**, check the consent rules where you and your
  callers are. The optional tone is the only notice Odoo gives, and it is not sent on
  Twilio; say so in a greeting or at the start of a call where the law asks for it.
- **Transcripts.** Call transcripts, voicemail transcripts and summaries can contain
  personal data and are kept until you delete them.
- **The relay's network position.** Expose only the relay's WebSocket port, behind TLS.
  Keep `RELAY_ODOO_URL` on `https` or a private network.

## Reporting a vulnerability

Report security problems privately to the maintainers through the repository's security
advisory form rather than in a public issue.
