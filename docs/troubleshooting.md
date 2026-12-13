# Troubleshooting

Start with the symptom. Each entry gives the likely causes in the order worth checking.

## Where to look

| Source                                       | What it shows                                                 |
| -------------------------------------------- | ------------------------------------------------------------- |
| The provider's console                       | Each webhook request and the HTTP status Odoo answered        |
| Odoo's server log                            | Warnings from `odoo.addons.voiceml_connector`, and tracebacks |
| The relay's standard error                   | One JSON line per warning or error                            |
| **VoiceML › Calls**                          | Whether a call was logged, its status and its agent outcome   |
| **Settings › Technical › Scheduled Actions** | When the five VoiceML jobs last ran                           |
| The browser's developer console              | SIP registration and WebSocket errors of the browser phone    |

## Webhooks

### Every webhook answers 403

The signature check failed. The response is deliberately empty.

1. **The base URL.** `web.base.url` must be exactly the public address the provider
   calls, starting with `https://`. If it shows `http://` or an internal name, fix it
   and set `web.base.url.freeze` to `True`.
2. **The proxy.** The provider signs the URL it requested. A proxy that changes the path
   or drops the query string breaks the signature.
3. **The key.** The API key in **Settings › VoiceML** must be the key the provider signs
   with. On Twilio that is the Auth Token, not an API key secret.
4. **The account.** The request's `AccountSid` must equal the company's Account SID. A
   request from another account, or a sub-account, is refused.

### A webhook answers 404

The module is not installed in the database that received the request, or the request
reached a different database. With several databases, make sure the provider's hostname
selects the right one (`dbfilter`).

### A caller is hung up on by an app

A call-flow app failed during the call. Odoo's log has "App _id_ failed" with the error.
Fix the template, snippet or method.

### A webhook answers 500

A handler raised an error it did not expect. Look for the traceback in Odoo's log. If it
says the provider profile is invalid, the log names the file and the problem.

### A webhook answers 405

The request was not a `POST`. Every provider-facing route accepts `POST` only; set the
method to `POST` in the provider's console, or save the number again to push it.

### Saving a number fails

| Message                                           | Cause                                                         |
| ------------------------------------------------- | ------------------------------------------------------------- |
| Odoo's base URL must use https for VoiceML.       | `web.base.url` is not `https://`                              |
| Set the VoiceML Account SID and API key first.    | The account is not configured                                 |
| The provider rejected the Account SID or API key. | Wrong credentials, or the wrong provider or API host          |
| Could not reach the provider; check the API host. | Odoo cannot reach the API host                                |
| Route a number to one destination only.           | More than one of user, app, agent, menu and ring group is set |
| A ring group has at most 10 members.              | Remove members, or split the group over two numbers           |
| Open and close hours are 0 to 24.                 | A business-hours value is out of range                        |

## Calls

### The number says "Sorry, this number cannot take calls right now."

The number has no destination, or the `To` number in the request is not one of the
company's synced numbers. Open the number and set a destination; press **Sync Account**
if the number is missing.

### The user's phone does not ring

1. The user has no **VoiceML Phone**: the caller goes straight to voicemail. An
   extension and a browser phone do not change that; calls to a number never ring the
   browser phone.
2. The number is in a form the provider will not dial; it must be E.164.
3. The provider refuses the destination (geographic permissions, an unverified number on
   a trial account). Check the provider's console.
4. The number has **Answer Within Hours** on and the call came outside the schedule. The
   caller then hears the closed message, or reaches voicemail.

### The caller hears the closed message during opening hours

Check the number's **Timezone** and the day's hours. Equal opening and closing hours
mean closed all day. A closing hour earlier than the opening hour means the day runs
past midnight. Then look at the number's **Holidays**: a date there closes the day, or
opens it only between the holiday's own hours.

### A menu says "Sorry, this option is not available."

The option leads to a menu of another company. Open the menu and choose a submenu of the
same company.

### The user answers but is never connected

With **Screen Calls** on, the user must press **1** within ten seconds. If they hear no
prompt, check that `/voiceml/webhook/screen/<id>` answers `200` in the provider's
console.

### A caller is cut off instead of reaching voicemail

Voicemail is offered when the dial ends as `no-answer`, `busy` or `failed`, or when the
provider reports `DialBridged=false`. Check the parameters of the request to
`/voiceml/webhook/dial/<id>` in the provider's console.

### Calls are not logged, or stay "Queued"

The status callback is not arriving. Open the number and save it again to push the
callback URL, then check the provider's console for requests to
`/voiceml/webhook/call-status`. Click-to-call calls stay Queued until they end, because
only the final status is requested for them.

### Click-to-call does nothing or shows an error

See the table in the [User guide](user-guide.md#by-callback). If the user's phone rings
but the destination never does, the user did not press 1, or the caller ID is not valid
for the account. A user with a registered browser phone is not called back: the call is
placed from the browser.

## The browser phone

This section is about the SIP browser phone. On a company whose provider is Twilio the
phone is the one the two optional add-ons provide; see
[Twilio browser phone](twilio-browser-phone.md) and the two entries at the end of this
section.

### There is no phone icon

The icon appears only when the user has an extension with a domain and a stored
password, in the company they are working in. An administrator opens **VoiceML ›
Configuration › Extensions**, sets the **Extension User** and the **Domain**, and
presses **Rotate Password**. The user then reloads the page.

Odoo never learns a password that was set at the provider, so an extension that was only
synced has none until it is rotated. An extension that was moved to another user also
loses its stored password.

### The phone stays "Offline"

The phone cannot reach the provider or cannot register. It tries again by itself, after
2 seconds at first and twice as long each time, up to 60 seconds.

1. The browser must reach the SIP domain over secure WebSocket on TCP port 8443
   (VoiceML) or 443 (Twilio). The port is the provider profile's `sip_wss_port`.
2. SIP registration must be enabled on the provider's domain.
3. The browser's developer console shows the WebSocket and registration errors.

### The phone shows "Sign-in refused"

The message is "The phone server refused your extension's password. Ask an administrator
to check the extension, then retry." The provider answered the registration with 401
or 403. The phone has already fetched the current password from Odoo once and tried
again, so the stored password really is wrong for that extension and domain. Press
**Rotate Password** on the extension, check its **Domain**, then press **Retry** in the
phone.

### The Call button rings my phone instead of dialling from the browser

The browser phone takes the call only when it is registered and can dial the number.
Otherwise the button falls back to the callback. Check that the phone shows **Ready**,
and that the field holds a phone number: the server puts it in E.164 form from the
company's country, and a value it cannot format is not dialled from the browser.

### "Enter a phone number or extension."

The entry is neither a number the server can put in E.164 form, nor an extension of up
to six digits, nor a keypad entry with `*` or `#`.

### A transfer does nothing

"The transfer was refused." means the other side or the provider refused the blind
transfer; you are still on the call. "The call was transferred." means it was accepted
and your leg has ended.

### A browser call is missing from the call log

Browser calls are logged only when all of this holds:

1. The company's provider is VoiceML. On Twilio browser calls are not logged.
2. The destination was a `+`E.164 number. Calls to extensions are not logged.
3. The provider has confirmed the call and it has ended. The job "VoiceML: confirm
   browser calls" runs every two minutes; a call the provider does not know yet is asked
   for again after 2, 4, 8 … up to 60 minutes, for up to two days.

If the log has "Browser call … did not match its provider record", the provider's record
had another account, direction, destination or origin, and the call was dropped.

### "Too many of your browser calls are waiting to be confirmed. Try again in a few minutes."

The user has 20 calls waiting for the provider. The call itself was placed; only its log
entry was not queued. If calls stay waiting, check that the confirm job is active and
that the account's credentials still work.

### On Twilio, the phone shows "No phone extension" or stays "Offline"

The panel registers with Twilio only when **Settings › VoiceML › Account** has **Twilio
Browser Transport** switched on, an API key SID and secret, and a TwiML App SID. Without
them the panel is unconfigured and **Call** places a click-to-call by callback.
**Offline** means Twilio refused the registration or cannot be reached: check the API
key pair and the application SID, then reload.

### On Twilio, every call from the browser ends at once

**Route Browser Calls to Odoo** was not pressed, so the TwiML App's Voice URL does not
point at this Odoo. Check too that you have a validated **Outgoing Caller ID** of the
company, or that the company has a default one.

## Recordings and voicemail

### A recording never appears on the call

1. Open **Scheduled Actions** and check that "VoiceML: download recordings and
   voicemail" is active and has run.
2. If the call shows **Listen**, the download failed five times, the provider no longer
   has the file, or the file was larger than `voiceml_connector.max_recording_bytes`.
   Odoo's log has a warning naming the Recording SID and the reason. A recording and a
   voicemail of the same call are counted separately; **Listen** plays the one that is
   missing.
3. If neither the attachment nor **Listen** is shown, the recording callback never
   arrived; check the provider's console for `/voiceml/webhook/recording` or
   `/voiceml/webhook/voicemail`.

### "This recording is gone from the provider."

The provider no longer has the file and Odoo never stored it. It cannot be recovered.

### "This recording is too large to play here."

The file is larger than `voiceml_connector.max_recording_bytes` (50 MB by default).
Raise the parameter, or fetch the recording from the provider's console.

### "The provider did not deliver this recording."

The provider answered with an error other than "gone". Odoo's log has "Recording … not
played" with the reason. Try again later.

### The size limit seems to be ignored

If the log says "voiceml_connector.max_recording_bytes is not a positive number", the
parameter's value is invalid and the default of 50 MB is used.

### A recorded call has no transcript or summary

1. **Transcribe and Summarize Recorded Calls** must be on for the company, with a
   **Speech-to-Text Model**, an **LLM Base URL** and an **LLM Model**.
2. Only completed calls with a recording stored in Odoo are analysed. A call that shows
   **Listen** has no stored recording.
3. Only calls created in the last seven days are analysed, and never calls answered by
   an AI agent.
4. The job "VoiceML: transcribe and summarize recorded calls" handles two calls per run.
5. The state on the call says what happened: **Pending** means an attempt failed and
   will be repeated (after 15, 30, then 45 minutes); **Failed** means four attempts
   failed; **Recording too large or empty** means the file is over 25 MB or empty.
6. Odoo's log has "Recording analysis failed for _Call SID_" with the kind of error. The
   model API must offer `/audio/transcriptions` and `/chat/completions` under the LLM
   Base URL.

## Prices and balance

- **Prices stay empty.** **Fetch Call Prices** must be on for the company. Only calls
  with status Completed, ended in the last seven days, are priced, 50 per company every
  five minutes. The provider may take a few minutes to price a call. A call is asked for
  at most 12 times; after that, or after seven days, it stays without a price.
- **Get Balance fails.** The message says why: credentials, permissions, or the API
  host.

## SMS

### Messages are not sent

| Failure reason                                                                                                                    | Fix                                                                                                                  |
| --------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| Choose a default VoiceML number and use an https base URL.                                                                        | Set the Default SMS Number; check `web.base.url`                                                                     |
| Wrong number format                                                                                                               | The recipient's number is invalid                                                                                    |
| The provider refused the request: …                                                                                               | Read the provider's message; often an unregistered sender or a blocked destination                                   |
| The number chosen in Send From cannot send for this company; choose one of the company's own VoiceML numbers that is not ignored. | The number picked in **Send From** belongs to another company or is ignored. Pick another, or leave the field empty. |

If messages still leave through another provider, **Send SMS via VoiceML** is off for
the company the record belongs to.

### Status never changes from Pending

The delivery callback is not arriving or not matching. Check the provider's console for
`/voiceml/webhook/sms-status/<uuid>`. A `403` there is the signature problem above.

A receipt that arrived before the send was saved is recovered by the job "VoiceML: ask
for missing SMS delivery receipts", which runs every 10 minutes and asks the provider
about messages between 2 minutes and 2 days old, each at most once an hour. If statuses
never recover, check that the job is active.

### There is no Send From field

**Send From** is shown only when the current company has **Send SMS via VoiceML** on.

### Replies do not land where expected

See [Inbound routing](sms.md#inbound-routing) and the notes under
[Known limitations](limitations.md#sms).

## AI agents

### The caller hears the greeting, then the call drops

The provider spoke the greeting but the relay session failed. In order:

1. **Handshake.** `curl -i https://<relay host>/health` must answer `200`. Then look for
   `handshake_refused` in the relay's log.
   - The company's **Relay URL** must match the public address exactly: scheme `wss`,
     host, and port if any. It has no path: the relay must be served at the root of its
     host, and a path prefix is not supported.
   - The proxy must pass the `Host` and `X-Twilio-Signature` headers through unchanged,
     once each. A request with a missing or repeated header gets `403` from the relay
     without a log line.
   - If the company has no Relay URL at all, the caller hears "Sorry, this call cannot
     be connected." instead of the greeting.
2. **Odoo unreachable.** `verify_unavailable` in the relay's log: check
   `RELAY_ODOO_URL`, `RELAY_ODOO_DB` and the network path.
3. **Wrong or missing API key.** `verify_unavailable` with status 401, or
   `start_refused`: mint a key for the relay user again.
4. **Session refused.** `start_refused` with any other status: the company's language
   model settings are incomplete, the agent is archived, or the call already has an
   outcome.

### The agent answers "I am sorry, something went wrong."

Look at the relay's log:

- `model_error` with "model request failed": wrong base URL, wrong model name, wrong
  key, or the endpoint is unreachable. Test the endpoint with `curl` using the same base
  URL, model and key.
- `model_error` with "unreadable model stream" or "the model stream reported an error":
  the endpoint does not stream in OpenAI's format, or reported an error in the stream.
- `model_error` with "empty model reply" or "tool calls after the last tool round": the
  model returned nothing to say.
- `model_error` with "turn took too long": one turn exceeded 120 seconds.
- `session_failed`: an internal fault in the relay; the log names the error type.

### The agent never uses a tool

- The tool is not enabled on the agent.
- `press_keys` and `switch_language` are unavailable under the VoiceML profile.
- The model does not support function calling.
- The system prompt does not tell the agent when to use it, or lacks the user ids for
  transfers and callbacks.

### A tool always fails

`tool_refused` in the relay's log, and the model is told the tool could not be run, with
Odoo's reason when Odoo refused it. Common causes: the caller matches no contact
(several tools need one), the agent has no Target Model, or the user id is not one of
the agent's handoff targets.

### Transfers do not happen

The agent ended the call with a goodbye instead. The target must be a handoff target of
that agent, belong to the company and have a VoiceML Phone; otherwise Odoo treats the
request as a hang-up. An agent that was archived during the call also ends with the
goodbye.

### No transcript or summary

- **Neither**: the relay could not deliver them (`finish_failed`), or its process was
  killed during the call.
- **Transcript but no summary**: the summary request to the language model failed, or
  the caller never spoke. See [Known limitations](limitations.md#relay).
- **Parts of what the caller said are missing**: `event_dropped` in the relay's log
  means more than 64 caller events were waiting.

### An outbound agent call is refused

The message says which check failed; see the
[User guide](user-guide.md#call-a-contact-with-an-ai-agent).

## The relay does not start

It prints one line and exits with status 2:

| Message                                        | Fix                                                                       |
| ---------------------------------------------- | ------------------------------------------------------------------------- |
| RELAY_ODOO_API_KEY is required                 | Set the variable                                                          |
| RELAY_ODOO_URL must be an http(s) origin       | Use scheme and host only: no path, query string or fragment               |
| RELAY_BIND must be host:port, or [ipv6]:port   | For example `0.0.0.0:8765`, or `[::1]:8765` for IPv6                      |
| RELAY_BIND must name a port from 1 to 65535    | Do not use port 0                                                         |
| _NAME_ must be a number                        | Fix that variable                                                         |
| _NAME_ must be between _minimum_ and _maximum_ | Use a value in the range given in [Configuration](relay.md#configuration) |

Several problems are reported on the same line, separated by semicolons.

A healthy start logs one `listening` line.
